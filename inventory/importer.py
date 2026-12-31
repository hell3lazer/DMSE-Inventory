from collections import Counter
import csv
import datetime
import io
import re
from decimal import Decimal, InvalidOperation

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from django.db import transaction

from labs.models import Lab, Location
from .models import (
    ChemicalProfile,
    Container,
    Item,
    StorageGroup,
    Supplier,
    allocate_next_container_code,
    allocate_next_item_sku,
)
from .services import (
    adjust_container_stock,
    assign_unassigned_container,
    dispose_container,
    receive_container,
    transfer_container,
)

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
    'manufacturer_sku',
    'supplier_name',
    'initial_quantity',
    'unit',
    'received_date',
    'expiry_date',
    'notes',
    'qr_url',
]

CONTAINER_REQUIRED_HEADERS = ['lab_code', 'item_name', 'initial_quantity', 'unit']
CONTAINER_AUTO_HEADERS = ['sku', 'container_code', 'qr_url']
CONTAINER_OPTIONAL_HEADERS = [
    h for h in TEMPLATE_HEADERS
    if h not in CONTAINER_REQUIRED_HEADERS and h not in CONTAINER_AUTO_HEADERS
]

CONTAINER_FIELD_NOTES = {
    'id': 'Database ID for matching existing rows during Merge/Overwrite. Leave blank for new containers.',
    'lab_code': 'Existing laboratory code (e.g., DMSE-ANA). Required for new rows and assigning unassigned QRs.',
    'location_code': 'Existing storage location code within that exact lab_code.',
    'item_name': 'Chemical or item name. Required for new rows and assigning unassigned QRs.',
    'sku': 'Internal catalogue SKU. Blank auto-generates CHEM-XXXXX / GLAS-XXXXX; preserved on merge/overwrite.',
    'cas_number': 'CAS Registry Number formatted as text (e.g., 67-64-1). Excel date-formatted values are rejected.',
    'formula': 'Chemical formula (e.g., C3H6O).',
    'category': 'Item category (e.g., Solvent, Acid, Reagent).',
    'hazard_level': 'low, medium, high, or extreme.',
    'ghs_pictograms': 'Comma-separated (flammable, corrosive, toxic, oxidizer, irritant, etc.).',
    'is_controlled': 'true or false (requires Chemist confirmation if true).',
    'storage_group_code': 'Existing storage compatibility group code (e.g., FLAM, ACID).',
    'density_g_per_ml': 'Positive numeric density (g/mL) for mass↔volume conversions.',
    'reorder_level': 'Low-stock alert threshold in default unit.',
    'container_code': 'Unique bottle code (e.g., DMSE-CH-000001). Blank auto-generates sequentially.',
    'lot_number': 'Vendor batch/lot number (stored as text).',
    'manufacturer_sku': 'Optional manufacturer/catalog SKU or part number (stored as text).',
    'supplier_name': 'Supplier name (auto-created if new).',
    'initial_quantity': 'Positive quantity for new/unassigned containers; current stock target on merge/overwrite.',
    'unit': 'Measurement unit (mL, L, uL, g, mg, kg, pcs, units).',
    'received_date': 'YYYY-MM-DD format.',
    'expiry_date': 'YYYY-MM-DD format.',
    'notes': 'Free-text notes.',
    'qr_url': 'Canonical /q/<code> link or custom URL. Ignored on blank-code rows if copied from an assigned bottle.',
}

TEXT_FORMAT_HEADERS = {
    'code', 'lab_code', 'location_code', 'cabinet_type_code', 'storage_group_code',
    'sku', 'item_sku', 'cas_number', 'container_code', 'lot_number', 'manufacturer_sku',
    'asset_tag', 'serial_number', 'student_or_staff_id', 'phone', 'incharge_phone',
    'qr_url',
}

_CAS_PATTERN = re.compile(r'^\d{2,7}-\d{2}-\d$')
_ISO_DATE_LIKE = re.compile(r'^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?$')

_FILL_REQUIRED = PatternFill(start_color='FDE8E6', end_color='FDE8E6', fill_type='solid')
_FILL_AUTO = PatternFill(start_color='E8EEFA', end_color='E8EEFA', fill_type='solid')
_FILL_OPTIONAL = PatternFill(start_color='F1F5F9', end_color='F1F5F9', fill_type='solid')
_FONT_REQUIRED = Font(bold=True, color='B91C1C')
_FONT_AUTO = Font(bold=True, color='131139')
_FONT_OPTIONAL = Font(bold=True, color='475569')


