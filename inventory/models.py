import re
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from simple_history.models import HistoricalRecords


def generate_qr_token() -> str:
    return secrets.token_urlsafe(18)


def _next_numeric_suffix(existing_values, prefix: str) -> int:
    pattern = re.compile(rf'^{re.escape(prefix)}-(\d+)$', re.IGNORECASE)
    max_num = 0
    for val in existing_values:
        if not val:
            continue
        m = pattern.match(str(val).strip())
        if m:
            num = int(m.group(1))
            if num > max_num:
                max_num = num
    return max_num + 1


def allocate_next_item_sku(item_type: str, *, reserved: set[str] | None = None) -> str:
    prefix = {
        Item.TYPE_CHEMICAL: 'CHEM',
        Item.TYPE_GLASSWARE: 'GLAS',
        Item.TYPE_EQUIPMENT: 'EQUP',
        Item.TYPE_CONSUMABLE: 'CONS',
    }.get(item_type, 'ITEM')
    existing = Item.objects.filter(sku__istartswith=f'{prefix}-').values_list('sku', flat=True)
    num = _next_numeric_suffix(existing, prefix)
    reserved_lower = {s.lower() for s in (reserved or set())}
    while True:
        candidate = f'{prefix}-{num:05d}'
        if candidate.lower() not in reserved_lower and not Item.objects.filter(sku__iexact=candidate).exists():
            return candidate
        num += 1


def allocate_next_container_code(prefix: str = 'DMSE-CH', *, reserved: set[str] | None = None) -> str:
    existing_codes = list(Container.objects.filter(container_code__istartswith=f'{prefix}-').values_list('container_code', flat=True))
    existing_tokens = list(Container.objects.filter(qr_token__istartswith=f'{prefix}-').values_list('qr_token', flat=True))
    num = _next_numeric_suffix(existing_codes + existing_tokens, prefix)
    reserved_lower = {s.lower() for s in (reserved or set())}
    while True:
        candidate = f'{prefix}-{num:06d}'
        if (
            candidate.lower() not in reserved_lower
            and not Container.objects.filter(container_code__iexact=candidate).exists()
            and not Container.objects.filter(qr_token__iexact=candidate).exists()
        ):
            return candidate
        num += 1


class StorageGroup(models.Model):
    """Chemical storage compatibility group (e.g., Flammables, Acids, Bases, Oxidizers)."""

    code = models.CharField(max_length=32, unique=True, blank=True)
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default='')
    history = HistoricalRecords()

    class Meta:
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.code:
            base = ''.join(ch for ch in (self.name or '').upper() if ch.isalnum())[:6] or 'GRP'
            candidate = base
            idx = 1
            while StorageGroup.objects.filter(code__iexact=candidate).exclude(pk=self.pk).exists():
                candidate = f'{base[:4]}{idx:02d}'
                idx += 1
            self.code = candidate
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.code} - {self.name}'


class StorageCompatibilityRule(models.Model):
    """Compatibility rule mapping a chemical StorageGroup to a lab CabinetType."""

    MODE_ALLOWED = 'allowed'
    MODE_WARN = 'warn'
    MODE_BLOCK = 'block'
    MODE_CHOICES = [
        (MODE_ALLOWED, 'Allowed'),
        (MODE_WARN, 'Warn on placement'),
        (MODE_BLOCK, 'Block placement'),
    ]

    storage_group = models.ForeignKey(
        StorageGroup,
        on_delete=models.CASCADE,
        related_name='compatibility_rules',
    )
    cabinet_type = models.ForeignKey(
        'labs.CabinetType',
        on_delete=models.CASCADE,
        related_name='compatibility_rules',
    )
    rule_mode = models.CharField(max_length=16, choices=MODE_CHOICES, default=MODE_WARN)
    note = models.CharField(max_length=255, blank=True, default='')
    history = HistoricalRecords()

    class Meta:
        ordering = ['storage_group__name', 'cabinet_type__name']
        constraints = [
            models.UniqueConstraint(
                fields=['storage_group', 'cabinet_type'],
                name='unique_storage_group_cabinet_rule',
            ),
        ]

    def __str__(self):
        return f'{self.storage_group.code} + {self.cabinet_type.code} => {self.rule_mode}'


