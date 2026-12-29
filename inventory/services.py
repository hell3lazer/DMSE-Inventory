from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    Container,
    Item,
    LedgerEntry,
    StorageCompatibilityRule,
    allocate_next_container_code,
)

_VOLUME_IN_ML = {
    'ul': Decimal('0.001'),
    'µl': Decimal('0.001'),
    'ml': Decimal('1'),
    'l': Decimal('1000'),
}

_MASS_IN_G = {
    'mg': Decimal('0.001'),
    'g': Decimal('1'),
    'kg': Decimal('1000'),
}

_COUNT_UNITS = {'pcs', 'units', 'unit', 'bottle', 'bottles', 'mol', 'mmol', 'drops'}


def normalize_unit(unit: str) -> str:
    return (unit or '').strip().lower()


def convert_quantity(
    amount: Decimal,
    from_unit: str,
    to_unit: str,
    density_g_per_ml: Decimal | None = None,
) -> Decimal:
    """Convert quantity between compatible units, or mass <-> volume when density is known."""
    amount = Decimal(amount)
    src = normalize_unit(from_unit)
    dst = normalize_unit(to_unit)

    if src == dst:
        return amount.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)

    if src in _VOLUME_IN_ML and dst in _VOLUME_IN_ML:
        ml = amount * _VOLUME_IN_ML[src]
        return (ml / _VOLUME_IN_ML[dst]).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)

    if src in _MASS_IN_G and dst in _MASS_IN_G:
        grams = amount * _MASS_IN_G[src]
        return (grams / _MASS_IN_G[dst]).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)

    if src in _MASS_IN_G and dst in _VOLUME_IN_ML:
        if not density_g_per_ml or Decimal(density_g_per_ml) <= 0:
            raise ValidationError(
                f'Cannot convert mass "{from_unit}" to volume "{to_unit}" without chemical density.'
            )
        grams = amount * _MASS_IN_G[src]
        ml = grams / Decimal(density_g_per_ml)
        return (ml / _VOLUME_IN_ML[dst]).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)

    if src in _VOLUME_IN_ML and dst in _MASS_IN_G:
        if not density_g_per_ml or Decimal(density_g_per_ml) <= 0:
            raise ValidationError(
                f'Cannot convert volume "{from_unit}" to mass "{to_unit}" without chemical density.'
            )
        ml = amount * _VOLUME_IN_ML[src]
        grams = ml * Decimal(density_g_per_ml)
        return (grams / _MASS_IN_G[dst]).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)

    raise ValidationError(f'Incompatible units: cannot convert "{from_unit}" to "{to_unit}".')


def check_storage_compatibility(item, location) -> dict:
    """Evaluate compatibility between a chemical's storage group and a location's cabinet type."""
    if not location:
        return {'status': 'allowed', 'warning': None}
    profile = getattr(item, 'chemical_profile', None)
    if not profile or not profile.storage_group_id:
        return {'status': 'allowed', 'warning': None}
    rule = StorageCompatibilityRule.objects.filter(
        storage_group_id=profile.storage_group_id,
        cabinet_type_id=location.cabinet_type_id,
    ).first()
    if not rule:
        return {'status': 'allowed', 'warning': None}
    if rule.rule_mode == StorageCompatibilityRule.MODE_BLOCK:
        raise ValidationError(
            f'Storage rule blocks placing "{profile.storage_group.name}" in "{location.cabinet_type.name}": {rule.note or "Incompatible storage."}'
        )
    if rule.rule_mode == StorageCompatibilityRule.MODE_WARN:
        return {
            'status': 'warn',
            'warning': f'Storage warning ({profile.storage_group.name} in {location.cabinet_type.name}): {rule.note or "Verify compatibility."}',
        }
    return {'status': 'allowed', 'warning': None}


