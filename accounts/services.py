import csv
import io
import re
import secrets
from dataclasses import dataclass

import openpyxl
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from labs.models import Lab
from .models import AccountAuditLog, LabRole

User = get_user_model()

# Avoid visually ambiguous characters (0/O, 1/l/I)
_UPPER = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
_LOWER = 'abcdefghijkmnopqrstuvwxyz'
_DIGITS = '23456789'
_SYMBOLS = '!@#$%&*?'
_ALL = _UPPER + _LOWER + _DIGITS + _SYMBOLS

MULTI_ROLE_IMPORT_HEADERS = [
    'full_name',
    'email',
    'username',
    'student_or_staff_id',
    'phone',
    'department',
    'is_student',
    'is_chemist',
    'is_academic_staff',
    'is_sys_admin',
    'lab_roles',
]

TRACKED_PROFILE_FIELDS = (
    'username',
    'email',
    'first_name',
    'last_name',
    'student_or_staff_id',
    'phone',
    'department',
)
TRACKED_STATUS_FIELDS = (
    'is_active',
    'is_locked_by_admin',
    'must_change_password',
)
TRACKED_ROLE_FIELDS = (
    'is_student',
    'is_chemist',
    'is_academic_staff',
    'is_sys_admin',
    'lab_roles',
)


def generate_random_password(length: int = 14) -> str:
    """Generate a cryptographically random password satisfying Django password validators."""
    if length < 12:
        length = 12
    chars = [
        secrets.choice(_UPPER),
        secrets.choice(_LOWER),
        secrets.choice(_DIGITS),
        secrets.choice(_SYMBOLS),
    ] + [secrets.choice(_ALL) for _ in range(length - 4)]
    secrets.SystemRandom().shuffle(chars)
    return ''.join(chars)


def _slugify_username(raw: str) -> str:
    cleaned = re.sub(r'[^a-zA-Z0-9._-]+', '', raw.strip().lower())
    return cleaned[:120] or 'user'


def generate_unique_username(preferred: str = '', email: str = '', student_id: str = '', full_name: str = '') -> str:
    base = preferred or student_id or (email.split('@')[0] if email else '') or full_name
    base = _slugify_username(base)
    candidate = base
    counter = 1
    while User.objects.filter(username__iexact=candidate).exists():
        candidate = f'{base[:110]}_{counter}'
        counter += 1
    return candidate


def _parse_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in ('1', 'true', 'yes', 'y', 'on')


def _read_tabular_rows(file_obj, filename: str = '') -> tuple[list[dict], list[dict]]:
    """Read CSV or XLSX rows into lowercase-keyed dicts with '_row_num'."""
    raw = file_obj.read()
    if isinstance(raw, str):
        raw = raw.encode('utf-8')
    if not raw:
        return [], [{'row': 0, 'error': 'Uploaded file is empty.'}]

    is_xlsx = raw[:4] == b'PK\x03\x04' or filename.lower().endswith(('.xlsx', '.xlsm'))
    rows_out: list[dict] = []

    try:
        if is_xlsx:
            wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
            ws = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            raw_headers = next(rows_iter, None)
            if not raw_headers:
                return [], [{'row': 0, 'error': 'Spreadsheet is missing a header row.'}]
            headers = [str(h).strip().lower() if h is not None else '' for h in raw_headers]
            for idx, vals in enumerate(rows_iter, start=2):
                if not any(v is not None and str(v).strip() != '' for v in vals):
                    continue
                d = {'_row_num': idx}
                for col_idx, key in enumerate(headers):
                    if key:
                        v = vals[col_idx] if col_idx < len(vals) else None
                        d[key] = '' if v is None else str(v).strip()
                rows_out.append(d)
        else:
            text = raw.decode('utf-8-sig')
            reader = csv.DictReader(io.StringIO(text))
            if not reader.fieldnames:
                return [], [{'row': 0, 'error': 'CSV file is empty or missing headers.'}]
            for idx, row in enumerate(reader, start=2):
                if not any(v is not None and str(v).strip() != '' for v in row.values()):
                    continue
                d = {'_row_num': idx}
                for k, v in row.items():
                    if k:
                        d[k.strip().lower()] = '' if v is None else str(v).strip()
                rows_out.append(d)
    except Exception as exc:
        return [], [{'row': 0, 'error': f'Failed to parse file: {exc}'}]

    return rows_out, []