class Supplier(models.Model):
    code = models.CharField(max_length=32, unique=True, blank=True)
    name = models.CharField(max_length=150, unique=True)
    contact_name = models.CharField(max_length=120, blank=True, default='')
    email = models.EmailField(blank=True, default='')
    phone = models.CharField(max_length=32, blank=True, default='')
    catalog_url = models.URLField(blank=True, default='')
    notes = models.TextField(blank=True, default='')
    is_active = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.code:
            base = ''.join(ch for ch in self.name.upper() if ch.isalnum())[:8] or 'SUP'
            candidate = base
            idx = 1
            while Supplier.objects.filter(code=candidate).exclude(pk=self.pk).exists():
                candidate = f'{base[:5]}{idx:03d}'
                idx += 1
            self.code = candidate
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Item(models.Model):
    """Generic catalogue item starting with chemicals and supporting glassware/equipment/consumables."""

    TYPE_CHEMICAL = 'chemical'
    TYPE_GLASSWARE = 'glassware'
    TYPE_EQUIPMENT = 'equipment'
    TYPE_CONSUMABLE = 'consumable'
    TYPE_CHOICES = [
        (TYPE_CHEMICAL, 'Chemical'),
        (TYPE_GLASSWARE, 'Glassware'),
        (TYPE_EQUIPMENT, 'Equipment'),
        (TYPE_CONSUMABLE, 'Consumable'),
    ]

    sku = models.CharField(max_length=64, unique=True, blank=True)
    name = models.CharField(max_length=200, db_index=True)
    item_type = models.CharField(max_length=24, choices=TYPE_CHOICES, default=TYPE_CHEMICAL, db_index=True)
    category = models.CharField(max_length=64, blank=True, default='Other')
    default_unit = models.CharField(max_length=16, default='mL')
    reorder_level = models.DecimalField(max_digits=14, decimal_places=4, default=Decimal('0'))
    description = models.TextField(blank=True, default='')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['name', 'sku']

    def save(self, *args, **kwargs):
        if not self.sku:
            self.sku = allocate_next_item_sku(self.item_type)
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.name} ({self.sku})'


class ChemicalProfile(models.Model):
    """Chemical-specific safety, GHS, storage, and compliance metadata."""

    HAZARD_LOW = 'low'
    HAZARD_MEDIUM = 'medium'
    HAZARD_HIGH = 'high'
    HAZARD_EXTREME = 'extreme'
    HAZARD_CHOICES = [
        (HAZARD_LOW, 'Low'),
        (HAZARD_MEDIUM, 'Medium'),
        (HAZARD_HIGH, 'High'),
        (HAZARD_EXTREME, 'Extreme'),
    ]

    STATE_SOLID = 'solid'
    STATE_LIQUID = 'liquid'
    STATE_GAS = 'gas'
    STATE_SOLUTION = 'solution'
    STATE_OTHER = 'other'
    STATE_CHOICES = [
        (STATE_SOLID, 'Solid'),
        (STATE_LIQUID, 'Liquid'),
        (STATE_GAS, 'Gas'),
        (STATE_SOLUTION, 'Solution'),
        (STATE_OTHER, 'Other'),
    ]

    SIGNAL_DANGER = 'Danger'
    SIGNAL_WARNING = 'Warning'
    SIGNAL_NONE = 'None'
    SIGNAL_CHOICES = [
        (SIGNAL_DANGER, 'Danger'),
        (SIGNAL_WARNING, 'Warning'),
        (SIGNAL_NONE, 'None'),
    ]

    item = models.OneToOneField(Item, on_delete=models.CASCADE, related_name='chemical_profile')
    cas_number = models.CharField(max_length=64, blank=True, default='', db_index=True)
    formula = models.CharField(max_length=120, blank=True, default='')
    molecular_weight = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    physical_state = models.CharField(max_length=16, choices=STATE_CHOICES, default=STATE_LIQUID)
    density_g_per_ml = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)
    hazard_level = models.CharField(max_length=16, choices=HAZARD_CHOICES, default=HAZARD_LOW)
    ghs_pictograms = models.JSONField(default=list, blank=True)
    signal_word = models.CharField(max_length=16, choices=SIGNAL_CHOICES, default=SIGNAL_NONE)
    h_statements = models.TextField(blank=True, default='')
    p_statements = models.TextField(blank=True, default='')
    safety_notes = models.TextField(blank=True, default='')
    storage_group = models.ForeignKey(
        StorageGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chemicals',
    )
    is_controlled = models.BooleanField(default=False, db_index=True)
    regulation_category = models.CharField(max_length=120, blank=True, default='')
    sds_file = models.FileField(upload_to='sds/', null=True, blank=True)
    sds_url = models.URLField(blank=True, default='')
    sds_revision_date = models.DateField(null=True, blank=True)

    history = HistoricalRecords()

    def __str__(self):
        return f'{self.item.name} ({self.cas_number or "No CAS"})'


