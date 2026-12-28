import csv
import datetime
import io
from decimal import Decimal, InvalidOperation

import openpyxl
from django.contrib.auth import get_user_model
from django.db import transaction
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
from .importer import TEMPLATE_HEADERS as CONTAINER_HEADERS
from .importer import _parse_bool, _parse_date, _read_rows, import_inventory_file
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
            'code', 'name', 'building', 'floor', 'room', 'description',
            'incharge_name', 'incharge_email', 'incharge_phone', 'is_active',
        ],
        'sample': [
            'DMSE-SYN', 'Materials Synthesis Lab', 'Block B', '2', 'B201',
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
            'lab_code', 'location_code', 'location_name', 'cabinet_type_code',
            'cabinet_type_name', 'room', 'cabinet', 'shelf', 'notes', 'is_active',
        ],
        'sample': [
            'DMSE-SYN', 'SYN-F1', 'Flammables Cabinet 1', 'FLAM',
            'Flammables Cabinet', 'B201', 'Cabinet F1', 'Shelf 1', '', 'true',
        ],
    },
    {
        'key': 'storage_rules',
        'label': 'Storage Groups & Rules',
        'sheet': 'Storage Rules',
        'importable': True,
        'exportable': True,
        'headers': [
            'storage_group_code', 'storage_group_name', 'cabinet_type_code',
            'cabinet_type_name', 'rule_mode', 'note',
        ],
        'sample': [
            'FLAM', 'Flammables', 'ACID', 'Corrosives / Acid Cabinet',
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
            'sku', 'name', 'item_type', 'category', 'default_unit', 'reorder_level',
            'description', 'cas_number', 'formula', 'molecular_weight', 'physical_state',
            'density_g_per_ml', 'hazard_level', 'signal_word', 'ghs_pictograms',
            'h_statements', 'p_statements', 'safety_notes', 'storage_group_code',
            'is_controlled', 'regulation_category', 'sds_url', 'sds_revision_date', 'is_active',
        ],
        'sample': [
            'CHEM-00001', 'Acetone (AR)', 'chemical', 'Solvent', 'mL', '500',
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
        'sample': [
            'DMSE-SYN', 'SYN-F1', 'Acetone (AR)', 'CHEM-00001', '67-64-1', 'C3H6O',
            'Solvent', 'medium', 'flammable,irritant', 'false', 'FLAM', '0.7845',
            '500', '', 'LOT-2026-01', 'Sigma-Aldrich', '2500', 'mL',
            '2026-01-15', '2028-01-15', 'Analytical grade',
        ],
    },
    {
        'key': 'equipment',
        'label': 'Equipment Assets',
        'sheet': 'Equipment',
        'importable': True,
        'exportable': True,
        'headers': [
            'asset_tag', 'item_sku', 'item_name', 'item_type', 'serial_number',
            'lab_code', 'location_code', 'status', 'last_calibrated_date',
            'calibration_due_date', 'maintenance_notes',
        ],
        'sample': [
            'DMSE-EQ-001', '', 'Analytical Balance 0.1mg', 'equipment', 'SN-90210',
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
            'username', 'email', 'first_name', 'last_name', 'student_or_staff_id',
            'phone', 'department', 'is_active', 'is_student', 'is_chemist',
            'is_academic_staff', 'is_sys_admin', 'lab_roles',
        ],
        'sample': [
            's2026001', 's2026001@uom.lk', 'Amaya', 'Perera', '260001A',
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
            out.append({
                'key': s['key'],
                'label': s['label'],
                'sheet': s['sheet'],
                'can_import': can_imp,
                'can_export': can_exp,
                'audit_only': not s['importable'],
                'headers': s['headers'],
            })
    return out


# ── Templates ────────────────────────────────────────────────────────────────

def build_template_bytes(entity_key: str, *, output: str = 'xlsx', user=None) -> tuple[bytes, str, str]:
    if entity_key == 'all':
        wb = openpyxl.Workbook()
        first = True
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
        if first:
            wb.active.title = 'Empty'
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


def _export_entity_rows(entity_key: str, *, user, lab_ids: list[int] | None, status_filter: str | None, quantity_mode: str) -> list[list]:
    rows: list[list] = []
    if entity_key == 'labs':
        qs = Lab.objects.all().order_by('code')
        if lab_ids is not None:
            qs = qs.filter(id__in=lab_ids)
        for obj in qs:
            rows.append([
                obj.code, obj.name, obj.building, obj.floor, obj.room, obj.description,
                obj.incharge_name, obj.incharge_email, obj.incharge_phone,
                'true' if obj.is_active else 'false',
            ])
    elif entity_key == 'locations':
        qs = Location.objects.select_related('lab', 'cabinet_type').order_by('lab__code', 'code')
        if lab_ids is not None:
            qs = qs.filter(lab_id__in=lab_ids)
        for obj in qs:
            rows.append([
                obj.lab.code, obj.code, obj.name, obj.cabinet_type.code, obj.cabinet_type.name,
                obj.room, obj.cabinet, obj.shelf, obj.notes,
                'true' if obj.is_active else 'false',
            ])
    elif entity_key == 'storage_rules':
        qs = StorageCompatibilityRule.objects.select_related('storage_group', 'cabinet_type').order_by('storage_group__code', 'cabinet_type__code')
        for obj in qs:
            rows.append([
                obj.storage_group.code, obj.storage_group.name,
                obj.cabinet_type.code, obj.cabinet_type.name, obj.rule_mode, obj.note,
            ])
    elif entity_key == 'catalogue':
        qs = Item.objects.select_related('chemical_profile', 'chemical_profile__storage_group').order_by('sku')
        for item in qs:
            p = getattr(item, 'chemical_profile', None)
            rows.append([
                item.sku, item.name, item.item_type, item.category, item.default_unit,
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
        for r in build_roundtrip_rows(qs, quantity_mode=quantity_mode):
            rows.append([r[h] for h in CONTAINER_HEADERS])
    elif entity_key == 'equipment':
        qs = EquipmentAsset.objects.select_related('item', 'lab', 'location').order_by('asset_tag')
        if lab_ids is not None:
            qs = qs.filter(lab_id__in=lab_ids)
        if status_filter:
            qs = qs.filter(status=status_filter)
        for a in qs:
            rows.append([
                a.asset_tag, a.item.sku, a.item.name, a.item.item_type, a.serial_number,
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
                u.username, u.email, u.first_name, u.last_name, u.student_or_staff_id,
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
                e.id, e.created_at.isoformat(), e.container.lab.code,
                e.container.container_code, e.container.item.name,
                e.entry_type, _fmt_decimal(e.delta_quantity),
                _fmt_decimal(e.before_quantity), _fmt_decimal(e.after_quantity),
                e.unit, e.actor.username, e.source_reference, e.note,
            ])
    elif entity_key == 'account_audits':
        import json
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
) -> tuple[bytes, str, str]:
    lab_ids = _scoped_lab_ids_for_export(user, lab_id)
    stamp = timezone.localdate().isoformat()

    if len(entity_keys) == 1 and output == 'csv':
        key = entity_keys[0]
        spec = SPEC_BY_KEY[key]
        rows = _export_entity_rows(key, user=user, lab_ids=lab_ids, status_filter=status_filter, quantity_mode=quantity_mode)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(spec['headers'])
        writer.writerows(rows)
        return buf.getvalue().encode('utf-8-sig'), 'text/csv', f'dmse_{key}_{stamp}.csv'

    wb = openpyxl.Workbook()
    first = True
    for key in entity_keys:
        spec = SPEC_BY_KEY[key]
        ws = wb.active if first else wb.create_sheet(spec['sheet'])
        if first:
            ws.title = spec['sheet']
            first = False
        ws.append(spec['headers'])
        for r in _export_entity_rows(key, user=user, lab_ids=lab_ids, status_filter=status_filter, quantity_mode=quantity_mode):
            ws.append(r)

    if len(entity_keys) > 1:
        ws_meta = wb.create_sheet('Backup Info')
        ws_meta.append(['Generated At', timezone.now().isoformat()])
        ws_meta.append(['Entities', ', '.join(entity_keys)])
        ws_meta.append(['Quantity Mode', quantity_mode])
        ws_meta.append(['Scope', 'All Labs' if lab_ids is None else f'Lab IDs: {lab_ids}'])

    buf = io.BytesIO()
    wb.save(buf)
    filename = f'dmse_{entity_keys[0]}_{stamp}.xlsx' if len(entity_keys) == 1 else f'dmse_combined_backup_{stamp}.xlsx'
    return buf.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename


# ── Row Importers ────────────────────────────────────────────────────────────

def _s(row: dict, key: str) -> str:
    v = row.get(key)
    return str(v).strip() if v is not None else ''


def _import_labs_rows(rows, *, actor, dry_run, existing_mode):
    errors, preview, created, updated, skipped = [], [], 0, 0, 0
    for r in rows:
        rn = r['_row_num']
        code, name = _s(r, 'code'), _s(r, 'name')
        if not code or not name:
            errors.append({'row': rn, 'error': 'code and name are required.'})
            continue
        existing = Lab.objects.filter(code__iexact=code).first()
        if existing and existing_mode == 'error':
            errors.append({'row': rn, 'error': f'Lab "{code}" already exists.'})
            continue
        action = 'skip' if (existing and existing_mode == 'skip') else ('update' if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': code, 'name': name})
        if dry_run or action == 'skip':
            if action == 'skip':
                skipped += 1
            continue
        defaults = {
            'name': name,
            'building': _s(r, 'building'),
            'floor': _s(r, 'floor'),
            'room': _s(r, 'room'),
            'description': _s(r, 'description'),
            'incharge_name': _s(r, 'incharge_name'),
            'incharge_email': _s(r, 'incharge_email'),
            'incharge_phone': _s(r, 'incharge_phone'),
            'is_active': _parse_bool(r.get('is_active')) if r.get('is_active') not in (None, '') else True,
        }
        if existing:
            for k, v in defaults.items():
                setattr(existing, k, v)
            existing.save()
            updated += 1
        else:
            Lab.objects.create(code=code, **defaults)
            created += 1
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'error_count': len(errors), 'preview': preview, 'errors': errors}


def _import_locations_rows(rows, *, actor, dry_run, existing_mode):
    errors, preview, created, updated, skipped = [], [], 0, 0, 0
    allowed_labs = None if (actor.effective_sys_admin or actor.is_chemist) else set(actor.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER]))
    for r in rows:
        rn = r['_row_num']
        lab_code, loc_code, loc_name = _s(r, 'lab_code'), _s(r, 'location_code'), _s(r, 'location_name')
        cab_code, cab_name = _s(r, 'cabinet_type_code'), _s(r, 'cabinet_type_name')
        if not lab_code or not loc_code or not loc_name or not cab_code:
            errors.append({'row': rn, 'error': 'lab_code, location_code, location_name, and cabinet_type_code are required.'})
            continue
        lab = Lab.objects.filter(code__iexact=lab_code).first()
        if not lab:
            errors.append({'row': rn, 'error': f'Unknown lab_code "{lab_code}".'})
            continue
        if allowed_labs is not None and lab.id not in allowed_labs:
            errors.append({'row': rn, 'error': f'No permission to modify locations in lab "{lab.code}".'})
            continue
        existing = Location.objects.filter(lab=lab, code__iexact=loc_code).first()
        if existing and existing_mode == 'error':
            errors.append({'row': rn, 'error': f'Location "{loc_code}" already exists in "{lab.code}".'})
            continue
        action = 'skip' if (existing and existing_mode == 'skip') else ('update' if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': f'{lab.code}/{loc_code}', 'name': loc_name})
        if dry_run or action == 'skip':
            if action == 'skip':
                skipped += 1
            continue
        cab, _ = CabinetType.objects.get_or_create(
            code=cab_code.upper(),
            defaults={'name': cab_name or cab_code},
        )
        defaults = {
            'cabinet_type': cab,
            'name': loc_name,
            'room': _s(r, 'room'),
            'cabinet': _s(r, 'cabinet'),
            'shelf': _s(r, 'shelf'),
            'notes': _s(r, 'notes'),
            'is_active': _parse_bool(r.get('is_active')) if r.get('is_active') not in (None, '') else True,
        }
        if existing:
            for k, v in defaults.items():
                setattr(existing, k, v)
            existing.save()
            updated += 1
        else:
            Location.objects.create(lab=lab, code=loc_code, **defaults)
            created += 1
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'error_count': len(errors), 'preview': preview, 'errors': errors}


def _import_storage_rules_rows(rows, *, actor, dry_run, existing_mode):
    errors, preview, created, updated, skipped = [], [], 0, 0, 0
    valid_modes = {c[0] for c in StorageCompatibilityRule.MODE_CHOICES}
    for r in rows:
        rn = r['_row_num']
        sg_code, cab_code = _s(r, 'storage_group_code'), _s(r, 'cabinet_type_code')
        mode = (_s(r, 'rule_mode') or 'warn').lower()
        if not sg_code or not cab_code or mode not in valid_modes:
            errors.append({'row': rn, 'error': 'storage_group_code, cabinet_type_code, and valid rule_mode (allowed/warn/block) are required.'})
            continue
        sg_obj = StorageGroup.objects.filter(code__iexact=sg_code).first()
        cab_obj = CabinetType.objects.filter(code__iexact=cab_code).first()
        existing = StorageCompatibilityRule.objects.filter(storage_group=sg_obj, cabinet_type=cab_obj).first() if (sg_obj and cab_obj) else None
        if existing and existing_mode == 'error':
            errors.append({'row': rn, 'error': f'Rule {sg_code}+{cab_code} already exists.'})
            continue
        action = 'skip' if (existing and existing_mode == 'skip') else ('update' if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': f'{sg_code}+{cab_code}', 'name': mode})
        if dry_run or action == 'skip':
            if action == 'skip':
                skipped += 1
            continue
        sg, _ = StorageGroup.objects.get_or_create(code=sg_code.upper(), defaults={'name': _s(r, 'storage_group_name') or sg_code})
        cab, _ = CabinetType.objects.get_or_create(code=cab_code.upper(), defaults={'name': _s(r, 'cabinet_type_name') or cab_code})
        if existing:
            existing.rule_mode = mode
            existing.note = _s(r, 'note')
            existing.save()
            updated += 1
        else:
            StorageCompatibilityRule.objects.create(storage_group=sg, cabinet_type=cab, rule_mode=mode, note=_s(r, 'note'))
            created += 1
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'error_count': len(errors), 'preview': preview, 'errors': errors}


def _import_catalogue_rows(rows, *, actor, dry_run, existing_mode):
    errors, preview, created, updated, skipped = [], [], 0, 0, 0
    valid_types = {c[0] for c in Item.TYPE_CHOICES}
    valid_hazards = {c[0] for c in ChemicalProfile.HAZARD_CHOICES}
    for r in rows:
        rn = r['_row_num']
        name = _s(r, 'name')
        sku = _s(r, 'sku')
        itype = (_s(r, 'item_type') or 'chemical').lower()
        if not name or itype not in valid_types:
            errors.append({'row': rn, 'error': 'name and valid item_type (chemical/glassware/equipment/consumable) are required.'})
            continue
        try:
            reorder = Decimal(_s(r, 'reorder_level') or '0')
            mw = Decimal(_s(r, 'molecular_weight')) if _s(r, 'molecular_weight') else None
            density = Decimal(_s(r, 'density_g_per_ml')) if _s(r, 'density_g_per_ml') else None
            sds_date = _parse_date(r.get('sds_revision_date'))
        except (InvalidOperation, ValueError):
            errors.append({'row': rn, 'error': 'Invalid numeric or date value.'})
            continue
        existing = Item.objects.filter(sku=sku).first() if sku else Item.objects.filter(name__iexact=name, item_type=itype).first()
        if existing and existing_mode == 'error':
            errors.append({'row': rn, 'error': f'Item "{sku or name}" already exists.'})
            continue
        action = 'skip' if (existing and existing_mode == 'skip') else ('update' if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': sku or '(auto)', 'name': name})
        if dry_run or action == 'skip':
            if action == 'skip':
                skipped += 1
            continue
        defaults = {
            'name': name,
            'item_type': itype,
            'category': _s(r, 'category') or 'Other',
            'default_unit': _s(r, 'default_unit') or 'mL',
            'reorder_level': reorder,
            'description': _s(r, 'description'),
            'is_active': _parse_bool(r.get('is_active')) if r.get('is_active') not in (None, '') else True,
        }
        if existing:
            for k, v in defaults.items():
                setattr(existing, k, v)
            existing.save()
            item = existing
            updated += 1
        else:
            item = Item.objects.create(sku=sku, **defaults)
            created += 1
        if itype == Item.TYPE_CHEMICAL:
            sg_code = _s(r, 'storage_group_code')
            sg = StorageGroup.objects.filter(code__iexact=sg_code).first() if sg_code else None
            haz = (_s(r, 'hazard_level') or 'low').lower()
            prof, _ = ChemicalProfile.objects.get_or_create(item=item)
            prof.cas_number = _s(r, 'cas_number')
            prof.formula = _s(r, 'formula')
            prof.molecular_weight = mw
            prof.physical_state = (_s(r, 'physical_state') or 'liquid').lower()
            prof.density_g_per_ml = density
            prof.hazard_level = haz if haz in valid_hazards else ChemicalProfile.HAZARD_LOW
            prof.signal_word = _s(r, 'signal_word') or ChemicalProfile.SIGNAL_NONE
            prof.ghs_pictograms = [x.strip() for x in _s(r, 'ghs_pictograms').split(',') if x.strip()]
            prof.h_statements = _s(r, 'h_statements')
            prof.p_statements = _s(r, 'p_statements')
            prof.safety_notes = _s(r, 'safety_notes')
            prof.storage_group = sg
            prof.is_controlled = _parse_bool(r.get('is_controlled'))
            prof.regulation_category = _s(r, 'regulation_category')
            prof.sds_url = _s(r, 'sds_url')
            prof.sds_revision_date = sds_date
            prof.save()
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'error_count': len(errors), 'preview': preview, 'errors': errors}


def _import_equipment_rows(rows, *, actor, dry_run, existing_mode):
    errors, preview, created, updated, skipped = [], [], 0, 0, 0
    allowed_labs = None if (actor.effective_sys_admin or actor.is_chemist) else set(actor.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER]))
    valid_statuses = {c[0] for c in EquipmentAsset.STATUS_CHOICES}
    for r in rows:
        rn = r['_row_num']
        tag, item_name, lab_code = _s(r, 'asset_tag'), _s(r, 'item_name'), _s(r, 'lab_code')
        if not tag or not item_name or not lab_code:
            errors.append({'row': rn, 'error': 'asset_tag, item_name, and lab_code are required.'})
            continue
        lab = Lab.objects.filter(code__iexact=lab_code).first()
        if not lab:
            errors.append({'row': rn, 'error': f'Unknown lab_code "{lab_code}".'})
            continue
        if allowed_labs is not None and lab.id not in allowed_labs:
            errors.append({'row': rn, 'error': f'No permission to import equipment into lab "{lab.code}".'})
            continue
        loc = Location.objects.filter(lab=lab, code__iexact=_s(r, 'location_code')).first() if _s(r, 'location_code') else None
        try:
            last_cal = _parse_date(r.get('last_calibrated_date'))
            due_cal = _parse_date(r.get('calibration_due_date'))
        except ValueError:
            errors.append({'row': rn, 'error': 'Invalid calibration date format (YYYY-MM-DD).'})
            continue
        existing = EquipmentAsset.objects.filter(asset_tag__iexact=tag).first()
        if existing and existing_mode == 'error':
            errors.append({'row': rn, 'error': f'Equipment "{tag}" already exists.'})
            continue
        action = 'skip' if (existing and existing_mode == 'skip') else ('update' if existing else 'create')
        preview.append({'row': rn, 'action': action, 'key': tag, 'name': item_name})
        if dry_run or action == 'skip':
            if action == 'skip':
                skipped += 1
            continue
        sku = _s(r, 'item_sku')
        itype = (_s(r, 'item_type') or 'equipment').lower()
        item = (Item.objects.filter(sku=sku).first() if sku else None) or Item.objects.filter(name__iexact=item_name).first()
        if not item:
            item = Item.objects.create(sku=sku, name=item_name, item_type=itype if itype in ('equipment', 'glassware') else 'equipment', default_unit='units')
        st = (_s(r, 'status') or 'available').lower()
        defaults = {
            'item': item,
            'serial_number': _s(r, 'serial_number'),
            'lab': lab,
            'location': loc,
            'status': st if st in valid_statuses else EquipmentAsset.STATUS_AVAILABLE,
            'last_calibrated_date': last_cal,
            'calibration_due_date': due_cal,
            'maintenance_notes': _s(r, 'maintenance_notes'),
        }
        if existing:
            for k, v in defaults.items():
                setattr(existing, k, v)
            existing.save()
            updated += 1
        else:
            EquipmentAsset.objects.create(asset_tag=tag, **defaults)
            created += 1
    return {'valid_count': len(preview), 'imported_count': created, 'updated_count': updated, 'skipped_count': skipped, 'error_count': len(errors), 'preview': preview, 'errors': errors}