def parse_lab_roles_string(raw: str) -> tuple[list[tuple[Lab, str]], list[str]]:
    """
    Parse semicolon-separated LAB_CODE:role pairs (e.g. 'DMSE-SYN:technical_officer;LAB-B:lab_attendant').
    Returns (resolved_pairs, error_messages).
    """
    valid_role_codes = {choice[0] for choice in LabRole.ROLE_CHOICES}
    pairs: list[tuple[Lab, str]] = []
    errors: list[str] = []
    seen: set[tuple[int, str]] = set()

    if not raw or not raw.strip():
        return pairs, errors

    for chunk in raw.split(';'):
        token = chunk.strip()
        if not token:
            continue
        if ':' not in token:
            errors.append(f'Invalid lab_roles entry "{token}" (expected LAB_CODE:role).')
            continue
        lcode, rname = [x.strip() for x in token.split(':', 1)]
        if rname not in valid_role_codes:
            errors.append(
                f'Invalid lab role "{rname}" for lab "{lcode}". Allowed: {", ".join(sorted(valid_role_codes))}.'
            )
            continue
        lab = Lab.objects.filter(code__iexact=lcode).first()
        if not lab:
            errors.append(f'Unknown lab code "{lcode}" in lab_roles.')
            continue
        key = (lab.id, rname)
        if key not in seen:
            seen.add(key)
            pairs.append((lab, rname))

    return pairs, errors


def snapshot_user_state(user: User) -> dict:
    lab_roles = sorted(
        f'{lr.lab.code}:{lr.role}'
        for lr in user.lab_roles.select_related('lab').all()
    )
    return {
        'username': user.username,
        'email': user.email,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'student_or_staff_id': user.student_or_staff_id,
        'phone': user.phone,
        'department': user.department,
        'is_active': bool(user.is_active),
        'is_locked_by_admin': bool(user.is_locked_by_admin),
        'must_change_password': bool(user.must_change_password),
        'is_student': bool(user.is_student),
        'is_chemist': bool(user.is_chemist),
        'is_academic_staff': bool(user.is_academic_staff),
        'is_sys_admin': bool(user.is_sys_admin),
        'lab_roles': lab_roles,
    }


def record_account_audit(
    *,
    target_user: User | None,
    target_username: str | None = None,
    actor: User | None,
    action: str,
    summary: str,
    changes: dict | None = None,
    source: str = AccountAuditLog.SOURCE_UI_API,
) -> AccountAuditLog:
    return AccountAuditLog.objects.create(
        target_user=target_user,
        target_username=target_username or (target_user.username if target_user else 'unknown'),
        actor=actor if (actor and getattr(actor, 'is_authenticated', False) and not getattr(actor, 'is_guest', False)) else None,
        actor_username=(actor.username if (actor and getattr(actor, 'is_authenticated', False) and not getattr(actor, 'is_guest', False)) else 'system'),
        action=action,
        source=source,
        summary=summary[:512],
        changes=changes or {},
    )


