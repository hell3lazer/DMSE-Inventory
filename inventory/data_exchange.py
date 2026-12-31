import csv
import datetime
import io
import json
from decimal import Decimal, InvalidOperation

import openpyxl
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from accounts.models import AccountAuditLog, LabRole
from accounts.services import (
    generate_random_password,
    generate_unique_username,
    parse_lab_roles_string,
    record_account_audit,
    record_user_diff_audit,
    snapshot_user_state,
)
from equipment.models import CheckoutRecord, EquipmentAsset
from labs.models import CabinetType, Lab, Location
from usage.models import ContainerCheckout, UsageLog
from .exporter import _fmt_decimal, build_roundtrip_rows
from .importer import (
    CONTAINER_AUTO_HEADERS,
    CONTAINER_FIELD_NOTES,
    CONTAINER_REQUIRED_HEADERS,
    TEMPLATE_HEADERS as CONTAINER_HEADERS,
    _parse_bool,
    _parse_date,
    _parse_int_id,
    _unknown_header_warnings,
    append_schema_sheet,
    apply_xlsx_text_formats,
    import_inventory_file,
    read_rows_with_headers,
    style_template_sheet,
    validate_cas_number,
)
from .models import (
    ChemicalProfile,
    Container,
    Item,
    LedgerEntry,
    StorageCompatibilityRule,
    StorageGroup,
)

User = get_user_model()

# Strict dependency order for combined import/export
ENTITY_SPECS = [
    {
        'key': 'labs',
        'label': 'Labs',
        'sheet': 'Labs',
        'importable': True,
        'exportable': True,
        'headers': [
            'id', 'code', 'name', 'building', 'floor', 'room', 'description',
            'incharge_name', 'incharge_email', 'incharge_phone', 'is_active',
        ],
        'required_headers': ['code', 'name'],
        'auto_headers': [],
        'field_notes': {
            'code': 'Unique lab code (e.g., DMSE-SYN).',
            'name': 'Full laboratory name.',
            'is_active': 'true or false (defaults to true).',
        },
        'sample': [
            '', 'DMSE-SYN', 'Materials Synthesis Lab', 'Block B', '2', 'B201',
            'Primary synthesis lab', 'Dr. Perera', 'perera@uom.lk', '0112650000', 'true',
        ],
    },
    {
        'key': 'locations',
        'label': 'Storage Locations & Cabinets',
        'sheet': 'Locations',
        'importable': True,
        'exportable': True,
        'headers': [
            'id', 'lab_code', 'location_code', 'location_name', 'cabinet_type_code',
            'cabinet_type_name', 'cabinet', 'row', 'column', 'notes', 'is_active',
        ],
        'required_headers': ['lab_code', 'location_code', 'location_name', 'cabinet_type_code'],
        'auto_headers': [],
        'field_notes': {
            'lab_code': 'Existing owning lab code.',
            'location_code': 'Unique code inside that lab.',
            'cabinet_type_code': 'Cabinet type code (auto-created if new).',
            'cabinet': 'Cabinet label (e.g. POL-01, CS1).',
            'row': 'Row / shelf level inside cabinet.',
            'column': 'Column / bay position in that row.',
        },
        'sample': [
            '', 'DMSE-POL', 'POL-01-R1', 'POL-01 Row 1', 'GEN',
            'General Shelf / Cabinet', 'POL-01', '1', '', '', 'true',
        ],
    },
    {
        'key': 'storage_rules',
        'label': 'Storage Groups & Rules',
        'sheet': 'Storage Rules',
        'importable': True,
        'exportable': True,
        'headers': [
            'id', 'storage_group_code', 'storage_group_name', 'cabinet_type_code',
            'cabinet_type_name', 'rule_mode', 'note',
        ],
        'required_headers': ['storage_group_code', 'cabinet_type_code'],
        'auto_headers': [],
        'field_notes': {
            'rule_mode': 'allowed, warn, or block (defaults to warn).',
        },
        'sample': [
            '', 'FLAM', 'Flammables', 'ACID', 'Corrosives / Acid Cabinet',
            'block', 'Never store flammables with acids',
        ],
    },
    {
        'key': 'catalogue',
        'label': 'Chemical & Item Catalogue',
        'sheet': 'Catalogue',
        'importable': True,
        'exportable': True,
        'headers': [
            'id', 'sku', 'name', 'item_type', 'category', 'default_unit', 'reorder_level',
            'description', 'cas_number', 'formula', 'molecular_weight', 'physical_state',
            'density_g_per_ml', 'hazard_level', 'signal_word', 'ghs_pictograms',
            'h_statements', 'p_statements', 'safety_notes', 'storage_group_code',
            'is_controlled', 'regulation_category', 'sds_url', 'sds_revision_date', 'is_active',
        ],
        'required_headers': ['name'],
        'auto_headers': ['sku'],
        'field_notes': {
            'sku': 'Blank auto-generates CHEM-XXXXX / GLAS-XXXXX; preserved on merge/overwrite.',
            'cas_number': 'Stored as text (e.g., 67-64-1). Excel date values are rejected.',
            'item_type': 'chemical, glassware, equipment, or consumable.',
        },
        'sample': [
            '', '', 'Acetone (AR)', 'chemical', 'Solvent', 'mL', '500',
            'Analytical grade solvent', '67-64-1', 'C3H6O', '58.08', 'liquid',
            '0.7845', 'medium', 'Warning', 'flammable,irritant',
            'H225', 'P210', 'Keep away from sparks', 'FLAM',
            'false', '', '', '', 'true',
        ],
    },
    {
        'key': 'containers',
        'label': 'Inventory Containers (Bottles)',
        'sheet': 'Containers',
        'importable': True,
        'exportable': True,
        'headers': list(CONTAINER_HEADERS),
        'required_headers': list(CONTAINER_REQUIRED_HEADERS),
        'auto_headers': list(CONTAINER_AUTO_HEADERS),
        'field_notes': dict(CONTAINER_FIELD_NOTES),
        'sample': [
            '', 'DMSE-SYN', 'SYN-F1', 'Acetone (AR)', '', '67-64-1', 'C3H6O',
            'Solvent', 'medium', 'flammable,irritant', 'false', 'FLAM', '0.7845',
            '500', '', 'LOT-2026-01', '179124-2.5L', 'Sigma-Aldrich', '2500', 'mL',
            '2026-01-15', '2028-01-15', 'Analytical grade', '',
        ],
    },
    {
        'key': 'equipment',
        'label': 'Equipment Assets',
        'sheet': 'Equipment',
        'importable': True,
        'exportable': True,
        'headers': [
            'id', 'asset_tag', 'item_sku', 'item_name', 'item_type', 'serial_number',
            'lab_code', 'location_code', 'status', 'last_calibrated_date',
            'calibration_due_date', 'maintenance_notes',
        ],
        'required_headers': ['asset_tag', 'item_name', 'lab_code'],
        'auto_headers': ['item_sku'],
        'field_notes': {
            'location_code': 'Must belong to the specified lab_code.',
            'status': 'available, checked_out, maintenance, or retired.',
        },
        'sample': [
            '', 'DMSE-EQ-001', '', 'Analytical Balance 0.1mg', 'equipment', 'SN-90210',
            'DMSE-SYN', '', 'available', '2026-01-10', '2027-01-10', '',
        ],
    },
    {
        'key': 'users',
        'label': 'Users, Roles & Provisioning',
        'sheet': 'Users & Roles',
        'importable': True,
        'exportable': True,
        'headers': [
            'id', 'username', 'email', 'first_name', 'last_name', 'student_or_staff_id',
            'phone', 'department', 'is_active', 'is_student', 'is_chemist',
            'is_academic_staff', 'is_sys_admin', 'lab_roles',
        ],
        'required_headers': ['email'],
        'auto_headers': ['username'],
        'field_notes': {
            'username': 'Blank auto-generates unique username from ID, email, or name.',
            'lab_roles': 'Semicolon-separated LAB_CODE:role (e.g., DMSE-SYN:technical_officer).',
        },
        'sample': [
            '', 's2026001', 's2026001@uom.lk', 'Amaya', 'Perera', '260001A',
            '', 'DMSE', 'true', 'true', 'false', 'false', 'false', '',
        ],
    },
    # Export-only audit tables
    {
        'key': 'off_shelf',
        'label': 'Off-Shelf & Out-of-Lab Checkouts (Audit)',
        'sheet': 'Off-Shelf Checkouts',
        'importable': False,
        'exportable': True,
        'headers': [
            'id', 'container_code', 'item_name', 'home_lab', 'user', 'removal_scope',
            'destination_room', 'keeping_spot', 'supervisor_name', 'purpose',
            'status', 'checked_out_at', 'expected_return_at', 'returned_at', 'return_notes',
        ],
        'sample': [],
    },
    {
        'key': 'usage_logs',
        'label': 'Chemical Usage Logs (Audit)',
        'sheet': 'Usage Logs',
        'importable': False,
        'exportable': True,
        'headers': [
            'id', 'created_at', 'lab_code', 'container_code', 'item_name', 'user',
            'amount_entered', 'unit_entered', 'amount_container_unit', 'corrected_amount',
            'status', 'purpose', 'review_note',
        ],
        'sample': [],
    },
    {
        'key': 'equipment_checkouts',
        'label': 'Equipment Checkouts (Audit)',
        'sheet': 'Equipment Checkouts',
        'importable': False,
        'exportable': True,
        'headers': [
            'id', 'asset_tag', 'item_name', 'lab_code', 'borrower', 'purpose',
            'status', 'checked_out_at', 'expected_return_date', 'returned_at', 'condition_on_return',
        ],
        'sample': [],
    },
    {
        'key': 'ledger',
        'label': 'Stock Ledger (Audit)',
        'sheet': 'Stock Ledger',
        'importable': False,
        'exportable': True,
        'headers': [
            'id', 'created_at', 'lab_code', 'container_code', 'item_name',
            'entry_type', 'delta_quantity', 'before_quantity', 'after_quantity',
            'unit', 'actor', 'source_reference', 'note',
        ],
        'sample': [],
    },
    {
        'key': 'account_audits',
        'label': 'Account Audit Logs (Audit)',
        'sheet': 'Account Audits',
        'importable': False,
        'exportable': True,
        'headers': [
            'id', 'created_at', 'action', 'target_username', 'actor_username',
            'source', 'summary', 'changes',
        ],
        'sample': [],
    },
]