def style_template_sheet(ws, headers: list[str], required_cols: list[str], auto_cols: list[str]):
    req_set = {c.lower() for c in required_cols}
    auto_set = {c.lower() for c in auto_cols}
    for idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=idx)
        key = h.lower()
        if key in req_set:
            cell.fill = _FILL_REQUIRED
            cell.font = _FONT_REQUIRED
        elif key in auto_set:
            cell.fill = _FILL_AUTO
            cell.font = _FONT_AUTO
        else:
            cell.fill = _FILL_OPTIONAL
            cell.font = _FONT_OPTIONAL
        cell.alignment = Alignment(horizontal='left', vertical='center')
        if key in TEXT_FORMAT_HEADERS:
            ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].number_format = '@'
        ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = max(14, min(30, len(h) + 6))
    ws.freeze_panes = 'A2'


def apply_xlsx_text_formats(ws, headers: list[str]):
    """Format code/CAS/SKU/ID/lot columns as Excel Text (@) so Excel stops turning CAS numbers into dates."""
    for idx, h in enumerate(headers, start=1):
        if h.lower() in TEXT_FORMAT_HEADERS:
            col_letter = openpyxl.utils.get_column_letter(idx)
            ws.column_dimensions[col_letter].number_format = '@'
            for row_idx in range(2, ws.max_row + 1):
                c = ws.cell(row=row_idx, column=idx)
                c.number_format = '@'
                if c.value is not None and not isinstance(c.value, str):
                    c.value = str(c.value)


def append_schema_sheet(wb, sheet_title: str, headers: list[str], required_cols: list[str], auto_cols: list[str], notes_map: dict[str, str]):
    req_set = {c.lower() for c in required_cols}
    auto_set = {c.lower() for c in auto_cols}
    ws = wb.create_sheet(sheet_title[:31])
    ws.append(['Column Header', 'Requirement', 'Description / Format'])
    for idx in range(1, 4):
        c = ws.cell(row=1, column=idx)
        c.fill = _FILL_AUTO
        c.font = _FONT_AUTO
    for h in headers:
        key = h.lower()
        if key in req_set:
            req_label = 'Required (new rows)'
        elif key in auto_set:
            req_label = 'Auto-Generated (Optional)'
        else:
            req_label = 'Optional'
        ws.append([h, req_label, notes_map.get(key, '')])
    ws.column_dimensions['A'].width = 24
    ws.column_dimensions['B'].width = 26
    ws.column_dimensions['C'].width = 72
    ws.freeze_panes = 'A2'


def validate_cas_number(val) -> tuple[str, str | None]:
    """Validate CAS registry numbers and catch Excel date auto-conversion bugs (e.g., 75-09-2 -> 1975-09-02)."""
    if val is None or val == '':
        return '', None
    if isinstance(val, (datetime.date, datetime.datetime)):
        iso = val.date().isoformat() if isinstance(val, datetime.datetime) else val.isoformat()
        return '', (
            f'CAS number "{iso}" was converted to a Date by Excel. '
            'Format the cas_number column as Text (@) and re-enter it (e.g., 75-09-2 instead of a date).'
        )
    s = str(val).strip()
    if not s:
        return '', None
    if _ISO_DATE_LIKE.match(s):
        return '', (
            f'CAS number "{s}" looks like an Excel auto-converted date. '
            'Format the cas_number column as Text (@) and restore the real CAS format (e.g., 75-09-2).'
        )
    if not _CAS_PATTERN.match(s):
        return '', f'Invalid CAS number format "{s}". Expected digits-digits-digit (e.g., 67-64-1 or 75-09-2).'
    return s, None


def extract_canonical_qr_code(qr_url_raw: str) -> str:
    qr_url = (qr_url_raw or '').strip()
    if not qr_url:
        return ''
    match = re.search(r'/q/([^/?#\s]+)', qr_url)
    return match.group(1).strip() if match else ''


def extract_qr_and_code(qr_url_raw: str, container_code_raw: str) -> tuple[str, str]:
    """
    Recover container_code from '/q/<code>' in qr_url when container_code is blank.
    Preserve custom/legacy URLs verbatim in custom_qr_url.
    """
    qr_url = (qr_url_raw or '').strip()
    code = (container_code_raw or '').strip()
    if not qr_url:
        return code, ''

    extracted = extract_canonical_qr_code(qr_url)
    if not code and extracted:
        code = extracted

    if extracted and code and extracted.lower() == code.lower():
        return code, ''
    return code, qr_url