def record_user_diff_audit(
    *,
    target_user: User,
    before: dict,
    after: dict,
    actor: User | None,
    source: str = AccountAuditLog.SOURCE_UI_API,
) -> AccountAuditLog | None:
    changes = {}
    for field in (*TRACKED_PROFILE_FIELDS, *TRACKED_STATUS_FIELDS, *TRACKED_ROLE_FIELDS):
        old_val = before.get(field)
        new_val = after.get(field)
        if old_val != new_val:
            changes[field] = {'from': old_val, 'to': new_val}
    if not changes:
        return None

    changed_keys = set(changes.keys())
    if changed_keys & set(TRACKED_ROLE_FIELDS):
        action = AccountAuditLog.ACTION_ROLES_CHANGED
    elif changed_keys & {'is_active', 'is_locked_by_admin'}:
        action = AccountAuditLog.ACTION_STATUS_CHANGED
    else:
        action = AccountAuditLog.ACTION_UPDATED

    summary = f'Updated {", ".join(sorted(changes.keys()))} for {target_user.username}.'
    return record_account_audit(
        target_user=target_user,
        actor=actor,
        action=action,
        source=source,
        summary=summary,
        changes=changes,
    )


@dataclass
class ProvisionedCredential:
    user_id: int
    username: str
    full_name: str
    student_or_staff_id: str
    email: str
    temporary_password: str


@transaction.atomic
def provision_student_account(
    *,
    full_name: str,
    email: str,
    student_or_staff_id: str = '',
    username: str = '',
    department: str = 'DMSE',
    actor: User | None = None,
    source: str = AccountAuditLog.SOURCE_UI_API,
) -> ProvisionedCredential:
    parts = full_name.strip().split(None, 1)
    first_name = parts[0] if parts else ''
    last_name = parts[1] if len(parts) > 1 else ''
    resolved_username = generate_unique_username(
        preferred=username,
        email=email,
        student_id=student_or_staff_id,
        full_name=full_name,
    )
    temp_password = generate_random_password()
    user = User(
        username=resolved_username,
        email=email.strip().lower(),
        first_name=first_name,
        last_name=last_name,
        student_or_staff_id=student_or_staff_id.strip(),
        department=department.strip() or 'DMSE',
        is_student=True,
        must_change_password=True,
        is_active=True,
    )
    validate_password(temp_password, user=user)
    user.set_password(temp_password)
    user.save()

    record_account_audit(
        target_user=user,
        actor=actor,
        action=AccountAuditLog.ACTION_CREATED,
        source=source,
        summary=f'Provisioned student account {user.username}.',
        changes={'roles': {'from': None, 'to': ['student']}, 'email': {'from': None, 'to': user.email}},
    )
    return ProvisionedCredential(
        user_id=user.id,
        username=user.username,
        full_name=user.get_full_name() or user.username,
        student_or_staff_id=user.student_or_staff_id,
        email=user.email,
        temporary_password=temp_password,
    )


def reset_user_password(user: User, actor: User | None = None) -> ProvisionedCredential:
    temp_password = generate_random_password()
    validate_password(temp_password, user=user)
    user.set_password(temp_password)
    user.must_change_password = True
    user.save(update_fields=['password', 'must_change_password'])

    record_account_audit(
        target_user=user,
        actor=actor,
        action=AccountAuditLog.ACTION_PASSWORD_RESET,
        source=AccountAuditLog.SOURCE_UI_API,
        summary=f'Reset password and issued temporary credential for {user.username}.',
        changes={'must_change_password': {'from': None, 'to': True}},
    )
    return ProvisionedCredential(
        user_id=user.id,
        username=user.username,
        full_name=user.get_full_name() or user.username,
        student_or_staff_id=user.student_or_staff_id,
        email=user.email,
        temporary_password=temp_password,
    )