SPEC_BY_KEY = {s['key']: s for s in ENTITY_SPECS}
SPEC_BY_SHEET = {s['sheet'].lower(): s for s in ENTITY_SPECS}


def can_user_import_entity(user, key: str) -> bool:
    if not user or not user.is_authenticated or getattr(user, 'is_guest', False):
        return False
    spec = SPEC_BY_KEY.get(key)
    if not spec or not spec['importable']:
        return False
    if user.effective_sys_admin:
        return True
    if key == 'labs':
        return False
    if key in ('storage_rules', 'catalogue'):
        return bool(user.is_chemist)
    if key in ('locations', 'containers', 'equipment'):
        return bool(user.is_chemist or user.is_any_technical_officer())
    if key == 'users':
        return bool(user.is_any_technical_officer())
    return False


def can_user_export_entity(user, key: str) -> bool:
    if not user or not user.is_authenticated or getattr(user, 'is_guest', False):
        return False
    if key not in SPEC_BY_KEY:
        return False
    if key == 'account_audits':
        return bool(user.effective_sys_admin)
    if user.effective_sys_admin or user.is_chemist or user.is_academic_staff:
        return True
    if user.is_any_technical_officer():
        return True
    return False


def get_allowed_entities_payload(user) -> list[dict]:
    out = []
    for s in ENTITY_SPECS:
        can_imp = can_user_import_entity(user, s['key'])
        can_exp = can_user_export_entity(user, s['key'])
        if can_imp or can_exp:
            req_h = s.get('required_headers', [])
            auto_h = s.get('auto_headers', [])
            opt_h = [h for h in s['headers'] if h not in req_h and h not in auto_h]
            out.append({
                'key': s['key'],
                'label': s['label'],
                'sheet': s['sheet'],
                'can_import': can_imp,
                'can_export': can_exp,
                'audit_only': not s['importable'],
                'headers': s['headers'],
                'required_headers': req_h,
                'auto_headers': auto_h,
                'optional_headers': opt_h,
                'field_notes': s.get('field_notes', {}),
            })
    return out


# ── Templates ────────────────────────────────────────────────────────────────

def build_template_bytes(entity_key: str, *, output: str = 'xlsx', user=None) -> tuple[bytes, str, str]:
    if entity_key == 'all':
        wb = openpyxl.Workbook()
        first = True
        schema_rows = []
        for spec in ENTITY_SPECS:
            if not spec['importable']:
                continue
            if user is not None and not can_user_import_entity(user, spec['key']):
                continue
            ws = wb.active if first else wb.create_sheet(spec['sheet'])
            if first:
                ws.title = spec['sheet']
                first = False
            ws.append(spec['headers'])
            if spec['sample']:
                ws.append(spec['sample'])
            req_h = spec.get('required_headers', [])
            auto_h = spec.get('auto_headers', [])
            style_template_sheet(ws, spec['headers'], req_h, auto_h)
            apply_xlsx_text_formats(ws, spec['headers'])
            notes = spec.get('field_notes', {})
            for h in spec['headers']:
                lvl = 'Required (new rows)' if h in req_h else ('Auto-Generated (Optional)' if h in auto_h else 'Optional')
                schema_rows.append([spec['sheet'], h, lvl, notes.get(h, '')])
        if first:
            wb.active.title = 'Empty'
        else:
            sws = wb.create_sheet('Schema & Instructions')
            sws.append(['Sheet', 'Column Header', 'Requirement', 'Description / Format'])
            for r in schema_rows:
                sws.append(r)
            sws.column_dimensions['A'].width = 20
            sws.column_dimensions['B'].width = 24
            sws.column_dimensions['C'].width = 26
            sws.column_dimensions['D'].width = 68
            sws.freeze_panes = 'A2'
        buf = io.BytesIO()
        wb.save(buf)
        return (
            buf.getvalue(),
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'dmse_all_import_templates.xlsx',
        )

    spec = SPEC_BY_KEY[entity_key]
    if output == 'csv':
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(spec['headers'])
        if spec['sample']:
            writer.writerow(spec['sample'])
        return buf.getvalue().encode('utf-8-sig'), 'text/csv', f'dmse_{entity_key}_template.csv'

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = spec['sheet']
    ws.append(spec['headers'])
    if spec['sample']:
        ws.append(spec['sample'])
    req_h = spec.get('required_headers', [])
    auto_h = spec.get('auto_headers', [])
    style_template_sheet(ws, spec['headers'], req_h, auto_h)
    apply_xlsx_text_formats(ws, spec['headers'])
    append_schema_sheet(wb, 'Schema & Instructions', spec['headers'], req_h, auto_h, spec.get('field_notes', {}))
    buf = io.BytesIO()
    wb.save(buf)
    return (
        buf.getvalue(),
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        f'dmse_{entity_key}_template.xlsx',
    )


# ── Row Exporters ────────────────────────────────────────────────────────────

def _scoped_lab_ids_for_export(user, requested_lab_id: int | None = None) -> list[int] | None:
    if user.effective_sys_admin or user.is_chemist or user.is_academic_staff:
        return [requested_lab_id] if requested_lab_id else None
    managed = user.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER])
    if requested_lab_id:
        return [requested_lab_id] if requested_lab_id in managed else []
    return managed


