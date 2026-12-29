import csv
import io

import openpyxl
from django.utils import timezone

from labs.models import Lab, Location
from usage.models import ContainerCheckout, UsageLog
from .importer import TEMPLATE_HEADERS, apply_xlsx_text_formats
from .labels import build_qr_url
from .models import Container, Item, LedgerEntry


def _fmt_decimal(val) -> str:
    if val is None:
        return ''
    s = format(val, 'f')
    if '.' in s:
        s = s.rstrip('0').rstrip('.')
    return s or '0'


def build_roundtrip_rows(containers, *, quantity_mode: str = 'current', request=None) -> list[dict]:
    rows = []
    for c in containers:
        prof = getattr(c.item, 'chemical_profile', None) if c.item_id else None
        qty = c.initial_quantity if quantity_mode == 'initial' else c.current_quantity
        rows.append({
            'id': c.id,
            'lab_code': c.lab.code if c.lab_id else '',
            'location_code': c.location.code if c.location else '',
            'item_name': c.item.name if c.item_id else '',
            'sku': c.item.sku if c.item_id else '',
            'cas_number': prof.cas_number if prof else '',
            'formula': prof.formula if prof else '',
            'category': c.item.category if c.item_id else '',
            'hazard_level': prof.hazard_level if prof else '',
            'ghs_pictograms': ','.join(prof.ghs_pictograms or []) if prof else '',
            'is_controlled': 'true' if (prof and prof.is_controlled) else 'false',
            'storage_group_code': prof.storage_group.code if (prof and prof.storage_group) else '',
            'density_g_per_ml': _fmt_decimal(prof.density_g_per_ml) if prof else '',
            'reorder_level': _fmt_decimal(c.item.reorder_level) if c.item_id else '',
            'container_code': c.container_code,
            'lot_number': c.lot_number,
            'manufacturer_sku': c.manufacturer_sku,
            'supplier_name': c.supplier.name if c.supplier else '',
            'initial_quantity': _fmt_decimal(qty) if c.item_id else '',
            'unit': c.unit,
            'received_date': c.received_date.isoformat() if c.received_date else '',
            'expiry_date': c.expiry_date.isoformat() if c.expiry_date else '',
            'notes': c.notes,
            'qr_url': build_qr_url(c, request=request),
        })
    return rows


def export_roundtrip_csv(containers, *, quantity_mode: str = 'current') -> bytes:
    rows = build_roundtrip_rows(containers, quantity_mode=quantity_mode)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=TEMPLATE_HEADERS)
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return buf.getvalue().encode('utf-8-sig')


