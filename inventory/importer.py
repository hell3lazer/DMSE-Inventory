import csv
import datetime
import io
import re
from decimal import Decimal, InvalidOperation

import openpyxl
from django.db import transaction

from labs.models import Lab, Location
from .models import ChemicalProfile, Container, Item, LedgerEntry, StorageGroup, Supplier
from .services import adjust_container_stock, dispose_container, receive_container, transfer_container

TEMPLATE_HEADERS = [
    'id',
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
    'qr_url',
]


def extract_qr_and_code(qr_url_raw: str, container_code_raw: str) -> tuple[str, str]:
    """
    Recover container_code from '/q/<code>' in qr_url when container_code is blank.
    Preserve custom/legacy URLs verbatim in custom_qr_url.
    """
    qr_url = (qr_url_raw or '').strip()
    code = (container_code_raw or '').strip()
    if not qr_url:
        return code, ''

    match = re.search(r'/q/([^/?#\s]+)', qr_url)
    extracted = match.group(1).strip() if match else ''
    if not code and extracted:
        code = extracted

    # If the URL is the canonical /q/<container_code> format, keep custom_qr_url empty
    if extracted and code and extracted.lower() == code.lower():
        return code, ''
    return code, qr_url


def build_import_template_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Inventory Import'
    ws.append(TEMPLATE_HEADERS)
    ws.append([
        '',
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
        '',
    ])
    notes_ws = wb.create_sheet('Instructions')
    notes_ws.append(['Field', 'Notes'])
    notes_ws.append(['id', 'Optional. Database ID used for Merge by ID / Overwrite matching.'])
    notes_ws.append(['lab_code', 'Required. Existing Lab code (e.g. LAB-A).'])
    notes_ws.append(['location_code', 'Optional. Existing Location code within that lab.'])
    notes_ws.append(['item_name', 'Required. Chemical or item name.'])
    notes_ws.append(['sku', 'Optional. Blank auto-generates CHEM-XXXXX. Existing SKU is preserved on edit/merge.'])
    notes_ws.append(['container_code', 'Optional. Blank auto-generates DMSE-CH-XXXXXX.'])
    notes_ws.append(['qr_url', 'Optional. Exported/imported QR URL. /q/<code> links auto-extract container_code; custom URLs are preserved.'])
    notes_ws.append(['is_controlled', 'true or false'])
    notes_ws.append(['ghs_pictograms', 'Comma-separated (flammable, corrosive, toxic, oxidizer, irritant, etc.)'])
    notes_ws.append(['initial_quantity', 'Required positive number for new containers.'])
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
        '', 'LAB-A', 'CAB-1', 'Acetone', '', '67-64-1', 'C3H6O', 'Solvent', 'medium',
        'flammable,irritant', 'false', 'FLAM', '0.7845', '500', '', 'LOT-2026-01',
        'Sigma-Aldrich', '2500', 'mL', '2026-01-15', '2028-01-15', 'Analytical grade', '',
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