def _export_entity_rows(
    entity_key: str,
    *,
    user,
    lab_ids: list[int] | None,
    status_filter: str | None,
    quantity_mode: str,
    request=None,
) -> list[list]:
    rows: list[list] = []
    if entity_key == 'labs':
        qs = Lab.objects.all().order_by('code')
        if lab_ids is not None:
            qs = qs.filter(id__in=lab_ids)
        for obj in qs:
            rows.append([
                obj.id, obj.code, obj.name, obj.building, obj.floor, obj.room, obj.description,
                obj.incharge_name, obj.incharge_email, obj.incharge_phone,
                'true' if obj.is_active else 'false',
            ])
    elif entity_key == 'locations':
        qs = Location.objects.select_related('lab', 'cabinet_type').order_by('lab__code', 'code')
        if lab_ids is not None:
            qs = qs.filter(lab_id__in=lab_ids)
        for obj in qs:
            rows.append([
                obj.id, obj.lab.code, obj.code, obj.name, obj.cabinet_type.code, obj.cabinet_type.name,
                obj.cabinet, obj.row, obj.column, obj.notes,
                'true' if obj.is_active else 'false',
            ])
    elif entity_key == 'storage_rules':
        qs = StorageCompatibilityRule.objects.select_related('storage_group', 'cabinet_type').order_by('storage_group__code', 'cabinet_type__code')
        for obj in qs:
            rows.append([
                obj.id, obj.storage_group.code, obj.storage_group.name,
                obj.cabinet_type.code, obj.cabinet_type.name, obj.rule_mode, obj.note,
            ])
    elif entity_key == 'catalogue':
        qs = Item.objects.select_related('chemical_profile', 'chemical_profile__storage_group').order_by('sku')
        for item in qs:
            p = getattr(item, 'chemical_profile', None)
            rows.append([
                item.id, item.sku, item.name, item.item_type, item.category, item.default_unit,
                _fmt_decimal(item.reorder_level), item.description,
                p.cas_number if p else '', p.formula if p else '',
                _fmt_decimal(p.molecular_weight) if p else '',
                p.physical_state if p else '',
                _fmt_decimal(p.density_g_per_ml) if p else '',
                p.hazard_level if p else '',
                p.signal_word if p else '',
                ','.join(p.ghs_pictograms or []) if p else '',
                p.h_statements if p else '', p.p_statements if p else '', p.safety_notes if p else '',
                p.storage_group.code if (p and p.storage_group) else '',
                'true' if (p and p.is_controlled) else 'false',
                p.regulation_category if p else '',
                p.sds_url if p else '',
                p.sds_revision_date.isoformat() if (p and p.sds_revision_date) else '',
                'true' if item.is_active else 'false',
            ])
    elif entity_key == 'containers':
        qs = Container.objects.select_related(
            'item', 'item__chemical_profile', 'item__chemical_profile__storage_group',
            'lab', 'location', 'supplier',
        ).order_by('lab__code', 'container_code')
        if lab_ids is not None:
            qs = qs.filter(lab_id__in=lab_ids)
        if status_filter:
            qs = qs.filter(status=status_filter)
        for r in build_roundtrip_rows(qs, quantity_mode=quantity_mode, request=request):
            rows.append([r[h] for h in CONTAINER_HEADERS])
    elif entity_key == 'equipment':
        qs = EquipmentAsset.objects.select_related('item', 'lab', 'location').order_by('asset_tag')
        if lab_ids is not None:
            qs = qs.filter(lab_id__in=lab_ids)
        if status_filter:
            qs = qs.filter(status=status_filter)
        for a in qs:
            rows.append([
                a.id, a.asset_tag, a.item.sku, a.item.name, a.item.item_type, a.serial_number,
                a.lab.code, a.location.code if a.location else '', a.status,
                a.last_calibrated_date.isoformat() if a.last_calibrated_date else '',
                a.calibration_due_date.isoformat() if a.calibration_due_date else '',
                a.maintenance_notes,
            ])
    elif entity_key == 'users':
        qs = User.objects.prefetch_related('lab_roles__lab').order_by('username')
        if not (user.effective_sys_admin or user.is_chemist or user.is_academic_staff):
            qs = qs.filter(is_student=True)
        for u in qs:
            lr_str = ';'.join(f'{lr.lab.code}:{lr.role}' for lr in u.lab_roles.all())
            rows.append([
                u.id, u.username, u.email, u.first_name, u.last_name, u.student_or_staff_id,
                u.phone, u.department,
                'true' if u.is_active else 'false',
                'true' if u.is_student else 'false',
                'true' if u.is_chemist else 'false',
                'true' if u.is_academic_staff else 'false',
                'true' if u.is_sys_admin else 'false',
                lr_str,
            ])
    elif entity_key == 'off_shelf':
        qs = ContainerCheckout.objects.select_related('container', 'container__item', 'container__lab', 'user').order_by('-created_at')
        if lab_ids is not None:
            qs = qs.filter(container__lab_id__in=lab_ids)
        for ch in qs:
            rows.append([
                ch.id, ch.container.container_code, ch.container.item.name, ch.container.lab.code,
                ch.user.username, ch.removal_scope, ch.destination_room, ch.keeping_spot,
                ch.supervisor_name, ch.purpose, ch.status,
                ch.checked_out_at.isoformat() if ch.checked_out_at else '',
                ch.expected_return_at.isoformat() if ch.expected_return_at else '',
                ch.returned_at.isoformat() if ch.returned_at else '',
                ch.return_notes,
            ])
    elif entity_key == 'usage_logs':
        qs = UsageLog.objects.select_related('container', 'container__item', 'container__lab', 'user').order_by('-created_at')
        if lab_ids is not None:
            qs = qs.filter(container__lab_id__in=lab_ids)
        for log in qs:
            rows.append([
                log.id, log.created_at.isoformat(), log.container.lab.code,
                log.container.container_code, log.container.item.name, log.user.username,
                _fmt_decimal(log.amount_entered), log.unit_entered,
                _fmt_decimal(log.amount_container_unit),
                _fmt_decimal(log.corrected_amount_container_unit),
                log.status, log.purpose, log.review_note,
            ])
    elif entity_key == 'equipment_checkouts':
        qs = CheckoutRecord.objects.select_related('asset', 'asset__item', 'asset__lab', 'borrower').order_by('-created_at')
        if lab_ids is not None:
            qs = qs.filter(asset__lab_id__in=lab_ids)
        for rec in qs:
            rows.append([
                rec.id, rec.asset.asset_tag, rec.asset.item.name, rec.asset.lab.code,
                rec.borrower.username, rec.purpose, rec.status,
                rec.checked_out_at.isoformat() if rec.checked_out_at else '',
                rec.expected_return_date.isoformat() if rec.expected_return_date else '',
                rec.returned_at.isoformat() if rec.returned_at else '',
                rec.condition_on_return,
            ])
    elif entity_key == 'ledger':
        qs = LedgerEntry.objects.select_related('container', 'container__item', 'container__lab', 'actor').order_by('-created_at')
        if lab_ids is not None:
            qs = qs.filter(container__lab_id__in=lab_ids)
        for e in qs:
            rows.append([
                e.id, e.created_at.isoformat(),
                e.container.lab.code if e.container.lab_id else '',
                e.container.container_code,
                e.container.item.name if e.container.item_id else 'Unassigned',
                e.entry_type, _fmt_decimal(e.delta_quantity),
                _fmt_decimal(e.before_quantity), _fmt_decimal(e.after_quantity),
                e.unit, e.actor.username, e.source_reference, e.note,
            ])
    elif entity_key == 'account_audits':
        for log in AccountAuditLog.objects.all().order_by('-created_at'):
            rows.append([
                log.id, log.created_at.isoformat(), log.action,
                log.target_username, log.actor_username,
                log.source, log.summary, json.dumps(log.changes or {}),
            ])
    return rows