def bulk_provision_students_from_csv(file_obj, dry_run: bool = False, actor: User | None = None) -> dict:
    """Parse CSV (name, student_id, email[, username]) and create student accounts."""
    raw_bytes = file_obj.read()
    text = raw_bytes.decode('utf-8-sig') if isinstance(raw_bytes, bytes) else raw_bytes
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return {'created': [], 'errors': [{'row': 0, 'error': 'CSV file is empty or missing headers.'}]}

    normalized_headers = {h.strip().lower(): h for h in reader.fieldnames if h}
    name_col = normalized_headers.get('name') or normalized_headers.get('full_name')
    email_col = normalized_headers.get('email')
    id_col = normalized_headers.get('student_id') or normalized_headers.get('student_or_staff_id')
    user_col = normalized_headers.get('username')

    if not name_col or not email_col:
        return {
            'created': [],
            'errors': [{'row': 0, 'error': 'CSV must include at least "name" and "email" columns.'}],
        }

    rows = list(reader)
    errors = []
    valid_rows = []
    seen_emails = set()

    for idx, row in enumerate(rows, start=2):
        name = (row.get(name_col) or '').strip()
        email = (row.get(email_col) or '').strip().lower()
        student_id = (row.get(id_col) or '').strip() if id_col else ''
        username = (row.get(user_col) or '').strip() if user_col else ''

        if not name or not email:
            errors.append({'row': idx, 'error': 'Missing required name or email.'})
            continue
        if email in seen_emails or User.objects.filter(email__iexact=email).exists():
            errors.append({'row': idx, 'email': email, 'error': 'Duplicate or already registered email.'})
            continue
        if username and User.objects.filter(username__iexact=username).exists():
            errors.append({'row': idx, 'username': username, 'error': 'Username already exists.'})
            continue
        seen_emails.add(email)
        valid_rows.append({
            'row': idx,
            'full_name': name,
            'email': email,
            'student_or_staff_id': student_id,
            'username': username,
        })

    if dry_run:
        return {
            'dry_run': True,
            'valid_count': len(valid_rows),
            'error_count': len(errors),
            'preview': valid_rows,
            'errors': errors,
            'created': [],
        }

    created = []
    with transaction.atomic():
        for item in valid_rows:
            cred = provision_student_account(
                full_name=item['full_name'],
                email=item['email'],
                student_or_staff_id=item['student_or_staff_id'],
                username=item['username'],
                actor=actor,
                source=AccountAuditLog.SOURCE_BULK_IMPORT,
            )
            created.append({
                'user_id': cred.user_id,
                'username': cred.username,
                'full_name': cred.full_name,
                'student_or_staff_id': cred.student_or_staff_id,
                'email': cred.email,
                'temporary_password': cred.temporary_password,
            })

    return {
        'dry_run': False,
        'created_count': len(created),
        'error_count': len(errors),
        'created': created,
        'errors': errors,
    }


def build_account_import_template_bytes(output: str = 'xlsx') -> tuple[bytes, str, str]:
    sample_lab = Lab.objects.order_by('code').first()
    lab_code = sample_lab.code if sample_lab else 'DMSE-SYN'
    sample_rows = [
        ['Dr. Kamal Perera', 'kamal.p@uom.lk', '', 'STF-101', '', 'DMSE', 'false', 'true', 'false', 'false', ''],
        ['Nimal Silva', 'nimal.s@uom.lk', '', 'STF-202', '', 'DMSE', 'false', 'false', 'false', 'false', f'{lab_code}:technical_officer'],
        ['Prof. Maya Fernando', 'maya.f@uom.lk', '', 'STF-303', '', 'DMSE', 'false', 'false', 'true', 'false', ''],
    ]

    if output == 'csv':
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(MULTI_ROLE_IMPORT_HEADERS)
        writer.writerows(sample_rows)
        return buf.getvalue().encode('utf-8-sig'), 'text/csv', 'dmse_accounts_bulk_template.csv'

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Accounts'
    ws.append(MULTI_ROLE_IMPORT_HEADERS)
    for row in sample_rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return (
        buf.getvalue(),
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'dmse_accounts_bulk_template.xlsx',
    )