class Container(models.Model):
    """Physical bottle, jar, cylinder, or tracked unit in a specific lab and location."""

    STATUS_UNASSIGNED = 'unassigned'
    STATUS_ACTIVE = 'active'
    STATUS_QUARANTINED = 'quarantined'
    STATUS_EMPTY = 'empty'
    STATUS_DISPOSED = 'disposed'
    STATUS_CHOICES = [
        (STATUS_UNASSIGNED, 'Unassigned (Pre-Printed QR)'),
        (STATUS_ACTIVE, 'Active'),
        (STATUS_QUARANTINED, 'Quarantined'),
        (STATUS_EMPTY, 'Empty'),
        (STATUS_DISPOSED, 'Disposed'),
    ]

    container_code = models.CharField(max_length=40, unique=True, blank=True)
    qr_token = models.CharField(max_length=64, unique=True, default=generate_qr_token, db_index=True)
    qr_version = models.PositiveIntegerField(default=1)
    qr_voided_at = models.DateTimeField(null=True, blank=True)
    custom_qr_url = models.CharField(max_length=500, blank=True, default='')

    item = models.ForeignKey(
        Item,
        on_delete=models.PROTECT,
        related_name='containers',
        null=True,
        blank=True,
    )
    lab = models.ForeignKey(
        'labs.Lab',
        on_delete=models.PROTECT,
        related_name='containers',
        null=True,
        blank=True,
    )
    location = models.ForeignKey(
        'labs.Location',
        on_delete=models.PROTECT,
        related_name='containers',
        null=True,
        blank=True,
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='containers',
    )
    lot_number = models.CharField(max_length=100, blank=True, default='')
    manufacturer_sku = models.CharField(max_length=100, blank=True, default='', db_index=True)
    initial_quantity = models.DecimalField(max_digits=14, decimal_places=4, default=Decimal('0'))
    current_quantity = models.DecimalField(max_digits=14, decimal_places=4, default=Decimal('0'))
    unit = models.CharField(max_length=16, blank=True, default='')

    received_date = models.DateField(default=timezone.localdate, null=True, blank=True)
    opened_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True, db_index=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE, db_index=True)
    notes = models.TextField(blank=True, default='')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_containers',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['container_code', 'id']

    def clean(self):
        if self.location_id and not self.lab_id:
            raise ValidationError('A lab must be assigned when a storage location is selected.')
        if self.location_id and self.lab_id and self.location.lab_id != self.lab_id:
            raise ValidationError('Container location must belong to the same lab as the container.')
        if self.current_quantity < 0 or self.initial_quantity < 0:
            raise ValidationError('Container quantity cannot be negative.')
        if self.status != self.STATUS_UNASSIGNED:
            if not self.item_id:
                raise ValidationError('Assigned containers must be linked to a chemical or catalogue item.')
            if not self.lab_id:
                raise ValidationError('Assigned containers must belong to a lab.')
            if not (self.unit or '').strip():
                raise ValidationError('Assigned containers must specify a unit.')

    def save(self, *args, **kwargs):
        if not self.container_code:
            if not self.item_id or self.item.item_type == Item.TYPE_CHEMICAL:
                prefix = 'DMSE-CH'
            else:
                prefix = 'DMSE-LB'
            self.container_code = allocate_next_container_code(prefix)
        # Keep qr_token cleanly bound to container_code for permanent /q/<container_code> URLs
        if not Container.objects.filter(qr_token=self.container_code).exclude(pk=self.pk).exists():
            self.qr_token = self.container_code
        elif not self.qr_token:
            self.qr_token = generate_qr_token()
        super().save(*args, **kwargs)

    @property
    def is_expired(self) -> bool:
        return bool(self.expiry_date and self.expiry_date < timezone.localdate())

    def __str__(self):
        item_label = self.item.name if self.item_id else 'Unassigned QR'
        return f'{self.container_code} ({item_label})'


class LedgerEntry(models.Model):
    """Append-only stock movement ledger for full auditability."""

    ENTRY_RECEIVE = 'receive'
    ENTRY_USE = 'use'
    ENTRY_ADJUST = 'adjust'
    ENTRY_TRANSFER = 'transfer'
    ENTRY_DISPOSE = 'dispose'
    ENTRY_CORRECTION = 'correction'
    ENTRY_REVERSAL = 'reversal'
    ENTRY_CHOICES = [
        (ENTRY_RECEIVE, 'Receive'),
        (ENTRY_USE, 'Use'),
        (ENTRY_ADJUST, 'Adjust'),
        (ENTRY_TRANSFER, 'Transfer'),
        (ENTRY_DISPOSE, 'Dispose'),
        (ENTRY_CORRECTION, 'Correction'),
        (ENTRY_REVERSAL, 'Reversal'),
    ]

    container = models.ForeignKey(Container, on_delete=models.PROTECT, related_name='ledger_entries')
    entry_type = models.CharField(max_length=24, choices=ENTRY_CHOICES, db_index=True)
    delta_quantity = models.DecimalField(max_digits=14, decimal_places=4)
    before_quantity = models.DecimalField(max_digits=14, decimal_places=4)
    after_quantity = models.DecimalField(max_digits=14, decimal_places=4)
    unit = models.CharField(max_length=16)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='ledger_entries',
    )
    source_reference = models.CharField(max_length=120, blank=True, default='')
    note = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('LedgerEntry is append-only and cannot be modified.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('LedgerEntry is append-only and cannot be deleted.')

    def __str__(self):
        return f'{self.container.container_code} {self.entry_type} {self.delta_quantity:+} {self.unit}'