def export_entities_bytes(
    *,
    entity_keys: list[str],
    output: str = 'xlsx',
    user,
    lab_id: int | None = None,
    status_filter: str | None = None,
    quantity_mode: str = 'current',
    template_format: bool = False,
    request=None,
) -> tuple[bytes, str, str]:
    lab_ids = _scoped_lab_ids_for_export(user, lab_id)
    stamp = timezone.localdate().isoformat()
    suffix = '_template_data' if template_format else ''

    if len(entity_keys) == 1 and output == 'csv':
        key = entity_keys[0]
        spec = SPEC_BY_KEY[key]
        rows = _export_entity_rows(key, user=user, lab_ids=lab_ids, status_filter=status_filter, quantity_mode=quantity_mode, request=request)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(spec['headers'])
        writer.writerows(rows)
        return buf.getvalue().encode('utf-8-sig'), 'text/csv', f'dmse_{key}{suffix}_{stamp}.csv'

    wb = openpyxl.Workbook()
    first = True
    for key in entity_keys:
        spec = SPEC_BY_KEY[key]
        ws = wb.active if first else wb.create_sheet(spec['sheet'])
        if first:
            ws.title = spec['sheet']
            first = False
        ws.append(spec['headers'])
        for r in _export_entity_rows(key, user=user, lab_ids=lab_ids, status_filter=status_filter, quantity_mode=quantity_mode, request=request):
            ws.append(r)
        if template_format and spec['importable']:
            style_template_sheet(ws, spec['headers'], spec.get('required_headers', []), spec.get('auto_headers', []))
        apply_xlsx_text_formats(ws, spec['headers'])

    if len(entity_keys) > 1 and not template_format:
        ws_meta = wb.create_sheet('Backup Info')
        ws_meta.append(['Generated At', timezone.now().isoformat()])
        ws_meta.append(['Entities', ', '.join(entity_keys)])
        ws_meta.append(['Quantity Mode', quantity_mode])
        ws_meta.append(['Scope', 'All Labs' if lab_ids is None else f'Lab IDs: {lab_ids}'])

    buf = io.BytesIO()
    wb.save(buf)
    filename = f'dmse_{entity_keys[0]}{suffix}_{stamp}.xlsx' if len(entity_keys) == 1 else f'dmse_combined{suffix or "_backup"}_{stamp}.xlsx'
    return buf.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename


# ── Row Importers ────────────────────────────────────────────────────────────

def _s(row: dict, key: str) -> str:
    v = row.get(key)
    return str(v).strip() if v is not None else ''


def _norm_mode(existing_mode: str) -> str:
    if existing_mode == 'update':
        return 'merge'
    return existing_mode if existing_mode in ('merge', 'overwrite', 'skip', 'error') else 'merge'


def _replace_missing_records(model_cls, touched_ids: set[int], *, deactivate_field: str | None = 'is_active', exclude_pks: set[int] | None = None) -> int:
    qs = model_cls.objects.exclude(id__in=touched_ids)
    if exclude_pks:
        qs = qs.exclude(id__in=exclude_pks)
    removed = 0
    for obj in list(qs):
        try:
            obj.delete()
            removed += 1
        except ProtectedError:
            if deactivate_field and hasattr(obj, deactivate_field) and getattr(obj, deactivate_field):
                setattr(obj, deactivate_field, False)
                obj.save(update_fields=[deactivate_field])
                removed += 1
    return removed


def _import_labs_rows(rows, *, actor, dry_run, existing_mode, replace_missing=False):
    mode = _norm_mode(existing_mode)
    errors, preview, created, updated, skipped, touched = [], [], 0, 0, 0, set()
    seen_ids, seen_codes = {}, {}
    for r in rows:
        rn = r['_row_num']
        row_id = _parse_int_id(r.get('id'))
        code, name = _s(r, 'code'), _s(r, 'name')
        if row_id is not None:
            if row_id in seen_ids:
                errors.append({'row': rn, 'error': f'Duplicate id "{row_id}" in sheet (first seen on row {seen_ids[row_id]}).'})
                continue
            seen_ids[row_id] = rn
        if code:
            if code.lower() in seen_codes:
                errors.append({'row': rn, 'error': f'Duplicate lab code "{code}" in sheet (first seen on row {seen_codes[code.lower()]}).'})
                continue
            seen_codes[code.lower()] = rn
        existing = (Lab.objects.filter(pk=row_id).first() if row_id else None) or (Lab.objects.filter(code__iexact=code).first() if code else None)
        if not existing and (not code or not name):
            errors.append({'row': rn, 'error': 'code and name are required for new labs.'})
            continue
        if existing and mode == 'error':
            errors.append({'row': rn, 'error': f'Lab "{existing.code}" already exists.'})
            continue
        action = 'skip' if (existing and mode == 'skip') else (mode if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': code or (existing.code if existing else ''), 'name': name or (existing.name if existing else '')})
        if dry_run or action == 'skip':
            if existing:
                touched.add(existing.id)
            if action == 'skip':
                skipped += 1
            continue
        if existing:
            is_ov = mode == 'overwrite'
            for f in ('name', 'building', 'floor', 'room', 'description', 'incharge_name', 'incharge_email', 'incharge_phone'):
                val = _s(r, f)
                if is_ov or val:
                    if f == 'name' and not val:
                        continue
                    setattr(existing, f, val)
            if r.get('is_active') not in (None, ''):
                existing.is_active = _parse_bool(r.get('is_active'))
            existing.save()
            touched.add(existing.id)
            updated += 1
        else:
            obj = Lab.objects.create(
                code=code, name=name, building=_s(r, 'building'), floor=_s(r, 'floor'),
                room=_s(r, 'room'), description=_s(r, 'description'),
                incharge_name=_s(r, 'incharge_name'), incharge_email=_s(r, 'incharge_email'),
                incharge_phone=_s(r, 'incharge_phone'),
                is_active=_parse_bool(r.get('is_active')) if r.get('is_active') not in (None, '') else True,
            )
            touched.add(obj.id)
            created += 1
    removed = _replace_missing_records(Lab, touched) if (not dry_run and not errors and replace_missing and actor.effective_sys_admin) else 0
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'removed_count': removed, 'error_count': len(errors), 'preview': preview, 'errors': errors}