def _parse_int_id(val) -> int | None:
    if val is None or str(val).strip() == '':
        return None
    try:
        return int(float(str(val).strip()))
    except (ValueError, TypeError):
        return None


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
        if not any(v is not None and str(v).strip() != '' for v in r.values()):
            continue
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
    existing_mode: str = 'merge',
    replace_missing: bool = False,
) -> dict:
    # Treat legacy 'update' as 'merge'
    mode = 'merge' if existing_mode == 'update' else existing_mode
    if mode not in ('merge', 'overwrite', 'skip', 'error'):
        mode = 'merge'

    rows, init_errors = _read_rows(file_obj, filename)
    if init_errors:
        return {
            'dry_run': dry_run,
            'valid_count': 0,
            'imported_count': 0,
            'updated_count': 0,
            'skipped_count': 0,
            'removed_count': 0,
            'error_count': len(init_errors),
            'errors': init_errors,
            'preview': [],
        }

    errors = []
    parsed_rows = []
    allowed_lab_ids = None if (actor.is_chemist or actor.effective_sys_admin) else set(actor.managed_lab_ids(['technical_officer']))

    for r in rows:
        row_num = r['_row_num']
        row_id = _parse_int_id(r.get('id'))
        lab_code = str(r.get('lab_code') or '').strip()
        item_name = str(r.get('item_name') or '').strip()
        unit = str(r.get('unit') or '').strip()
        qty_raw = r.get('initial_quantity')

        container_code_val, custom_qr_url = extract_qr_and_code(
            str(r.get('qr_url') or ''),
            str(r.get('container_code') or ''),
        )

        # Match existing container by ID first, then container_code
        existing_container = None
        if row_id is not None:
            existing_container = Container.objects.filter(pk=row_id).first()
        if not existing_container and container_code_val:
            existing_container = Container.objects.filter(container_code__iexact=container_code_val).first()

        # In merge/overwrite on an existing record, lab/item/unit/qty can be left blank to keep existing
        if existing_container and mode in ('merge', 'overwrite'):
            lab = Lab.objects.filter(code__iexact=lab_code).first() if lab_code else existing_container.lab
            if not lab:
                errors.append({'row': row_num, 'error': f'Unknown lab_code "{lab_code}".'})
                continue
        else:
            if not lab_code or not item_name or not unit or qty_raw in (None, ''):
                errors.append({'row': row_num, 'error': 'lab_code, item_name, initial_quantity, and unit are required for new rows.'})
                continue
            lab = Lab.objects.filter(code__iexact=lab_code).first()
            if not lab:
                errors.append({'row': row_num, 'error': f'Unknown lab_code "{lab_code}".'})
                continue

        if allowed_lab_ids is not None and lab.id not in allowed_lab_ids:
            errors.append({'row': row_num, 'error': f'You do not have permission to import into lab "{lab.code}".'})
            continue

        location = None
        loc_code_raw = str(r.get('location_code') or '').strip()
        if loc_code_raw:
            location = Location.objects.filter(lab=lab, code__iexact=loc_code_raw).first()
            if not location:
                errors.append({'row': row_num, 'error': f'Unknown location_code "{loc_code_raw}" in lab "{lab.code}".'})
                continue

        qty = None
        if qty_raw not in (None, ''):
            try:
                qty = Decimal(str(qty_raw).strip())
                if qty < 0 or (qty == 0 and not existing_container):
                    raise InvalidOperation()
            except InvalidOperation:
                errors.append({'row': row_num, 'error': f'Invalid initial_quantity "{qty_raw}".'})
                continue
        elif not existing_container:
            errors.append({'row': row_num, 'error': 'New container requires positive initial_quantity.'})
            continue

        if existing_container and mode == 'error':
            errors.append({'row': row_num, 'error': f'Container "{existing_container.container_code}" already exists.'})
            continue

        try:
            reorder_raw = str(r.get('reorder_level') or '').strip()
            reorder = Decimal(reorder_raw) if reorder_raw else None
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

        action = (
            'skip' if (existing_container and mode == 'skip')
            else ('overwrite' if (existing_container and mode == 'overwrite')
                  else ('merge' if existing_container else 'create'))
        )

        parsed_rows.append({
            'row': row_num,
            'id': row_id,
            'lab': lab,
            'location': location,
            'loc_code_provided': bool(loc_code_raw),
            'item_name': item_name,
            'sku': str(r.get('sku') or '').strip(),
            'cas_number': str(r.get('cas_number') or '').strip(),
            'formula': str(r.get('formula') or '').strip(),
            'category': str(r.get('category') or '').strip(),
            'hazard_level': str(r.get('hazard_level') or '').strip().lower(),
            'ghs_pictograms': [p.strip() for p in str(r.get('ghs_pictograms') or '').split(',') if p.strip()],
            'ghs_provided': str(r.get('ghs_pictograms') or '').strip() != '',
            'is_controlled_raw': r.get('is_controlled'),
            'is_controlled': _parse_bool(r.get('is_controlled')),
            'storage_group': storage_group,
            'sg_provided': bool(sg_code),
            'density': density,
            'reorder_level': reorder,
            'container_code': container_code_val,
            'custom_qr_url': custom_qr_url,
            'qr_provided': str(r.get('qr_url') or '').strip() != '',
            'existing_container': existing_container,
            'action': action,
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
            'container_code': (p['existing_container'].container_code if p['existing_container'] else (p['container_code'] or '(auto)')),
            'lab_code': p['lab'].code,
            'location_code': p['location'].code if p['location'] else (p['existing_container'].location.code if p['existing_container'] and p['existing_container'].location else ''),
            'item_name': p['item_name'] or (p['existing_container'].item.name if p['existing_container'] else ''),
            'initial_quantity': str(p['initial_quantity'] if p['initial_quantity'] is not None else (p['existing_container'].current_quantity if p['existing_container'] else '')),
            'unit': p['unit'] or (p['existing_container'].unit if p['existing_container'] else ''),
            'qr_url': p['custom_qr_url'] or '(auto /q/<code>)',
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
            'removed_count': 0,
            'error_count': len(errors),
            'preview': preview,
            'errors': errors,
            'created_containers': [],
        }

    created_codes = []
    updated_codes = []
    skipped_codes = []
    removed_codes = []
    warnings = []
    touched_ids = set()

    with transaction.atomic():
        for p in parsed_rows:
            if p['action'] == 'skip':
                skipped_codes.append(p['existing_container'].container_code)
                touched_ids.add(p['existing_container'].id)
                continue

            if p['action'] in ('merge', 'overwrite'):
                existing = p['existing_container']
                touched_ids.add(existing.id)
                is_overwrite = p['action'] == 'overwrite'

                # Transfer if location changed (or overwrite clears it)
                if p['location'] and existing.location_id != p['location'].id:
                    _, warn = transfer_container(
                        container_id=existing.id,
                        target_location=p['location'],
                        actor=actor,
                        note=f'Updated via bulk {p["action"]} import',
                    )
                    if warn:
                        warnings.append({'row': p['row'], 'container_code': existing.container_code, 'warning': warn})
                    existing.refresh_from_db()
                elif is_overwrite and not p['loc_code_provided'] and existing.location_id is not None:
                    existing.location = None

                # Quantity adjustment if provided and changed
                if p['initial_quantity'] is not None and p['initial_quantity'] != existing.current_quantity and existing.status != Container.STATUS_DISPOSED:
                    adjust_container_stock(
                        container_id=existing.id,
                        new_quantity=p['initial_quantity'],
                        actor=actor,
                        note=f'Updated via bulk {p["action"]} import',
                    )
                    existing.refresh_from_db()

                # Supplier update
                if p['supplier_name']:
                    sup, _ = Supplier.objects.get_or_create(name=p['supplier_name'])
                    existing.supplier = sup
                elif is_overwrite:
                    existing.supplier = None

                if is_overwrite:
                    existing.lot_number = p['lot_number']
                    existing.expiry_date = p['expiry_date']
                    existing.received_date = p['received_date'] or existing.received_date
                    existing.notes = p['notes']
                    if p['unit']:
                        existing.unit = p['unit']
                    if p['qr_provided']:
                        existing.custom_qr_url = p['custom_qr_url']
                else:
                    # Merge: only update non-blank cells, preserving existing values & QR
                    if p['lot_number']:
                        existing.lot_number = p['lot_number']
                    if p['expiry_date']:
                        existing.expiry_date = p['expiry_date']
                    if p['received_date']:
                        existing.received_date = p['received_date']
                    if p['notes']:
                        existing.notes = p['notes']
                    if p['unit']:
                        existing.unit = p['unit']
                    if p['custom_qr_url']:
                        existing.custom_qr_url = p['custom_qr_url']

                # Always preserve existing container_code & qr_token on merge/overwrite
                existing.save()
                updated_codes.append(existing.container_code)
                continue

            # Create new container (auto-generate SKU & container_code when blank)
            item = None
            if p['sku']:
                item = Item.objects.filter(sku__iexact=p['sku']).first()
            if not item and p['cas_number']:
                prof = ChemicalProfile.objects.select_related('item').filter(cas_number__iexact=p['cas_number']).first()
                if prof:
                    item = prof.item
            if not item:
                item = Item.objects.filter(name__iexact=p['item_name'], item_type=Item.TYPE_CHEMICAL).first()

            if not item:
                item = Item.objects.create(
                    sku=p['sku'],
                    name=p['item_name'],
                    item_type=Item.TYPE_CHEMICAL,
                    category=p['category'] or 'Other',
                    default_unit=p['unit'],
                    reorder_level=p['reorder_level'] or Decimal('0'),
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
                'custom_qr_url': p['custom_qr_url'],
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
            touched_ids.add(container.id)
            created_codes.append(container.container_code)
            if warn:
                warnings.append({'row': p['row'], 'container_code': container.container_code, 'warning': warn})

        # SysAdmin-only Replace Entire Table option (retires containers with ledger history instead of deleting)
        if replace_missing and actor.effective_sys_admin:
            for stale in Container.objects.exclude(id__in=touched_ids).exclude(status=Container.STATUS_DISPOSED):
                removed_codes.append(stale.container_code)
                if stale.ledger_entries.exists():
                    dispose_container(container_id=stale.id, actor=actor, note='Retired by Replace Entire Table import')
                else:
                    stale.delete()

    return {
        'dry_run': False,
        'valid_count': len(parsed_rows),
        'imported_count': len(created_codes),
        'updated_count': len(updated_codes),
        'skipped_count': len(skipped_codes),
        'removed_count': len(removed_codes),
        'error_count': 0,
        'preview': preview,
        'errors': [],
        'warnings': warnings,
        'created_containers': created_codes,
        'updated_containers': updated_codes,
        'skipped_containers': skipped_codes,
        'removed_containers': removed_codes,
    }