def export_roundtrip_xlsx(containers, *, quantity_mode: str = 'current') -> bytes:
    rows = build_roundtrip_rows(containers, quantity_mode=quantity_mode)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Containers'
    ws.append(TEMPLATE_HEADERS)
    for r in rows:
        ws.append([r[col] for col in TEMPLATE_HEADERS])
    apply_xlsx_text_formats(ws, TEMPLATE_HEADERS)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_full_backup_xlsx(*, containers, lab_ids: list[int] | None = None, quantity_mode: str = 'current') -> bytes:
    wb = openpyxl.Workbook()

    # Sheet 1: Exact round-trip format
    ws1 = wb.active
    ws1.title = 'Containers (Import Format)'
    ws1.append(TEMPLATE_HEADERS)
    for r in build_roundtrip_rows(containers, quantity_mode=quantity_mode):
        ws1.append([r[col] for col in TEMPLATE_HEADERS])
    apply_xlsx_text_formats(ws1, TEMPLATE_HEADERS)

    # Sheet 2: Chemical & Item Catalogue
    ws2 = wb.create_sheet('Chemical & Item Catalogue')
    cat_headers = [
        'sku', 'name', 'item_type', 'category', 'default_unit', 'reorder_level',
        'cas_number', 'formula', 'hazard_level', 'signal_word', 'ghs_pictograms',
        'is_controlled', 'regulation_category', 'storage_group_code', 'density_g_per_ml',
        'sds_url', 'sds_revision_date', 'is_active',
    ]
    ws2.append(cat_headers)
    for item in Item.objects.select_related('chemical_profile', 'chemical_profile__storage_group').order_by('sku'):
        prof = getattr(item, 'chemical_profile', None)
        ws2.append([
            item.sku,
            item.name,
            item.item_type,
            item.category,
            item.default_unit,
            _fmt_decimal(item.reorder_level),
            prof.cas_number if prof else '',
            prof.formula if prof else '',
            prof.hazard_level if prof else '',
            prof.signal_word if prof else '',
            ','.join(prof.ghs_pictograms or []) if prof else '',
            'true' if (prof and prof.is_controlled) else 'false',
            prof.regulation_category if prof else '',
            prof.storage_group.code if (prof and prof.storage_group) else '',
            _fmt_decimal(prof.density_g_per_ml) if prof else '',
            prof.sds_url if prof else '',
            prof.sds_revision_date.isoformat() if (prof and prof.sds_revision_date) else '',
            'true' if item.is_active else 'false',
        ])
    apply_xlsx_text_formats(ws2, cat_headers)

    # Sheet 3: Labs & Storage Locations
    ws3 = wb.create_sheet('Labs & Storage Locations')
    ws3.append([
        'lab_code', 'lab_name', 'building', 'floor', 'room',
        'location_code', 'location_name', 'cabinet_type_code', 'cabinet_type_name', 'is_active',
    ])
    locs = Location.objects.select_related('lab', 'cabinet_type').order_by('lab__code', 'code')
    if lab_ids is not None:
        locs = locs.filter(lab_id__in=lab_ids)
    for loc in locs:
        ws3.append([
            loc.lab.code, loc.lab.name, loc.lab.building, loc.lab.floor, loc.lab.room,
            loc.code, loc.name, loc.cabinet_type.code, loc.cabinet_type.name,
            'true' if loc.is_active else 'false',
        ])

    # Sheet 4: Off-Shelf Checkouts
    ws4 = wb.create_sheet('Off-Shelf Checkouts')
    ws4.append([
        'id', 'container_code', 'item_name', 'home_lab', 'user', 'removal_scope',
        'destination_room', 'keeping_spot', 'supervisor_name', 'purpose',
        'status', 'checked_out_at', 'expected_return_at', 'returned_at', 'return_notes',
    ])
    checkouts = ContainerCheckout.objects.select_related('container', 'container__item', 'container__lab', 'user').order_by('-created_at')
    if lab_ids is not None:
        checkouts = checkouts.filter(container__lab_id__in=lab_ids)
    for ch in checkouts:
        ws4.append([
            ch.id, ch.container.container_code, ch.container.item.name, ch.container.lab.code,
            ch.user.username, ch.removal_scope, ch.destination_room, ch.keeping_spot,
            ch.supervisor_name, ch.purpose, ch.status,
            ch.checked_out_at.isoformat() if ch.checked_out_at else '',
            ch.expected_return_at.isoformat() if ch.expected_return_at else '',
            ch.returned_at.isoformat() if ch.returned_at else '',
            ch.return_notes,
        ])

    # Sheet 5: Usage Logs
    ws5 = wb.create_sheet('Usage Logs')
    ws5.append([
        'id', 'created_at', 'lab_code', 'container_code', 'item_name', 'user',
        'amount_entered', 'unit_entered', 'amount_container_unit', 'corrected_amount',
        'status', 'purpose', 'review_note',
    ])
    logs = UsageLog.objects.select_related('container', 'container__item', 'container__lab', 'user').order_by('-created_at')
    if lab_ids is not None:
        logs = logs.filter(container__lab_id__in=lab_ids)
    for log in logs:
        ws5.append([
            log.id, log.created_at.isoformat(), log.container.lab.code,
            log.container.container_code, log.container.item.name, log.user.username,
            _fmt_decimal(log.amount_entered), log.unit_entered,
            _fmt_decimal(log.amount_container_unit),
            _fmt_decimal(log.corrected_amount_container_unit),
            log.status, log.purpose, log.review_note,
        ])

    # Sheet 6: Stock Ledger
    ws6 = wb.create_sheet('Stock Ledger')
    ws6.append([
        'id', 'created_at', 'lab_code', 'container_code', 'item_name',
        'entry_type', 'delta_quantity', 'before_quantity', 'after_quantity',
        'unit', 'actor', 'source_reference', 'note',
    ])
    entries = LedgerEntry.objects.select_related('container', 'container__item', 'container__lab', 'actor').order_by('-created_at')
    if lab_ids is not None:
        entries = entries.filter(container__lab_id__in=lab_ids)
    for e in entries:
        ws6.append([
            e.id, e.created_at.isoformat(), e.container.lab.code,
            e.container.container_code, e.container.item.name,
            e.entry_type, _fmt_decimal(e.delta_quantity),
            _fmt_decimal(e.before_quantity), _fmt_decimal(e.after_quantity),
            e.unit, e.actor.username, e.source_reference, e.note,
        ])

    # Metadata sheet
    ws_meta = wb.create_sheet('Backup Info')
    ws_meta.append(['Generated At', timezone.now().isoformat()])
    ws_meta.append(['Quantity Mode', quantity_mode])
    ws_meta.append(['Scope', 'All Labs' if lab_ids is None else f'Lab IDs: {lab_ids}'])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