def _import_users_rows(rows, *, actor, dry_run, existing_mode):
    errors, preview, created, updated, skipped = [], [], 0, 0, 0
    created_credentials = []
    for r in rows:
        rn = r['_row_num']
        email = _s(r, 'email').lower()
        username = _s(r, 'username')
        if not email:
            errors.append({'row': rn, 'error': 'email is required.'})
            continue
        is_student = _parse_bool(r.get('is_student')) if r.get('is_student') not in (None, '') else True
        is_chemist = _parse_bool(r.get('is_chemist'))
        is_academic = _parse_bool(r.get('is_academic_staff'))
        is_sys_admin = _parse_bool(r.get('is_sys_admin'))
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

        existing = (User.objects.filter(username__iexact=username).first() if username else None) or User.objects.filter(email__iexact=email).first()
        if existing and existing_mode == 'error':
            errors.append({'row': rn, 'error': f'User "{username or email}" already exists.'})
            continue
        action = 'skip' if (existing and existing_mode == 'skip') else ('update' if existing else 'create')
        display_name = f"{_s(r, 'first_name')} {_s(r, 'last_name')}".strip() or username or email
        preview.append({'row': rn, 'action': action, 'key': username or email, 'name': display_name})
        if dry_run or action == 'skip':
            if action == 'skip':
                skipped += 1
            continue

        if existing:
            before_state = snapshot_user_state(existing)
            existing.first_name = _s(r, 'first_name')
            existing.last_name = _s(r, 'last_name')
            existing.student_or_staff_id = _s(r, 'student_or_staff_id')
            existing.phone = _s(r, 'phone')
            existing.department = _s(r, 'department') or 'DMSE'
            if actor.effective_sys_admin:
                existing.is_active = _parse_bool(r.get('is_active')) if r.get('is_active') not in (None, '') else True
                existing.is_student = is_student
                existing.is_chemist = is_chemist
                existing.is_academic_staff = is_academic
                existing.is_sys_admin = is_sys_admin
            existing.save()
            user_obj = existing
            if actor.effective_sys_admin and lab_pairs:
                for lab, rname in lab_pairs:
                    LabRole.objects.get_or_create(user=user_obj, lab=lab, role=rname, defaults={'created_by': actor})
            record_user_diff_audit(
                target_user=user_obj,
                before=before_state,
                after=snapshot_user_state(user_obj),
                actor=actor,
                source=AccountAuditLog.SOURCE_DATA_EXCHANGE,
            )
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
            created += 1
            created_credentials.append({
                'user_id': user_obj.id,
                'username': user_obj.username,
                'full_name': user_obj.get_full_name() or user_obj.username,
                'student_or_staff_id': user_obj.student_or_staff_id,
                'email': user_obj.email,
                'temporary_password': temp_pw,
            })

    return {
        'valid_count': len(preview),
        'imported_count': created,
        'updated_count': updated,
        'skipped_count': skipped,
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


def import_entity_file(file_obj, *, entity_key: str, filename: str, actor, dry_run: bool = False, existing_mode: str = 'skip') -> dict:
    if entity_key == 'containers':
        return import_inventory_file(file_obj, filename=filename, actor=actor, dry_run=dry_run, existing_mode=existing_mode)
    rows, init_errors = _read_rows(file_obj, filename)
    if init_errors:
        return {'valid_count': 0, 'imported_count': 0, 'updated_count': 0, 'skipped_count': 0, 'error_count': len(init_errors), 'preview': [], 'errors': init_errors}
    importer = _ROW_IMPORTERS[entity_key]
    if dry_run:
        return importer(rows, actor=actor, dry_run=True, existing_mode=existing_mode)
    with transaction.atomic():
        res = importer(rows, actor=actor, dry_run=False, existing_mode=existing_mode)
        if res['error_count']:
            transaction.set_rollback(True)
            res['imported_count'] = 0
            res['updated_count'] = 0
            res['created_credentials'] = []
        return res


def _read_xlsx_sheet_rows(ws) -> list[dict]:
    rows_iter = ws.iter_rows(values_only=True)
    headers = [str(h).strip().lower() if h is not None else '' for h in next(rows_iter, [])]
    if not headers:
        return []
    out = []
    for idx, values in enumerate(rows_iter, start=2):
        if not any(v is not None and str(v).strip() != '' for v in values):
            continue
        row_dict = {headers[i]: (values[i] if i < len(values) else None) for i in range(len(headers)) if headers[i]}
        row_dict['_row_num'] = idx
        out.append(row_dict)
    return out


def import_combined_workbook(file_obj, *, actor, dry_run: bool = False, existing_mode: str = 'skip') -> dict:
    raw = file_obj.read()
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
    sheet_map = {name.strip().lower(): wb[name] for name in wb.sheetnames}

    sheets_summary = []
    all_credentials = []
    total_errors = 0
    total_imported = 0
    total_updated = 0
    total_skipped = 0

    def _run_sheets(effective_dry_run: bool = False):
        nonlocal total_errors, total_imported, total_updated, total_skipped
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
                    'valid_count': 0, 'imported_count': 0, 'updated_count': 0, 'skipped_count': 0,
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
                res = import_inventory_file(sub_buf, filename='containers.xlsx', actor=actor, dry_run=effective_dry_run, existing_mode=existing_mode)
            else:
                rows = _read_xlsx_sheet_rows(ws)
                res = _ROW_IMPORTERS[spec['key']](rows, actor=actor, dry_run=effective_dry_run, existing_mode=existing_mode)

            total_errors += res.get('error_count', 0)
            total_imported += res.get('imported_count', 0)
            total_updated += res.get('updated_count', 0)
            total_skipped += res.get('skipped_count', 0)
            if not dry_run and res.get('created_credentials'):
                all_credentials.extend(res['created_credentials'])
            sheets_summary.append({
                'entity': spec['key'],
                'sheet': spec['sheet'],
                'valid_count': res.get('valid_count', 0),
                'imported_count': res.get('imported_count', 0),
                'updated_count': res.get('updated_count', 0),
                'skipped_count': res.get('skipped_count', 0),
                'error_count': res.get('error_count', 0),
                'errors': res.get('errors', []),
            })

    with transaction.atomic():
        # Execute sheets in dependency order inside an atomic block so combined dry-runs
        # validate cross-sheet foreign keys (e.g. Locations -> Labs) accurately, then roll back.
        _run_sheets(effective_dry_run=False)
        if dry_run or total_errors > 0:
            transaction.set_rollback(True)
            all_credentials.clear()
            if total_errors > 0:
                total_imported = 0
                total_updated = 0

    return {
        'dry_run': dry_run,
        'mode': 'combined',
        'imported_count': total_imported,
        'updated_count': total_updated,
        'skipped_count': total_skipped,
        'error_count': total_errors,
        'sheets': sheets_summary,
        'created_credentials': all_credentials,
    }