def build_import_template_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Containers'
    ws.append(TEMPLATE_HEADERS)
    sample = [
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
        '179124-2.5L',
        'Sigma-Aldrich',
        '2500',
        'mL',
        '2026-01-15',
        '2028-01-15',
        'Analytical grade',
        '',
    ]
    ws.append(sample)
    style_template_sheet(ws, TEMPLATE_HEADERS, CONTAINER_REQUIRED_HEADERS, CONTAINER_AUTO_HEADERS)
    apply_xlsx_text_formats(ws, TEMPLATE_HEADERS)
    append_schema_sheet(
        wb,
        'Schema & Instructions',
        TEMPLATE_HEADERS,
        CONTAINER_REQUIRED_HEADERS,
        CONTAINER_AUTO_HEADERS,
        CONTAINER_FIELD_NOTES,
    )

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
        '179124-2.5L', 'Sigma-Aldrich', '2500', 'mL', '2026-01-15', '2028-01-15',
        'Analytical grade', '',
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


def read_rows_with_headers(file_obj, filename: str) -> tuple[list[dict], list[str], list[dict]]:
    name_lower = (filename or '').lower()
    raw = file_obj.read()
    is_xlsx = name_lower.endswith(('.xlsx', '.xlsm')) or (isinstance(raw, bytes) and raw[:4] == b'PK\x03\x04')
    if is_xlsx:
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        headers = [str(h).strip().lower() if h is not None else '' for h in next(rows_iter, [])]
        clean_headers = [h for h in headers if h]
        if not clean_headers:
            return [], [], [{'row': 0, 'error': 'Spreadsheet is empty.'}]
        out = []
        for idx, values in enumerate(rows_iter, start=2):
            if not any(v is not None and str(v).strip() != '' for v in values):
                continue
            row_dict = {headers[i]: (values[i] if i < len(values) else None) for i in range(len(headers)) if headers[i]}
            row_dict['_row_num'] = idx
            out.append(row_dict)
        return out, clean_headers, []

    text = raw.decode('utf-8-sig') if isinstance(raw, bytes) else raw
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], [], [{'row': 0, 'error': 'CSV file is empty or missing headers.'}]
    clean_headers = [k.strip().lower() for k in reader.fieldnames if k and k.strip()]
    out = []
    for idx, r in enumerate(reader, start=2):
        if not any(v is not None and str(v).strip() != '' for v in r.values()):
            continue
        row_dict = {k.strip().lower(): v for k, v in r.items() if k}
        row_dict['_row_num'] = idx
        out.append(row_dict)
    return out, clean_headers, []


def _read_rows(file_obj, filename: str) -> tuple[list[dict], list[dict]]:
    rows, _headers, errs = read_rows_with_headers(file_obj, filename)
    return rows, errs


def _unknown_header_warnings(headers: list[str], known_headers: list[str]) -> list[dict]:
    known = {h.lower() for h in known_headers}
    unknown = [h for h in headers if h and h.lower() not in known]
    if not unknown:
        return []
    return [{
        'row': 1,
        'warning': f'Unrecognized column header(s) will be ignored: {", ".join(unknown)}.',
    }]