def _import_locations_rows(rows, *, actor, dry_run, existing_mode, replace_missing=False):
    mode = _norm_mode(existing_mode)
    errors, preview, created, updated, skipped, touched = [], [], 0, 0, 0, set()
    allowed_labs = None if (actor.effective_sys_admin or actor.is_chemist) else set(actor.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER]))
    seen_ids, seen_keys = {}, {}
    for r in rows:
        rn = r['_row_num']
        row_id = _parse_int_id(r.get('id'))
        lab_code, loc_code, loc_name = _s(r, 'lab_code'), _s(r, 'location_code'), _s(r, 'location_name')
        cab_code, cab_name = _s(r, 'cabinet_type_code'), _s(r, 'cabinet_type_name')
        if row_id is not None:
            if row_id in seen_ids:
                errors.append({'row': rn, 'error': f'Duplicate id "{row_id}" in sheet (first seen on row {seen_ids[row_id]}).'})
                continue
            seen_ids[row_id] = rn
        existing = Location.objects.select_related('lab').filter(pk=row_id).first() if row_id else None
        lab = Lab.objects.filter(code__iexact=lab_code).first() if lab_code else (existing.lab if existing else None)
        if not lab:
            errors.append({'row': rn, 'error': f'Unknown or missing lab_code "{lab_code}".'})
            continue
        if loc_code:
            nat_key = (lab.code.lower(), loc_code.lower())
            if nat_key in seen_keys:
                errors.append({'row': rn, 'error': f'Duplicate location_code "{loc_code}" in lab "{lab.code}" (first seen on row {seen_keys[nat_key]}).'})
                continue
            seen_keys[nat_key] = rn
        if allowed_labs is not None and lab.id not in allowed_labs:
            errors.append({'row': rn, 'error': f'No permission to modify locations in lab "{lab.code}".'})
            continue
        if not existing and loc_code:
            existing = Location.objects.filter(lab=lab, code__iexact=loc_code).first()
        if not existing and (not loc_code or not loc_name or not cab_code):
            errors.append({'row': rn, 'error': 'lab_code, location_code, location_name, and cabinet_type_code are required.'})
            continue
        if existing and mode == 'error':
            errors.append({'row': rn, 'error': f'Location "{existing.code}" already exists in "{lab.code}".'})
            continue
        action = 'skip' if (existing and mode == 'skip') else (mode if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': f'{lab.code}/{loc_code or (existing.code if existing else "")}', 'name': loc_name or (existing.name if existing else '')})
        if dry_run or action == 'skip':
            if existing:
                touched.add(existing.id)
            if action == 'skip':
                skipped += 1
            continue
        cab = None
        if cab_code:
            cab, _ = CabinetType.objects.get_or_create(code=cab_code.upper(), defaults={'name': cab_name or cab_code})
        if existing:
            is_ov = mode == 'overwrite'
            if cab:
                existing.cabinet_type = cab
            if loc_name:
                existing.name = loc_name
            cab_val = _s(r, 'cabinet')
            row_val = _s(r, 'row') or _s(r, 'room')
            col_val = _s(r, 'column') or _s(r, 'shelf')
            notes_val = _s(r, 'notes')
            for f, val in (('cabinet', cab_val), ('row', row_val), ('column', col_val), ('notes', notes_val)):
                if is_ov or val:
                    setattr(existing, f, val)
            if r.get('is_active') not in (None, ''):
                existing.is_active = _parse_bool(r.get('is_active'))
            existing.save()
            touched.add(existing.id)
            updated += 1
        else:
            row_val = _s(r, 'row') or _s(r, 'room')
            col_val = _s(r, 'column') or _s(r, 'shelf')
            obj = Location.objects.create(
                lab=lab, code=loc_code, cabinet_type=cab, name=loc_name,
                cabinet=_s(r, 'cabinet'), row=row_val, column=col_val, notes=_s(r, 'notes'),
                is_active=_parse_bool(r.get('is_active')) if r.get('is_active') not in (None, '') else True,
            )
            touched.add(obj.id)
            created += 1
    removed = _replace_missing_records(Location, touched) if (not dry_run and not errors and replace_missing and actor.effective_sys_admin) else 0
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'removed_count': removed, 'error_count': len(errors), 'preview': preview, 'errors': errors}


def _import_storage_rules_rows(rows, *, actor, dry_run, existing_mode, replace_missing=False):
    mode = _norm_mode(existing_mode)
    errors, preview, created, updated, skipped, touched = [], [], 0, 0, 0, set()
    valid_modes = {c[0] for c in StorageCompatibilityRule.MODE_CHOICES}
    seen_ids, seen_pairs = {}, {}
    for r in rows:
        rn = r['_row_num']
        row_id = _parse_int_id(r.get('id'))
        sg_code, cab_code = _s(r, 'storage_group_code'), _s(r, 'cabinet_type_code')
        rmode = (_s(r, 'rule_mode') or 'warn').lower()
        if rmode not in valid_modes:
            errors.append({'row': rn, 'error': f'Invalid rule_mode "{rmode}" (allowed: allowed/warn/block).'})
            continue
        if row_id is not None:
            if row_id in seen_ids:
                errors.append({'row': rn, 'error': f'Duplicate id "{row_id}" in sheet (first seen on row {seen_ids[row_id]}).'})
                continue
            seen_ids[row_id] = rn
        if sg_code and cab_code:
            pair = (sg_code.lower(), cab_code.lower())
            if pair in seen_pairs:
                errors.append({'row': rn, 'error': f'Duplicate storage rule "{sg_code}+{cab_code}" in sheet (first seen on row {seen_pairs[pair]}).'})
                continue
            seen_pairs[pair] = rn
        existing = StorageCompatibilityRule.objects.filter(pk=row_id).first() if row_id else None
        sg_obj = StorageGroup.objects.filter(code__iexact=sg_code).first() if sg_code else None
        cab_obj = CabinetType.objects.filter(code__iexact=cab_code).first() if cab_code else None
        if not existing and sg_obj and cab_obj:
            existing = StorageCompatibilityRule.objects.filter(storage_group=sg_obj, cabinet_type=cab_obj).first()
        if not existing and (not sg_code or not cab_code):
            errors.append({'row': rn, 'error': 'storage_group_code and cabinet_type_code are required.'})
            continue
        if existing and mode == 'error':
            errors.append({'row': rn, 'error': f'Rule {sg_code}+{cab_code} already exists.'})
            continue
        action = 'skip' if (existing and mode == 'skip') else (mode if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': f'{sg_code or existing.storage_group.code}+{cab_code or existing.cabinet_type.code}', 'name': rmode})
        if dry_run or action == 'skip':
            if existing:
                touched.add(existing.id)
            if action == 'skip':
                skipped += 1
            continue
        if existing:
            existing.rule_mode = rmode
            if mode == 'overwrite' or _s(r, 'note'):
                existing.note = _s(r, 'note')
            existing.save()
            touched.add(existing.id)
            updated += 1
        else:
            sg, _ = StorageGroup.objects.get_or_create(code=sg_code.upper(), defaults={'name': _s(r, 'storage_group_name') or sg_code})
            cab, _ = CabinetType.objects.get_or_create(code=cab_code.upper(), defaults={'name': _s(r, 'cabinet_type_name') or cab_code})
            obj = StorageCompatibilityRule.objects.create(storage_group=sg, cabinet_type=cab, rule_mode=rmode, note=_s(r, 'note'))
            touched.add(obj.id)
            created += 1
    removed = _replace_missing_records(StorageCompatibilityRule, touched, deactivate_field=None) if (not dry_run and not errors and replace_missing and actor.effective_sys_admin) else 0
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'removed_count': removed, 'error_count': len(errors), 'preview': preview, 'errors': errors}