@transaction.atomic
def receive_container(*, actor, location=None, **container_kwargs) -> tuple[Container, str | None]:
    item = container_kwargs['item']
    compat = check_storage_compatibility(item, location)
    initial_qty = Decimal(container_kwargs['initial_quantity'])
    if initial_qty <= 0:
        raise ValidationError('Initial quantity must be greater than zero.')
    container_kwargs.setdefault('current_quantity', initial_qty)
    container_kwargs['location'] = location
    container_kwargs['created_by'] = actor
    container = Container(**container_kwargs)
    container.full_clean()
    container.save()
    LedgerEntry.objects.create(
        container=container,
        entry_type=LedgerEntry.ENTRY_RECEIVE,
        delta_quantity=initial_qty,
        before_quantity=Decimal('0'),
        after_quantity=initial_qty,
        unit=container.unit,
        actor=actor,
        source_reference='receive',
        note=container.notes or 'Initial container receipt',
    )
    return container, compat.get('warning')


@transaction.atomic
def preprint_unassigned_containers(*, actor, count: int, lab=None, prefix: str = 'DMSE-CH', notes: str = '') -> list[Container]:
    """Reserve `count` blank/unassigned container records with unique sequential codes for pre-printing QR stickers."""
    if count < 1 or count > 1000:
        raise ValidationError('Batch count must be between 1 and 1000.')
    prefix_clean = (prefix or 'DMSE-CH').strip().upper()
    if prefix_clean not in ('DMSE-CH', 'DMSE-LB'):
        prefix_clean = 'DMSE-CH'
    created = []
    reserved: set[str] = set()
    for _ in range(count):
        code = allocate_next_container_code(prefix_clean, reserved=reserved)
        reserved.add(code)
        c = Container(
            container_code=code,
            qr_token=code,
            item=None,
            lab=lab,
            location=None,
            initial_quantity=Decimal('0'),
            current_quantity=Decimal('0'),
            unit='',
            received_date=None,
            status=Container.STATUS_UNASSIGNED,
            notes=(notes or 'Pre-printed unassigned QR sticker').strip(),
            created_by=actor,
        )
        c.full_clean()
        c.save()
        created.append(c)
    return created


@transaction.atomic
def assign_unassigned_container(
    *,
    container_id: int,
    actor,
    item: Item,
    lab,
    initial_quantity: Decimal,
    unit: str,
    location=None,
    supplier=None,
    lot_number: str = '',
    manufacturer_sku: str = '',
    received_date=None,
    expiry_date=None,
    notes: str = '',
) -> tuple[Container, str | None]:
    """Bind a chemical/item, lab, quantity, and metadata to a pre-printed unassigned QR container."""
    container = Container.objects.select_for_update().get(pk=container_id)
    if container.status != Container.STATUS_UNASSIGNED:
        raise ValidationError(f'Container "{container.container_code}" is already assigned (status: {container.status}).')
    qty = Decimal(initial_quantity)
    if qty <= 0:
        raise ValidationError('Initial quantity must be greater than zero.')
    compat = check_storage_compatibility(item, location)
    preserved_code = container.container_code
    preserved_qr = container.qr_token
    preserved_custom_qr = container.custom_qr_url

    container.item = item
    container.lab = lab
    container.location = location
    container.supplier = supplier
    container.lot_number = (lot_number or '').strip()
    container.manufacturer_sku = (manufacturer_sku or '').strip()
    container.initial_quantity = qty
    container.current_quantity = qty
    container.unit = (unit or '').strip()
    container.received_date = received_date or timezone.localdate()
    container.expiry_date = expiry_date
    container.status = Container.STATUS_ACTIVE
    container.notes = (notes or '').strip()
    container.container_code = preserved_code
    container.qr_token = preserved_qr
    container.custom_qr_url = preserved_custom_qr
    container.full_clean()
    container.save()

    LedgerEntry.objects.create(
        container=container,
        entry_type=LedgerEntry.ENTRY_RECEIVE,
        delta_quantity=qty,
        before_quantity=Decimal('0'),
        after_quantity=qty,
        unit=container.unit,
        actor=actor,
        source_reference='assign_preprinted',
        note=container.notes or f'Linked chemical {item.name} to pre-printed QR {preserved_code}',
    )
    return container, compat.get('warning')


