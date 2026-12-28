import csv
import datetime
import io
from decimal import Decimal, InvalidOperation

import openpyxl
from django.db import transaction

from labs.models import Lab, Location
from .models import ChemicalProfile, Container, Item, StorageGroup, Supplier
from .services import adjust_container_stock, receive_container, transfer_container

TEMPLATE_HEADERS = [
    'lab_code',
    'location_code',
    'item_name',
    'sku',
    'cas_number',
    'formula',
    'category',
    'hazard_level',
    'ghs_pictograms',
    'is_controlled',
    'storage_group_code',
    'density_g_per_ml',
    'reorder_level',
    'container_code',
    'lot_number',
    'supplier_name',
    'initial_quantity',
    'unit',
    'received_date',
    'expiry_date',
    'notes',
]


def build_import_template_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Inventory Import'
    ws.append(TEMPLATE_HEADERS)
    ws.append([
        'LAB-A',
        'CAB-1',
        'Acetone',
        '',
        '67-64-1',
        'C3H6O',
        'Solvent',
        'medium',
        'flammable,irritant',
        'false',
        'FLAM',
        '0.7845',
        '500',
        '',
        'LOT-2026-01',
        'Sigma-Aldrich',
        '2500',
        'mL',
        '2026-01-15',
        '2028-01-15',
        'Analytical grade',
    ])
    notes_ws = wb.create_sheet('Instructions')
    notes_ws.append(['Field', 'Notes'])
    notes_ws.append(['lab_code', 'Required. Existing Lab code (e.g. LAB-A).'])
    notes_ws.append(['location_code', 'Optional. Existing Location code within that lab.'])
    notes_ws.append(['item_name', 'Required. Chemical or item name.'])
    notes_ws.append(['is_controlled', 'true or false'])
    notes_ws.append(['ghs_pictograms', 'Comma-separated (flammable, corrosive, toxic, oxidizer, irritant, etc.)'])
    notes_ws.append(['initial_quantity', 'Required positive number.'])
    notes_ws.append(['unit', 'Required (mL, L, g, kg, mg, pcs, units).'])
    notes_ws.append(['received_date / expiry_date', 'YYYY-MM-DD format.'])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_import_template_csv() -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(TEMPLATE_HEADERS)
    writer.writerow([
        'LAB-A', 'CAB-1', 'Acetone', '', '67-64-1', 'C3H6O', 'Solvent', 'medium',
        'flammable,irritant', 'false', 'FLAM', '0.7845', '500', '', 'LOT-2026-01',
        'Sigma-Aldrich', '2500', 'mL', '2026-01-15', '2028-01-15', 'Analytical grade',
    ])
    return buf.getvalue().encode('utf-8-sig')


def _parse_date(val) -> datetime.date | None:
    if val is None or val == '':
        return None
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val
    return datetime.date.fromisoformat(str(val).strip())


def _parse_bool(val) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or '').strip().lower() in ('1', 'true', 'yes', 'y')


def _read_rows(file_obj, filename: str) -> tuple[list[dict], list[dict]]:
    name_lower = (filename or '').lower()
    raw = file_obj.read()
    is_xlsx = name_lower.endswith(('.xlsx', '.xlsm')) or (isinstance(raw, bytes) and raw[:4] == b'PK\x03\x04')
    if is_xlsx:
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        headers = [str(h).strip().lower() if h is not None else '' for h in next(rows_iter, [])]
        if not headers:
            return [], [{'row': 0, 'error': 'Spreadsheet is empty.'}]
        out = []
        for idx, values in enumerate(rows_iter, start=2):
            if not any(v is not None and str(v).strip() != '' for v in values):
                continue
            row_dict = {headers[i]: (values[i] if i < len(values) else None) for i in range(len(headers)) if headers[i]}
            row_dict['_row_num'] = idx
            out.append(row_dict)
        return out, []

    text = raw.decode('utf-8-sig') if isinstance(raw, bytes) else raw
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], [{'row': 0, 'error': 'CSV file is empty or missing headers.'}]
    out = []
    for idx, r in enumerate(reader, start=2):
        row_dict = {k.strip().lower(): v for k, v in r.items() if k}
        row_dict['_row_num'] = idx
        out.append(row_dict)
    return out, []