def _resolve_item_for_row(p: dict, *, reserved_skus: set[str]):
    item = None
    if p['sku']:
        item = Item.objects.filter(sku__iexact=p['sku']).first()
    if not item and p['cas_number']:
        prof = ChemicalProfile.objects.select_related('item').filter(cas_number__iexact=p['cas_number']).first()
        if prof:
            item = prof.item
    if not item and p['item_name']:
        item = Item.objects.filter(name__iexact=p['item_name'], item_type=Item.TYPE_CHEMICAL).first()

    if not item:
        sku_val = p['sku'] or allocate_next_item_sku(Item.TYPE_CHEMICAL, reserved=reserved_skus)
        reserved_skus.add(sku_val)
        item = Item.objects.create(
            sku=sku_val,
            name=p['item_name'],
            item_type=Item.TYPE_CHEMICAL,
            category=p['category'] or 'Other',
            default_unit=p['unit'] or 'mL',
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
    return item


def import_inventory_file(
    file_obj,
    *,
    filename: str,
    actor,
    dry_run: bool = False,
    existing_mode: str = 'merge',
    replace_missing: bool = False,
) -> dict:
    mode = 'merge' if existing_mode == 'update' else existing_mode
    if mode not in ('merge', 'overwrite', 'skip', 'error'):
        mode = 'merge'

    rows, headers, init_errors = read_rows_with_headers(file_obj, filename)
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
            'warnings': [],
            'preview': [],
        }

    errors = []
    warnings = _unknown_header_warnings(headers, TEMPLATE_HEADERS)
    parsed_rows = []
    allowed_lab_ids = None if (actor.is_chemist or actor.effective_sys_admin) else set(actor.managed_lab_ids(['technical_officer']))

    # Count canonical QR codes appearing on blank-(id + container_code) rows to detect Excel drag/copy mistakes
    blank_row_qr_counts = Counter()
    for r in rows:
        if _parse_int_id(r.get('id')) is None and not str(r.get('container_code') or '').strip():
            extracted = extract_canonical_qr_code(str(r.get('qr_url') or ''))
            if extracted:
                blank_row_qr_counts[extracted.lower()] += 1

    seen_ids: dict[int, int] = {}
    seen_codes: dict[str, int] = {}

    for r in rows:
        row_num = r['_row_num']
        row_id = _parse_int_id(r.get('id'))
        raw_code = str(r.get('container_code') or '').strip()
        raw_qr = str(r.get('qr_url') or '').strip()
        lab_code = str(r.get('lab_code') or '').strip()
        item_name = str(r.get('item_name') or '').strip()
        unit = str(r.get('unit') or '').strip()
        qty_raw = r.get('initial_quantity')

        # Validate CAS number (catch Excel auto-converted dates)
        cas_clean, cas_err = validate_cas_number(r.get('cas_number'))
        if cas_err:
            errors.append({'row': row_num, 'error': cas_err})
            continue

        # Safely resolve container_code & custom_qr_url without letting copied qr_url hijack blank rows
        container_code_val = raw_code
        custom_qr_url = ''
        if raw_qr:
            extracted_qr = extract_canonical_qr_code(raw_qr)
            if not row_id and not raw_code and extracted_qr:
                target_by_qr = Container.objects.filter(container_code__iexact=extracted_qr).first()
                is_copied_duplicate = blank_row_qr_counts[extracted_qr.lower()] > 1
                is_already_assigned = bool(target_by_qr and target_by_qr.status != Container.STATUS_UNASSIGNED)
                if is_copied_duplicate or is_already_assigned:
                    warnings.append({
                        'row': row_num,
                        'warning': (
                            f'Ignored copied qr_url "{raw_qr}" because id and container_code are blank. '
                            'A fresh unique container_code will be auto-generated.'
                        ),
                    })
                    container_code_val = ''
                    custom_qr_url = ''
                else:
                    # Single blank-code row pointing to a pre-printed unassigned sticker or new canonical code
                    container_code_val = extracted_qr
                    custom_qr_url = ''
            else:
                container_code_val, custom_qr_url = extract_qr_and_code(raw_qr, raw_code)

        # Intra-file duplicate checks on explicit ID and container_code
        if row_id is not None:
            if row_id in seen_ids:
                errors.append({'row': row_num, 'error': f'Duplicate id "{row_id}" in uploaded sheet (first seen on row {seen_ids[row_id]}).'})
                continue
            seen_ids[row_id] = row_num
        if container_code_val:
            code_lc = container_code_val.lower()
            if code_lc in seen_codes:
                errors.append({'row': row_num, 'error': f'Duplicate container_code "{container_code_val}" in uploaded sheet (first seen on row {seen_codes[code_lc]}).'})
                continue
            seen_codes[code_lc] = row_num

        # Match existing container by ID first, then container_code
        existing_container = None
        if row_id is not None:
            existing_container = Container.objects.select_related('item', 'lab', 'location').filter(pk=row_id).first()
        if not existing_container and container_code_val:
            existing_container = Container.objects.select_related('item', 'lab', 'location').filter(container_code__iexact=container_code_val).first()

        is_assigning_unassigned = bool(existing_container and existing_container.status == Container.STATUS_UNASSIGNED)

        if existing_container and not is_assigning_unassigned and mode in ('merge', 'overwrite'):
            lab = Lab.objects.filter(code__iexact=lab_code).first() if lab_code else existing_container.lab
            if not lab:
                errors.append({'row': row_num, 'error': f'Unknown lab_code "{lab_code}".'})
                continue
        else:
            if not lab_code or not item_name or not unit or qty_raw in (None, ''):
                errors.append({
                    'row': row_num,
                    'error': (
                        'lab_code, item_name, initial_quantity, and unit are required '
                        + ('to link a pre-printed unassigned QR container.' if is_assigning_unassigned else 'for new rows.')
                    ),
                })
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
                other_loc = Location.objects.select_related('lab').filter(code__iexact=loc_code_raw).first()
                if other_loc:
                    errors.append({
                        'row': row_num,
                        'error': (
                            f'Cross-lab location mismatch: location_code "{loc_code_raw}" belongs to lab '
                            f'"{other_loc.lab.code}", not "{lab.code}".'
                        ),
                    })
                else:
                    errors.append({'row': row_num, 'error': f'Unknown location_code "{loc_code_raw}" in lab "{lab.code}".'})
                continue

        qty = None
        if qty_raw not in (None, ''):
            try:
                qty = Decimal(str(qty_raw).strip())
                if qty < 0 or (qty == 0 and (not existing_container or is_assigning_unassigned)):
                    raise InvalidOperation()
            except InvalidOperation:
                errors.append({'row': row_num, 'error': f'Invalid initial_quantity "{qty_raw}". Expected a positive number.'})
                continue
        elif not existing_container or is_assigning_unassigned:
            errors.append({'row': row_num, 'error': 'New or unassigned container requires positive initial_quantity.'})
            continue

        if existing_container and not is_assigning_unassigned and mode == 'error':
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

        if is_assigning_unassigned:
            action = 'assign'
        elif existing_container and mode == 'skip':
            action = 'skip'
        elif existing_container and mode == 'overwrite':
            action = 'overwrite'
        elif existing_container:
            action = 'merge'
        else:
            action = 'create'

        parsed_rows.append({
            'row': row_num,
            'id': row_id,
            'lab': lab,
            'location': location,
            'loc_code_provided': bool(loc_code_raw),
            'item_name': item_name,
            'sku': str(r.get('sku') or '').strip(),
            'cas_number': cas_clean,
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
            'qr_provided': bool(raw_qr),
            'existing_container': existing_container,
            'action': action,
            'lot_number': str(r.get('lot_number') or '').strip(),
            'manufacturer_sku': str(r.get('manufacturer_sku') or '').strip(),
            'supplier_name': str(r.get('supplier_name') or '').strip(),
            'initial_quantity': qty,
            'unit': unit,
            'received_date': received_date,
            'expiry_date': expiry_date,
            'notes': str(r.get('notes') or '').strip(),
        })

        # Non-blocking fuzzy/near-match chemical duplicate check for new containers
        if action == 'create' and item_name:
            from .duplicates import find_potential_chemical_duplicates
            exact_exists = Item.objects.filter(name__iexact=item_name, item_type=Item.TYPE_CHEMICAL).exists()
            if not exact_exists:
                near = find_potential_chemical_duplicates(item_name, cas_clean)
                if near:
                    top = near[0]
                    warnings.append({
                        'row': row_num,
                        'warning': (
                            f'Potential duplicate chemical ({top["match_type"]} {int(round(top["similarity"]*100))}%): '
                            f'"{item_name}" is similar to existing "{top["name"]}" ({top["sku"]}).'
                        ),
                    })

    # Compute exact preview codes for auto-generated rows so preview mirrors real distinct sequential codes
    reserved_preview_codes: set[str] = {
        p['container_code'] for p in parsed_rows if p['container_code'] and not p['existing_container']
    }
    preview = []
    for p in parsed_rows:
        if p['existing_container']:
            preview_code = p['existing_container'].container_code
        elif p['container_code']:
            preview_code = p['container_code']
        else:
            preview_code = allocate_next_container_code('DMSE-CH', reserved=reserved_preview_codes)
            reserved_preview_codes.add(preview_code)

        preview.append({
            'row': p['row'],
            'action': p['action'],
            'container_code': preview_code,
            'lab_code': p['lab'].code,
            'location_code': p['location'].code if p['location'] else (p['existing_container'].location.code if p['existing_container'] and p['existing_container'].location else ''),
            'item_name': p['item_name'] or (p['existing_container'].item.name if p['existing_container'] and p['existing_container'].item_id else ''),
            'manufacturer_sku': p['manufacturer_sku'] or (p['existing_container'].manufacturer_sku if p['existing_container'] else ''),
            'initial_quantity': str(p['initial_quantity'] if p['initial_quantity'] is not None else (p['existing_container'].current_quantity if p['existing_container'] else '')),
            'unit': p['unit'] or (p['existing_container'].unit if p['existing_container'] else ''),
            'qr_url': p['custom_qr_url'] or f'/q/{preview_code}',
        })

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
            'warnings': warnings,
            'created_containers': [],
        }

    created_codes = []
    updated_codes = []
    skipped_codes = []
    removed_codes = []
    touched_ids = set()
    reserved_codes: set[str] = {p['container_code'] for p in parsed_rows if p['container_code']}
    reserved_skus: set[str] = {p['sku'] for p in parsed_rows if p['sku']}

    with transaction.atomic():
        for p in parsed_rows:
            if p['action'] == 'skip':
                skipped_codes.append(p['existing_container'].container_code)
                touched_ids.add(p['existing_container'].id)
                continue

            if p['action'] == 'assign':
                existing = p['existing_container']
                item = _resolve_item_for_row(p, reserved_skus=reserved_skus)
                supplier = Supplier.objects.get_or_create(name=p['supplier_name'])[0] if p['supplier_name'] else None
                _, warn = assign_unassigned_container(
                    container_id=existing.id,
                    actor=actor,
                    item=item,
                    lab=p['lab'],
                    location=p['location'],
                    supplier=supplier,
                    lot_number=p['lot_number'],
                    manufacturer_sku=p['manufacturer_sku'],
                    initial_quantity=p['initial_quantity'],
                    unit=p['unit'],
                    received_date=p['received_date'],
                    expiry_date=p['expiry_date'],
                    notes=p['notes'],
                )
                touched_ids.add(existing.id)
                updated_codes.append(existing.container_code)
                if warn:
                    warnings.append({'row': p['row'], 'container_code': existing.container_code, 'warning': warn})
                continue

            if p['action'] in ('merge', 'overwrite'):
                existing = p['existing_container']
                touched_ids.add(existing.id)
                is_overwrite = p['action'] == 'overwrite'

                # Allow re-linking item if a different explicit SKU or name is supplied
                if p['sku'] and existing.item_id and existing.item.sku.lower() != p['sku'].lower():
                    existing.item = _resolve_item_for_row(p, reserved_skus=reserved_skus)
                elif p['item_name'] and existing.item_id and existing.item.name.lower() != p['item_name'].lower() and not p['sku']:
                    existing.item = _resolve_item_for_row(p, reserved_skus=reserved_skus)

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
                elif p['lab'] and existing.lab_id != p['lab'].id and not p['location']:
                    existing.lab = p['lab']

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
                    existing.manufacturer_sku = p['manufacturer_sku']
                    existing.expiry_date = p['expiry_date']
                    existing.received_date = p['received_date'] or existing.received_date
                    existing.notes = p['notes']
                    if p['unit']:
                        existing.unit = p['unit']
                    if p['qr_provided']:
                        existing.custom_qr_url = p['custom_qr_url']
                else:
                    if p['lot_number']:
                        existing.lot_number = p['lot_number']
                    if p['manufacturer_sku']:
                        existing.manufacturer_sku = p['manufacturer_sku']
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

                existing.save()
                updated_codes.append(existing.container_code)
                continue

            # Create new container with guaranteed unique sequential code
            item = _resolve_item_for_row(p, reserved_skus=reserved_skus)
            supplier = Supplier.objects.get_or_create(name=p['supplier_name'])[0] if p['supplier_name'] else None

            if p['container_code']:
                final_code = p['container_code']
            else:
                prefix = 'DMSE-CH' if item.item_type == Item.TYPE_CHEMICAL else 'DMSE-LB'
                final_code = allocate_next_container_code(prefix, reserved=reserved_codes)
            reserved_codes.add(final_code)

            container_kwargs = {
                'container_code': final_code,
                'item': item,
                'lab': p['lab'],
                'supplier': supplier,
                'lot_number': p['lot_number'],
                'manufacturer_sku': p['manufacturer_sku'],
                'initial_quantity': p['initial_quantity'],
                'current_quantity': p['initial_quantity'],
                'unit': p['unit'],
                'expiry_date': p['expiry_date'],
                'notes': p['notes'],
                'custom_qr_url': p['custom_qr_url'],
            }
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

        if replace_missing and actor.effective_sys_admin:
            for stale in Container.objects.exclude(id__in=touched_ids).exclude(status__in=[Container.STATUS_DISPOSED, Container.STATUS_UNASSIGNED]):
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