def bulk_provision_accounts(file_obj, *, filename: str = '', actor: User | None = None, dry_run: bool = False) -> dict:
    """
    SysAdmin multi-role bulk account creation (.csv or .xlsx).
    Creates all valid rows atomically; rolls back if any row has validation errors.
    """
    rows, init_errors = _read_tabular_rows(file_obj, filename)
    if init_errors:
        return {
            'dry_run': dry_run,
            'valid_count': 0,
            'created_count': 0,
            'error_count': len(init_errors),
            'preview': [],
            'errors': init_errors,
            'created': [],
        }

    errors: list[dict] = []
    valid_rows: list[dict] = []
    seen_emails: set[str] = set()
    seen_usernames: set[str] = set()

    for r in rows:
        rn = r['_row_num']
        full_name = r.get('full_name') or r.get('name') or ''
        first_name = r.get('first_name', '')
        last_name = r.get('last_name', '')
        if not full_name:
            full_name = f'{first_name} {last_name}'.strip()
        elif not first_name and not last_name:
            parts = full_name.split(None, 1)
            first_name = parts[0]
            last_name = parts[1] if len(parts) > 1 else ''

        email = (r.get('email') or '').strip().lower()
        username = (r.get('username') or '').strip()
        staff_id = (r.get('student_or_staff_id') or r.get('staff_id') or r.get('student_id') or '').strip()
        phone = (r.get('phone') or '').strip()
        department = (r.get('department') or 'DMSE').strip() or 'DMSE'

        if not full_name:
            errors.append({'row': rn, 'error': 'Missing full_name (or first_name / last_name).'})
            continue
        if not email or '@' not in email:
            errors.append({'row': rn, 'error': 'Valid email address is required.'})
            continue
        if email in seen_emails or User.objects.filter(email__iexact=email).exists():
            errors.append({'row': rn, 'email': email, 'error': 'Duplicate or already registered email.'})
            continue
        if username:
            uname_key = username.lower()
            if uname_key in seen_usernames or User.objects.filter(username__iexact=username).exists():
                errors.append({'row': rn, 'username': username, 'error': 'Duplicate or already taken username.'})
                continue

        is_student = _parse_bool(r.get('is_student'))
        is_chemist = _parse_bool(r.get('is_chemist'))
        is_academic = _parse_bool(r.get('is_academic_staff'))
        is_sys_admin = _parse_bool(r.get('is_sys_admin'))

        lab_pairs, lr_errors = parse_lab_roles_string(r.get('lab_roles', ''))
        if lr_errors:
            for msg in lr_errors:
                errors.append({'row': rn, 'email': email, 'error': msg})
            continue

        if not (is_student or is_chemist or is_academic or is_sys_admin or lab_pairs):
            errors.append({
                'row': rn,
                'email': email,
                'error': 'Assign at least one global role or lab_roles entry.',
            })
            continue

        seen_emails.add(email)
        if username:
            seen_usernames.add(username.lower())

        role_labels = []
        if is_sys_admin:
            role_labels.append('sys_admin')
        if is_chemist:
            role_labels.append('chemist')
        if is_academic:
            role_labels.append('academic_staff')
        if is_student:
            role_labels.append('student')
        for lab, role_code in lab_pairs:
            role_labels.append(f'{lab.code}:{role_code}')

        valid_rows.append({
            'row': rn,
            'full_name': full_name,
            'first_name': first_name,
            'last_name': last_name,
            'email': email,
            'username': username,
            'student_or_staff_id': staff_id,
            'phone': phone,
            'department': department,
            'is_student': is_student,
            'is_chemist': is_chemist,
            'is_academic_staff': is_academic,
            'is_sys_admin': is_sys_admin,
            'lab_pairs': lab_pairs,
            'roles_summary': role_labels,
        })

    preview = [
        {
            'row': item['row'],
            'full_name': item['full_name'],
            'email': item['email'],
            'username': item['username'] or '(auto)',
            'student_or_staff_id': item['student_or_staff_id'],
            'department': item['department'],
            'roles': ', '.join(item['roles_summary']),
        }
        for item in valid_rows
    ]

    if dry_run or errors:
        return {
            'dry_run': dry_run,
            'valid_count': len(valid_rows),
            'created_count': 0,
            'error_count': len(errors),
            'preview': preview,
            'errors': errors,
            'created': [],
        }

    created = []
    with transaction.atomic():
        for item in valid_rows:
            resolved_username = generate_unique_username(
                preferred=item['username'],
                email=item['email'],
                student_id=item['student_or_staff_id'],
                full_name=item['full_name'],
            )
            temp_pw = generate_random_password()
            user = User(
                username=resolved_username,
                email=item['email'],
                first_name=item['first_name'],
                last_name=item['last_name'],
                student_or_staff_id=item['student_or_staff_id'],
                phone=item['phone'],
                department=item['department'],
                is_active=True,
                is_student=item['is_student'],
                is_chemist=item['is_chemist'],
                is_academic_staff=item['is_academic_staff'],
                is_sys_admin=item['is_sys_admin'],
                must_change_password=True,
            )
            validate_password(temp_pw, user=user)
            user.set_password(temp_pw)
            user.save()

            for lab, role_code in item['lab_pairs']:
                LabRole.objects.get_or_create(
                    user=user,
                    lab=lab,
                    role=role_code,
                    defaults={'created_by': actor},
                )

            record_account_audit(
                target_user=user,
                actor=actor,
                action=AccountAuditLog.ACTION_CREATED,
                source=AccountAuditLog.SOURCE_BULK_IMPORT,
                summary=f'Bulk-provisioned account {user.username} ({", ".join(item["roles_summary"])}).',
                changes={
                    'email': {'from': None, 'to': user.email},
                    'roles': {'from': None, 'to': item['roles_summary']},
                },
            )
            created.append({
                'user_id': user.id,
                'username': user.username,
                'full_name': user.get_full_name() or user.username,
                'student_or_staff_id': user.student_or_staff_id,
                'email': user.email,
                'roles': item['roles_summary'],
                'temporary_password': temp_pw,
            })

    return {
        'dry_run': False,
        'valid_count': len(valid_rows),
        'created_count': len(created),
        'error_count': 0,
        'preview': preview,
        'errors': [],
        'created': created,
    }