@transaction.atomic
def apply_container_delta(
    *,
    container_id: int,
    delta: Decimal,
    entry_type: str,
    actor,
    source_reference: str = '',
    note: str = '',
    allow_if_quarantined: bool = False,
) -> Container:
    """Atomically lock container row, apply signed delta, update status, and append LedgerEntry."""
    container = Container.objects.select_for_update().select_related('item').get(pk=container_id)
    if container.status == Container.STATUS_UNASSIGNED:
        raise ValidationError('Cannot modify stock of an unassigned pre-printed QR container. Assign a chemical first.')
    if container.status == Container.STATUS_DISPOSED:
        raise ValidationError('Cannot modify stock of a disposed container.')
    if container.status == Container.STATUS_QUARANTINED and not allow_if_quarantined:
        raise ValidationError('Container is quarantined and cannot be consumed.')

    delta = Decimal(delta).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
    before = container.current_quantity
    after = (before + delta).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
    if after < Decimal('0'):
        raise ValidationError(
            f'Insufficient quantity in {container.container_code}: available {before} {container.unit}, requested change {delta} {container.unit}.'
        )

    container.current_quantity = after
    if after == Decimal('0') and container.status == Container.STATUS_ACTIVE:
        container.status = Container.STATUS_EMPTY
    elif after > Decimal('0') and container.status == Container.STATUS_EMPTY:
        container.status = Container.STATUS_ACTIVE
    container.save(update_fields=['current_quantity', 'status', 'updated_at'])

    LedgerEntry.objects.create(
        container=container,
        entry_type=entry_type,
        delta_quantity=delta,
        before_quantity=before,
        after_quantity=after,
        unit=container.unit,
        actor=actor,
        source_reference=source_reference,
        note=note,
    )
    return container


@transaction.atomic
def adjust_container_stock(*, container_id: int, new_quantity: Decimal, actor, note: str = '') -> Container:
    container = Container.objects.select_for_update().get(pk=container_id)
    new_qty = Decimal(new_quantity).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
    if new_qty < 0:
        raise ValidationError('Quantity cannot be negative.')
    delta = new_qty - container.current_quantity
    return apply_container_delta(
        container_id=container_id,
        delta=delta,
        entry_type=LedgerEntry.ENTRY_ADJUST,
        actor=actor,
        source_reference='adjust',
        note=note or 'Manual stock adjustment',
        allow_if_quarantined=True,
    )


@transaction.atomic
def transfer_container(*, container_id: int, target_location, actor, note: str = '') -> tuple[Container, str | None]:
    container = Container.objects.select_for_update().select_related('item', 'location', 'lab').get(pk=container_id)
    if container.status == Container.STATUS_UNASSIGNED or not container.item_id:
        raise ValidationError('Assign a chemical to this pre-printed container before transferring locations.')
    compat = check_storage_compatibility(container.item, target_location)
    old_loc = str(container.location) if container.location else 'Unassigned'
    container.lab = target_location.lab
    container.location = target_location
    container.save(update_fields=['lab', 'location', 'updated_at'])
    LedgerEntry.objects.create(
        container=container,
        entry_type=LedgerEntry.ENTRY_TRANSFER,
        delta_quantity=Decimal('0'),
        before_quantity=container.current_quantity,
        after_quantity=container.current_quantity,
        unit=container.unit,
        actor=actor,
        source_reference=f'transfer:{target_location.id}',
        note=note or f'Moved from {old_loc} to {target_location}',
    )
    return container, compat.get('warning')


@transaction.atomic
def dispose_container(*, container_id: int, actor, note: str = '') -> Container:
    container = Container.objects.select_for_update().get(pk=container_id)
    if container.status == Container.STATUS_DISPOSED:
        raise ValidationError('Container is already disposed.')
    before = container.current_quantity
    delta = -before
    container.current_quantity = Decimal('0')
    container.status = Container.STATUS_DISPOSED
    container.save(update_fields=['current_quantity', 'status', 'updated_at'])
    LedgerEntry.objects.create(
        container=container,
        entry_type=LedgerEntry.ENTRY_DISPOSE,
        delta_quantity=delta,
        before_quantity=before,
        after_quantity=Decimal('0'),
        unit=container.unit,
        actor=actor,
        source_reference='dispose',
        note=note or 'Container disposed',
    )
    return container