def _import_catalogue_rows(rows, *, actor, dry_run, existing_mode, replace_missing=False):
    mode = _norm_mode(existing_mode)
    errors, row_warnings, preview, created, updated, skipped, touched = [], [], [], 0, 0, 0, set()
    valid_types = {c[0] for c in Item.TYPE_CHOICES}
    valid_hazards = {c[0] for c in ChemicalProfile.HAZARD_CHOICES}
    seen_ids, seen_skus = {}, {}
    for r in rows:
        rn = r['_row_num']
        row_id = _parse_int_id(r.get('id'))
        name = _s(r, 'name')
        sku = _s(r, 'sku')
        itype = (_s(r, 'item_type') or 'chemical').lower()
        if itype not in valid_types:
            errors.append({'row': rn, 'error': f'Invalid item_type "{itype}".'})
            continue
        cas_clean, cas_err = validate_cas_number(r.get('cas_number'))
        if cas_err:
            errors.append({'row': rn, 'error': cas_err})
            continue
        if row_id is not None:
            if row_id in seen_ids:
                errors.append({'row': rn, 'error': f'Duplicate id "{row_id}" in sheet (first seen on row {seen_ids[row_id]}).'})
                continue
            seen_ids[row_id] = rn
        if sku:
            if sku.lower() in seen_skus:
                errors.append({'row': rn, 'error': f'Duplicate sku "{sku}" in sheet (first seen on row {seen_skus[sku.lower()]}).'})
                continue
            seen_skus[sku.lower()] = rn
        existing = (
            (Item.objects.filter(pk=row_id).first() if row_id else None)
            or (Item.objects.filter(sku__iexact=sku).first() if sku else None)
            or (Item.objects.filter(name__iexact=name, item_type=itype).first() if name else None)
        )
        if not existing and not name:
            errors.append({'row': rn, 'error': 'name is required for new catalogue items.'})
            continue
        try:
            reorder = Decimal(_s(r, 'reorder_level')) if _s(r, 'reorder_level') else None
            mw = Decimal(_s(r, 'molecular_weight')) if _s(r, 'molecular_weight') else None
            density = Decimal(_s(r, 'density_g_per_ml')) if _s(r, 'density_g_per_ml') else None
            sds_date = _parse_date(r.get('sds_revision_date'))
        except (InvalidOperation, ValueError):
            errors.append({'row': rn, 'error': 'Invalid numeric or date value.'})
            continue
        if existing and mode == 'error':
            errors.append({'row': rn, 'error': f'Item "{existing.sku}" already exists.'})
            continue
        action = 'skip' if (existing and mode == 'skip') else (mode if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': (existing.sku if existing else (sku or '(auto)')), 'name': name or (existing.name if existing else '')})
        if not existing and name:
            from .duplicates import find_potential_chemical_duplicates
            near = find_potential_chemical_duplicates(name, cas_clean)
            if near:
                top = near[0]
                row_warnings.append({'row': rn, 'warning': f'Potential duplicate ({top["match_type"]} {int(round(top["similarity"]*100))}%): "{name}" is similar to existing "{top["name"]}" ({top["sku"]}).'})
        if dry_run or action == 'skip':
            if existing:
                touched.add(existing.id)
            if action == 'skip':
                skipped += 1
            continue
        if existing:
            is_ov = mode == 'overwrite'
            if name:
                existing.name = name
            if _s(r, 'category') or is_ov:
                existing.category = _s(r, 'category') or 'Other'
            if _s(r, 'default_unit'):
                existing.default_unit = _s(r, 'default_unit')
            if reorder is not None:
                existing.reorder_level = reorder
            elif is_ov:
                existing.reorder_level = Decimal('0')
            if _s(r, 'description') or is_ov:
                existing.description = _s(r, 'description')
            if r.get('is_active') not in (None, ''):
                existing.is_active = _parse_bool(r.get('is_active'))
            # Always preserve existing SKU on edit/merge/overwrite
            existing.save()
            item = existing
            touched.add(item.id)
            updated += 1
        else:
            item = Item.objects.create(
                sku=sku,  # blank auto-generates CHEM-XXXXX / GLAS-XXXXX
                name=name,
                item_type=itype,
                category=_s(r, 'category') or 'Other',
                default_unit=_s(r, 'default_unit') or 'mL',
                reorder_level=reorder if reorder is not None else Decimal('0'),
                description=_s(r, 'description'),
                is_active=_parse_bool(r.get('is_active')) if r.get('is_active') not in (None, '') else True,
            )
            touched.add(item.id)
            created += 1

        if item.item_type == Item.TYPE_CHEMICAL:
            is_ov = bool(existing and mode == 'overwrite')
            sg_code = _s(r, 'storage_group_code')
            sg = StorageGroup.objects.filter(code__iexact=sg_code).first() if sg_code else None
            prof, _ = ChemicalProfile.objects.get_or_create(item=item)
            for f in ('cas_number', 'formula', 'h_statements', 'p_statements', 'safety_notes', 'regulation_category', 'sds_url'):
                val = cas_clean if f == 'cas_number' else _s(r, f)
                if is_ov or val:
                    setattr(prof, f, val)
            if mw is not None or is_ov:
                prof.molecular_weight = mw
            if density is not None or is_ov:
                prof.density_g_per_ml = density
            if _s(r, 'physical_state') or is_ov:
                prof.physical_state = (_s(r, 'physical_state') or 'liquid').lower()
            haz = _s(r, 'hazard_level').lower()
            if haz in valid_hazards:
                prof.hazard_level = haz
            elif is_ov:
                prof.hazard_level = ChemicalProfile.HAZARD_LOW
            if _s(r, 'signal_word') or is_ov:
                prof.signal_word = _s(r, 'signal_word') or ChemicalProfile.SIGNAL_NONE
            if _s(r, 'ghs_pictograms') or is_ov:
                prof.ghs_pictograms = [x.strip() for x in _s(r, 'ghs_pictograms').split(',') if x.strip()]
            if sg_code or is_ov:
                prof.storage_group = sg
            if r.get('is_controlled') not in (None, ''):
                prof.is_controlled = _parse_bool(r.get('is_controlled'))
            if sds_date is not None or is_ov:
                prof.sds_revision_date = sds_date
            prof.save()
    removed = _replace_missing_records(Item, touched) if (not dry_run and not errors and replace_missing and actor.effective_sys_admin) else 0
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'removed_count': removed, 'error_count': len(errors), 'warnings': row_warnings, 'preview': preview, 'errors': errors}


def _import_equipment_rows(rows, *, actor, dry_run, existing_mode, replace_missing=False):
    mode = _norm_mode(existing_mode)
    errors, preview, created, updated, skipped, touched = [], [], 0, 0, 0, set()
    allowed_labs = None if (actor.effective_sys_admin or actor.is_chemist) else set(actor.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER]))
    valid_statuses = {c[0] for c in EquipmentAsset.STATUS_CHOICES}
    seen_ids, seen_tags = {}, {}
    for r in rows:
        rn = r['_row_num']
        row_id = _parse_int_id(r.get('id'))
        tag, item_name, lab_code = _s(r, 'asset_tag'), _s(r, 'item_name'), _s(r, 'lab_code')
        if row_id is not None:
            if row_id in seen_ids:
                errors.append({'row': rn, 'error': f'Duplicate id "{row_id}" in sheet (first seen on row {seen_ids[row_id]}).'})
                continue
            seen_ids[row_id] = rn
        if tag:
            if tag.lower() in seen_tags:
                errors.append({'row': rn, 'error': f'Duplicate asset_tag "{tag}" in sheet (first seen on row {seen_tags[tag.lower()]}).'})
                continue
            seen_tags[tag.lower()] = rn
        existing = (EquipmentAsset.objects.select_related('lab', 'item').filter(pk=row_id).first() if row_id else None) or (EquipmentAsset.objects.filter(asset_tag__iexact=tag).first() if tag else None)
        lab = Lab.objects.filter(code__iexact=lab_code).first() if lab_code else (existing.lab if existing else None)
        if not lab:
            errors.append({'row': rn, 'error': f'Unknown or missing lab_code "{lab_code}".'})
            continue
        if allowed_labs is not None and lab.id not in allowed_labs:
            errors.append({'row': rn, 'error': f'No permission to import equipment into lab "{lab.code}".'})
            continue
        if not existing and (not tag or not item_name):
            errors.append({'row': rn, 'error': 'asset_tag, item_name, and lab_code are required for new equipment.'})
            continue
        loc_code_raw = _s(r, 'location_code')
        loc = None
        if loc_code_raw:
            loc = Location.objects.filter(lab=lab, code__iexact=loc_code_raw).first()
            if not loc:
                other_loc = Location.objects.select_related('lab').filter(code__iexact=loc_code_raw).first()
                if other_loc:
                    errors.append({'row': rn, 'error': f'Cross-lab location mismatch: location_code "{loc_code_raw}" belongs to lab "{other_loc.lab.code}", not "{lab.code}".'})
                else:
                    errors.append({'row': rn, 'error': f'Unknown location_code "{loc_code_raw}" in lab "{lab.code}".'})
                continue
        try:
            last_cal = _parse_date(r.get('last_calibrated_date'))
            due_cal = _parse_date(r.get('calibration_due_date'))
        except ValueError:
            errors.append({'row': rn, 'error': 'Invalid calibration date format (YYYY-MM-DD).'})
            continue
        if existing and mode == 'error':
            errors.append({'row': rn, 'error': f'Equipment "{existing.asset_tag}" already exists.'})
            continue
        action = 'skip' if (existing and mode == 'skip') else (mode if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': tag or existing.asset_tag, 'name': item_name or existing.item.name})
        if dry_run or action == 'skip':
            if existing:
                touched.add(existing.id)
            if action == 'skip':
                skipped += 1
            continue
        item = existing.item if existing else None
        sku = _s(r, 'item_sku')
        if sku:
            item = Item.objects.filter(sku__iexact=sku).first() or item
        if not item:
            item = Item.objects.filter(name__iexact=item_name).first()
        if not item:
            itype = (_s(r, 'item_type') or 'equipment').lower()
            item = Item.objects.create(
                sku=sku,
                name=item_name,
                item_type=itype if itype in (Item.TYPE_EQUIPMENT, Item.TYPE_GLASSWARE) else Item.TYPE_EQUIPMENT,
                default_unit='pcs',
            )
        st = (_s(r, 'status') or '').lower()
        if existing:
            is_ov = mode == 'overwrite'
            existing.item = item
            existing.lab = lab
            if loc or is_ov:
                existing.location = loc
            if _s(r, 'serial_number') or is_ov:
                existing.serial_number = _s(r, 'serial_number')
            if st in valid_statuses:
                existing.status = st
            if last_cal is not None or is_ov:
                existing.last_calibrated_date = last_cal
            if due_cal is not None or is_ov:
                existing.calibration_due_date = due_cal
            if _s(r, 'maintenance_notes') or is_ov:
                existing.maintenance_notes = _s(r, 'maintenance_notes')
            existing.save()
            touched.add(existing.id)
            updated += 1
        else:
            obj = EquipmentAsset.objects.create(
                asset_tag=tag, item=item, serial_number=_s(r, 'serial_number'), lab=lab, location=loc,
                status=st if st in valid_statuses else EquipmentAsset.STATUS_AVAILABLE,
                last_calibrated_date=last_cal, calibration_due_date=due_cal,
                maintenance_notes=_s(r, 'maintenance_notes'),
            )
            touched.add(obj.id)
            created += 1
    removed = _replace_missing_records(EquipmentAsset, touched, deactivate_field=None) if (not dry_run and not errors and replace_missing and actor.effective_sys_admin) else 0
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'removed_count': removed, 'error_count': len(errors), 'preview': preview, 'errors': errors}