def import_inventory_file(
    file_obj,
    *,
    filename: str,
    actor,
    dry_run: bool = False,
    existing_mode: str = 'skip',
) -> dict:
    rows, init_errors = _read_rows(file_obj, filename)
    if init_errors:
        return {
            'dry_run': dry_run,
            'valid_count': 0,
            'imported_count': 0,
            'updated_count': 0,
            'skipped_count': 0,
            'error_count': len(init_errors),
            'errors': init_errors,
            'preview': [],
        }

    errors = []
    parsed_rows = []
    allowed_lab_ids = None if (actor.is_chemist or actor.effective_sys_admin) else set(actor.managed_lab_ids(['technical_officer']))

    for r in rows:
        row_num = r['_row_num']
        lab_code = str(r.get('lab_code') or '').strip()
        item_name = str(r.get('item_name') or '').strip()
        unit = str(r.get('unit') or '').strip()
        qty_raw = r.get('initial_quantity')

        if not lab_code or not item_name or not unit or qty_raw in (None, ''):
            errors.append({'row': row_num, 'error': 'lab_code, item_name, initial_quantity, and unit are required.'})
            continue

        lab = Lab.objects.filter(code__iexact=lab_code).first()
        if not lab:
            errors.append({'row': row_num, 'error': f'Unknown lab_code "{lab_code}".'})
            continue
        if allowed_lab_ids is not None and lab.id not in allowed_lab_ids:
            errors.append({'row': row_num, 'error': f'You do not have permission to import into lab "{lab.code}".'})
            continue

        location = None
        loc_code = str(r.get('location_code') or '').strip()
        if loc_code:
            location = Location.objects.filter(lab=lab, code__iexact=loc_code).first()
            if not location:
                errors.append({'row': row_num, 'error': f'Unknown location_code "{loc_code}" in lab "{lab.code}".'})
                continue

        try:
            qty = Decimal(str(qty_raw).strip())
            if qty < 0 or (qty == 0 and existing_mode != 'update' and not r.get('container_code')):
                raise InvalidOperation()
        except InvalidOperation:
            errors.append({'row': row_num, 'error': f'Invalid initial_quantity "{qty_raw}".'})
            continue

        container_code_val = str(r.get('container_code') or '').strip()
        existing_container = Container.objects.filter(container_code=container_code_val).first() if container_code_val else None
        if existing_container and existing_mode == 'error':
            errors.append({'row': row_num, 'error': f'Container code "{container_code_val}" already exists.'})
            continue
        if not existing_container and qty <= 0:
            errors.append({'row': row_num, 'error': f'New container requires positive initial_quantity (got "{qty_raw}").'})
            continue

        try:
            reorder = Decimal(str(r.get('reorder_level') or '0').strip() or '0')
            density_raw = str(r.get('density_g_per_ml') or '').strip()
            density = Decimal(density_raw) if density_raw else None
        except InvalidOperation:
            errors.append({'row': row_num, 'error': 'Invalid numeric reorder_level or density_g_per_ml.'})
            continue

        try:
            received_date = _parse_date(r.get('received_date'))
            expiry_date = _parse_date(r.get('expiry_date'))
        except ValueError:
            errors.append({'row': row_num, 'error': 'Invalid date format (expected YYYY-MM-DD).'})
            continue

        sg_code = str(r.get('storage_group_code') or '').strip()
        storage_group = None
        if sg_code:
            storage_group = StorageGroup.objects.filter(code__iexact=sg_code).first()
            if not storage_group:
                errors.append({'row': row_num, 'error': f'Unknown storage_group_code "{sg_code}".'})
                continue

        parsed_rows.append({
            'row': row_num,
            'lab': lab,
            'location': location,
            'item_name': item_name,
            'sku': str(r.get('sku') or '').strip(),
            'cas_number': str(r.get('cas_number') or '').strip(),
            'formula': str(r.get('formula') or '').strip(),
            'category': str(r.get('category') or 'Other').strip() or 'Other',
            'hazard_level': str(r.get('hazard_level') or 'low').strip().lower() or 'low',
            'ghs_pictograms': [p.strip() for p in str(r.get('ghs_pictograms') or '').split(',') if p.strip()],
            'is_controlled': _parse_bool(r.get('is_controlled')),
            'storage_group': storage_group,
            'density': density,
            'reorder_level': reorder,
            'container_code': container_code_val,
            'existing_container': existing_container,
            'action': ('skip' if existing_container and existing_mode == 'skip' else ('update' if existing_container else 'create')),
            'lot_number': str(r.get('lot_number') or '').strip(),
            'supplier_name': str(r.get('supplier_name') or '').strip(),
            'initial_quantity': qty,
            'unit': unit,
            'received_date': received_date,
            'expiry_date': expiry_date,
            'notes': str(r.get('notes') or '').strip(),
        })

    preview = [
        {
            'row': p['row'],
            'action': p['action'],
            'container_code': p['container_code'] or '(auto)',
            'lab_code': p['lab'].code,
            'location_code': p['location'].code if p['location'] else '',
            'item_name': p['item_name'],
            'initial_quantity': str(p['initial_quantity']),
            'unit': p['unit'],
        }
        for p in parsed_rows
    ]

    if dry_run or errors:
        return {
            'dry_run': dry_run,
            'valid_count': len(parsed_rows),
            'imported_count': 0,
            'updated_count': 0,
            'skipped_count': sum(1 for p in parsed_rows if p['action'] == 'skip'),
            'error_count': len(errors),
            'preview': preview,
            'errors': errors,
            'created_containers': [],
        }

    created_codes = []
    updated_codes = []
    skipped_codes = []
    warnings = []
    with transaction.atomic():
        for p in parsed_rows:
            if p['action'] == 'skip':
                skipped_codes.append(p['container_code'])
                continue

            if p['action'] == 'update':
                existing = p['existing_container']
                if p['location'] and existing.location_id != p['location'].id:
                    _, warn = transfer_container(
                        container_id=existing.id,
                        target_location=p['location'],
                        actor=actor,
                        note='Updated via bulk import',
                    )
                    if warn:
                        warnings.append({'row': p['row'], 'container_code': existing.container_code, 'warning': warn})
                if p['initial_quantity'] != existing.current_quantity and existing.status != Container.STATUS_DISPOSED:
                    adjust_container_stock(
                        container_id=existing.id,
                        new_quantity=p['initial_quantity'],
                        actor=actor,
                        note='Updated via bulk import',
                    )
                    existing.refresh_from_db()
                existing.lot_number = p['lot_number']
                existing.expiry_date = p['expiry_date']
                existing.notes = p['notes']
                existing.save(update_fields=['lot_number', 'expiry_date', 'notes', 'updated_at'])
                updated_codes.append(existing.container_code)
                continue

            item = None
            if p['sku']:
                item = Item.objects.filter(sku=p['sku']).first()
            if not item and p['cas_number']:
                prof = ChemicalProfile.objects.select_related('item').filter(cas_number=p['cas_number']).first()
                if prof:
                    item = prof.item
            if not item:
                item = Item.objects.filter(name__iexact=p['item_name'], item_type=Item.TYPE_CHEMICAL).first()

            if not item:
                item = Item.objects.create(
                    sku=p['sku'],
                    name=p['item_name'],
                    item_type=Item.TYPE_CHEMICAL,
                    category=p['category'],
                    default_unit=p['unit'],
                    reorder_level=p['reorder_level'],
                )
                ChemicalProfile.objects.create(
                    item=item,
                    cas_number=p['cas_number'],
                    formula=p['formula'],
                    density_g_per_ml=p['density'],
                    hazard_level=p['hazard_level'] if p['hazard_level'] in dict(ChemicalProfile.HAZARD_CHOICES) else ChemicalProfile.HAZARD_LOW,
                    ghs_pictograms=p['ghs_pictograms'],
                    is_controlled=p['is_controlled'],
                    storage_group=p['storage_group'],
                )

            supplier = None
            if p['supplier_name']:
                supplier, _ = Supplier.objects.get_or_create(name=p['supplier_name'])

            container_kwargs = {
                'item': item,
                'lab': p['lab'],
                'supplier': supplier,
                'lot_number': p['lot_number'],
                'initial_quantity': p['initial_quantity'],
                'current_quantity': p['initial_quantity'],
                'unit': p['unit'],
                'expiry_date': p['expiry_date'],
                'notes': p['notes'],
            }
            if p['container_code']:
                container_kwargs['container_code'] = p['container_code']
            if p['received_date']:
                container_kwargs['received_date'] = p['received_date']

            container, warn = receive_container(
                actor=actor,
                location=p['location'],
                **container_kwargs,
            )
            created_codes.append(container.container_code)
            if warn:
                warnings.append({'row': p['row'], 'container_code': container.container_code, 'warning': warn})

    return {
        'dry_run': False,
        'valid_count': len(parsed_rows),
        'imported_count': len(created_codes),
        'updated_count': len(updated_codes),
        'skipped_count': len(skipped_codes),
        'error_count': 0,
        'preview': preview,
        'errors': [],
        'warnings': warnings,
        'created_containers': created_codes,
        'updated_containers': updated_codes,
        'skipped_containers': skipped_codes,
    }