def render_credential_slips_pdf(credentials: list[dict]) -> bytes:
    """Render printable A4 credential slips (2 columns x 5 rows per page) for newly provisioned users."""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    page_w, page_h = A4

    margin_x = 12 * mm
    margin_y = 14 * mm
    cols = 2
    rows = 5
    gap_x = 6 * mm
    gap_y = 5 * mm
    card_w = (page_w - 2 * margin_x - (cols - 1) * gap_x) / cols
    card_h = (page_h - 2 * margin_y - (rows - 1) * gap_y) / rows

    login_url = getattr(settings, 'PUBLIC_BASE_URL', 'http://localhost:8000')

    for i, cred in enumerate(credentials):
        slot = i % (cols * rows)
        if i > 0 and slot == 0:
            c.showPage()
        col = slot % cols
        row = slot // cols
        x = margin_x + col * (card_w + gap_x)
        y_top = page_h - margin_y - row * (card_h + gap_y)
        y = y_top - card_h

        c.setLineWidth(0.6)
        c.roundRect(x, y, card_w, card_h, 3 * mm)

        c.setFont('Helvetica-Bold', 10)
        c.drawString(x + 4 * mm, y_top - 6 * mm, 'DMSE Inventory - Login Credentials')

        c.setFont('Helvetica', 8.5)
        c.drawString(x + 4 * mm, y_top - 13 * mm, f"Name: {cred.get('full_name', '')[:38]}")
        c.drawString(x + 4 * mm, y_top - 18 * mm, f"ID: {cred.get('student_or_staff_id', '-') or '-'}")
        c.drawString(x + 4 * mm, y_top - 23 * mm, f"Username: {cred.get('username', '')}")

        c.setFont('Helvetica-Bold', 9.5)
        c.drawString(x + 4 * mm, y_top - 29 * mm, f"Temp Password: {cred.get('temporary_password', '')}")

        c.setFont('Helvetica', 7.5)
        c.drawString(x + 4 * mm, y_top - 36 * mm, f"URL: {login_url}")
        c.drawString(x + 4 * mm, y_top - 41 * mm, 'Note: You must change this password on your first login.')

    c.save()
    return buffer.getvalue()