def _import_users_rows(rows, *, actor, dry_run, existing_mode, replace_missing=False):
    mode = _norm_mode(existing_mode)
    errors, preview, created, updated, skipped, touched = [], [], 0, 0, 0, set()
    created_credentials = []
    seen_ids, seen_usernames, seen_emails = {}, {}, {}
    for r in rows:
        rn = r['_row_num']
        row_id = _parse_int_id(r.get('id'))
        email = _s(r, 'email').lower()
        username = _s(r, 'username')
        if row_id is not None:
            if row_id in seen_ids:
                errors.append({'row': rn, 'error': f'Duplicate id "{row_id}" in sheet (first seen on row {seen_ids[row_id]}).'})
                continue
            seen_ids[row_id] = rn
        if username:
            if username.lower() in seen_usernames:
                errors.append({'row': rn, 'error': f'Duplicate username "{username}" in sheet (first seen on row {seen_usernames[username.lower()]}).'})
                continue
            seen_usernames[username.lower()] = rn
        if email:
            if email in seen_emails:
                errors.append({'row': rn, 'error': f'Duplicate email "{email}" in sheet (first seen on row {seen_emails[email]}).'})
                continue
            seen_emails[email] = rn
        existing = (
            (User.objects.filter(pk=row_id).first() if row_id else None)
            or (User.objects.filter(username__iexact=username).first() if username else None)
            or (User.objects.filter(email__iexact=email).first() if email else None)
        )
        if not existing and not email:
            errors.append({'row': rn, 'error': 'email is required for new users.'})
            continue
        is_student = _parse_bool(r.get('is_student')) if r.get('is_student') not in (None, '') else (existing.is_student if existing else True)
        is_chemist = _parse_bool(r.get('is_chemist')) if r.get('is_chemist') not in (None, '') else (existing.is_chemist if existing else False)
        is_academic = _parse_bool(r.get('is_academic_staff')) if r.get('is_academic_staff') not in (None, '') else (existing.is_academic_staff if existing else False)
        is_sys_admin = _parse_bool(r.get('is_sys_admin')) if r.get('is_sys_admin') not in (None, '') else (existing.is_sys_admin if existing else False)
        lab_roles_raw = _s(r, 'lab_roles')

        if not actor.effective_sys_admin and (is_chemist or is_academic or is_sys_admin or lab_roles_raw):
            errors.append({'row': rn, 'error': 'Technical Officers can only import pure student accounts.'})
            continue

        lab_pairs = []
        if actor.effective_sys_admin and lab_roles_raw:
            lab_pairs, lr_errors = parse_lab_roles_string(lab_roles_raw)
            if lr_errors:
                for msg in lr_errors:
                    errors.append({'row': rn, 'error': msg})
                continue

        if existing and mode == 'error':
            errors.append({'row': rn, 'error': f'User "{existing.username}" already exists.'})
            continue
        action = 'skip' if (existing and mode == 'skip') else (mode if existing else 'create')
        display_name = f"{_s(r, 'first_name')} {_s(r, 'last_name')}".strip() or username or email or (existing.username if existing else '')
        preview.append({'row': rn, 'action': action, 'key': username or email or (existing.username if existing else ''), 'name': display_name})
        if dry_run or action == 'skip':
            if existing:
                touched.add(existing.id)
            if action == 'skip':
                skipped += 1
            continue

        if existing:
            is_ov = mode == 'overwrite'
            before_state = snapshot_user_state(existing)
            for f in ('first_name', 'last_name', 'student_or_staff_id', 'phone'):
                val = _s(r, f)
                if is_ov or val:
                    setattr(existing, f, val)
            if _s(r, 'department') or is_ov:
                existing.department = _s(r, 'department') or 'DMSE'
            if actor.effective_sys_admin:
                if r.get('is_active') not in (None, ''):
                    existing.is_active = _parse_bool(r.get('is_active'))
                existing.is_student = is_student
                existing.is_chemist = is_chemist
                existing.is_academic_staff = is_academic
                existing.is_sys_admin = is_sys_admin
            existing.save()
            user_obj = existing
            if actor.effective_sys_admin and (lab_roles_raw or is_ov):
                if is_ov:
                    desired = {(lab.id, rname) for lab, rname in lab_pairs}
                    for elr in list(user_obj.lab_roles.all()):
                        if (elr.lab_id, elr.role) not in desired:
                            elr.delete()
                for lab, rname in lab_pairs:
                    LabRole.objects.get_or_create(user=user_obj, lab=lab, role=rname, defaults={'created_by': actor})
            record_user_diff_audit(
                target_user=user_obj,
                before=before_state,
                after=snapshot_user_state(user_obj),
                actor=actor,
                source=AccountAuditLog.SOURCE_DATA_EXCHANGE,
            )
            touched.add(user_obj.id)
            updated += 1
        else:
            uname = generate_unique_username(preferred=username, email=email, student_id=_s(r, 'student_or_staff_id'), full_name=display_name)
            temp_pw = generate_random_password()
            user_obj = User(
                username=uname,
                email=email,
                first_name=_s(r, 'first_name'),
                last_name=_s(r, 'last_name'),
                student_or_staff_id=_s(r, 'student_or_staff_id'),
                phone=_s(r, 'phone'),
                department=_s(r, 'department') or 'DMSE',
                is_active=_parse_bool(r.get('is_active')) if r.get('is_active') not in (None, '') else True,
                is_student=is_student,
                is_chemist=is_chemist if actor.effective_sys_admin else False,
                is_academic_staff=is_academic if actor.effective_sys_admin else False,
                is_sys_admin=is_sys_admin if actor.effective_sys_admin else False,
                must_change_password=True,
            )
            user_obj.set_password(temp_pw)
            user_obj.save()
            if actor.effective_sys_admin and lab_pairs:
                for lab, rname in lab_pairs:
                    LabRole.objects.get_or_create(user=user_obj, lab=lab, role=rname, defaults={'created_by': actor})
            state = snapshot_user_state(user_obj)
            record_account_audit(
                target_user=user_obj,
                actor=actor,
                action=AccountAuditLog.ACTION_CREATED,
                source=AccountAuditLog.SOURCE_DATA_EXCHANGE,
                summary=f'Imported account {user_obj.username} via Data Exchange.',
                changes={
                    'email': {'from': None, 'to': state['email']},
                    'lab_roles': {'from': None, 'to': state['lab_roles']},
                },
            )
            touched.add(user_obj.id)
            created += 1
            created_credentials.append({
                'user_id': user_obj.id,
                'username': user_obj.username,
                'full_name': user_obj.get_full_name() or user_obj.username,
                'student_or_staff_id': user_obj.student_or_staff_id,
                'email': user_obj.email,
                'temporary_password': temp_pw,
            })

    removed = _replace_missing_records(User, touched, exclude_pks={actor.pk}) if (not dry_run and not errors and replace_missing and actor.effective_sys_admin) else 0
    return {
        'valid_count': len(preview),
        'imported_count': created,
        'updated_count': updated,
        'skipped_count': skipped,
        'removed_count': removed,
        'error_count': len(errors),
        'preview': preview,
        'errors': errors,
        'created_credentials': created_credentials,
    }


_ROW_IMPORTERS = {
    'labs': _import_labs_rows,
    'locations': _import_locations_rows,
    'storage_rules': _import_storage_rules_rows,
    'catalogue': _import_catalogue_rows,
    'equipment': _import_equipment_rows,
    'users': _import_users_rows,
}


def import_entity_file(file_obj, *, entity_key: str, filename: str, actor, dry_run: bool = False, existing_mode: str = 'merge', replace_missing: bool = False) -> dict:
    if entity_key == 'containers':
        return import_inventory_file(file_obj, filename=filename, actor=actor, dry_run=dry_run, existing_mode=existing_mode, replace_missing=replace_missing)
    rows, headers, init_errors = read_rows_with_headers(file_obj, filename)
    if init_errors:
        return {'valid_count': 0, 'imported_count': 0, 'updated_count': 0, 'skipped_count': 0, 'removed_count': 0, 'error_count': len(init_errors), 'preview': [], 'errors': init_errors, 'warnings': []}
    warnings = _unknown_header_warnings(headers, SPEC_BY_KEY[entity_key]['headers'])
    importer = _ROW_IMPORTERS[entity_key]
    if dry_run:
        res = importer(rows, actor=actor, dry_run=True, existing_mode=existing_mode, replace_missing=replace_missing)
        res['warnings'] = warnings + res.get('warnings', [])
        return res
    with transaction.atomic():
        res = importer(rows, actor=actor, dry_run=False, existing_mode=existing_mode, replace_missing=replace_missing)
        res['warnings'] = warnings + res.get('warnings', [])
        if res['error_count']:
            transaction.set_rollback(True)
            res['imported_count'] = 0
            res['updated_count'] = 0
            res['removed_count'] = 0
            res['created_credentials'] = []
        return res


def _read_xlsx_sheet_rows(ws) -> tuple[list[dict], list[str]]:
    rows_iter = ws.iter_rows(values_only=True)
    headers = [str(h).strip().lower() if h is not None else '' for h in next(rows_iter, [])]
    clean_headers = [h for h in headers if h]
    if not clean_headers:
        return [], []
    out = []
    for idx, values in enumerate(rows_iter, start=2):
        if not any(v is not None and str(v).strip() != '' for v in values):
            continue
        row_dict = {headers[i]: (values[i] if i < len(values) else None) for i in range(len(headers)) if headers[i]}
        row_dict['_row_num'] = idx
        out.append(row_dict)
    return out, clean_headers


def import_combined_workbook(file_obj, *, actor, dry_run: bool = False, existing_mode: str = 'merge', replace_missing: bool = False) -> dict:
    raw = file_obj.read()
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
    sheet_map = {name.strip().lower(): wb[name] for name in wb.sheetnames}

    sheets_summary = []
    all_credentials = []
    total_errors = 0
    total_imported = 0
    total_updated = 0
    total_skipped = 0
    total_removed = 0

    def _run_sheets():
        nonlocal total_errors, total_imported, total_updated, total_skipped, total_removed
        for spec in ENTITY_SPECS:
            if not spec['importable']:
                continue
            ws = sheet_map.get(spec['sheet'].lower()) or sheet_map.get(spec['key'].lower())
            if ws is None:
                continue
            if not can_user_import_entity(actor, spec['key']):
                sheets_summary.append({
                    'entity': spec['key'],
                    'sheet': spec['sheet'],
                    'error_count': 1,
                    'errors': [{'row': 0, 'error': f'Permission denied for entity "{spec["key"]}".'}],
                    'valid_count': 0, 'imported_count': 0, 'updated_count': 0, 'skipped_count': 0, 'removed_count': 0,
                })
                total_errors += 1
                continue
            if spec['key'] == 'containers':
                sub_wb = openpyxl.Workbook()
                sub_ws = sub_wb.active
                for row_vals in ws.iter_rows(values_only=True):
                    sub_ws.append(list(row_vals))
                sub_buf = io.BytesIO()
                sub_wb.save(sub_buf)
                sub_buf.seek(0)
                res = import_inventory_file(
                    sub_buf, filename='containers.xlsx', actor=actor,
                    dry_run=False, existing_mode=existing_mode,
                    replace_missing=(replace_missing and not dry_run),
                )
            else:
                rows, sh_headers = _read_xlsx_sheet_rows(ws)
                sh_warnings = _unknown_header_warnings(sh_headers, spec['headers'])
                res = _ROW_IMPORTERS[spec['key']](
                    rows, actor=actor, dry_run=False, existing_mode=existing_mode,
                    replace_missing=(replace_missing and not dry_run),
                )
                res['warnings'] = sh_warnings + res.get('warnings', [])

            total_errors += res.get('error_count', 0)
            total_imported += res.get('imported_count', 0)
            total_updated += res.get('updated_count', 0)
            total_skipped += res.get('skipped_count', 0)
            total_removed += res.get('removed_count', 0)
            if not dry_run and res.get('created_credentials'):
                all_credentials.extend(res['created_credentials'])
            sheets_summary.append({
                'entity': spec['key'],
                'sheet': spec['sheet'],
                'valid_count': res.get('valid_count', 0),
                'imported_count': res.get('imported_count', 0),
                'updated_count': res.get('updated_count', 0),
                'skipped_count': res.get('skipped_count', 0),
                'removed_count': res.get('removed_count', 0),
                'error_count': res.get('error_count', 0),
                'errors': res.get('errors', []),
                'warnings': res.get('warnings', []),
            })

    with transaction.atomic():
        _run_sheets()
        if dry_run or total_errors > 0:
            transaction.set_rollback(True)
            all_credentials.clear()
            if total_errors > 0:
                total_imported = 0
                total_updated = 0
                total_removed = 0

    return {
        'dry_run': dry_run,
        'mode': 'combined',
        'imported_count': total_imported,
        'updated_count': total_updated,
        'skipped_count': total_skipped,
        'removed_count': total_removed,
        'error_count': total_errors,
        'sheets': sheets_summary,
        'created_credentials': all_credentials,
    }
