import csv
import io
import re
import secrets
import string
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

User = get_user_model()

# Avoid visually ambiguous characters (0/O, 1/l/I)
_UPPER = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
_LOWER = 'abcdefghijkmnopqrstuvwxyz'
_DIGITS = '23456789'
_SYMBOLS = '!@#$%&*?'
_ALL = _UPPER + _LOWER + _DIGITS + _SYMBOLS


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
    return cleaned[:120] or 'student'


def generate_unique_username(preferred: str = '', email: str = '', student_id: str = '', full_name: str = '') -> str:
    base = preferred or student_id or (email.split('@')[0] if email else '') or full_name
    base = _slugify_username(base)
    candidate = base
    counter = 1
    while User.objects.filter(username=candidate).exists():
        candidate = f'{base[:110]}_{counter}'
        counter += 1
    return candidate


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
    return ProvisionedCredential(
        user_id=user.id,
        username=user.username,
        full_name=user.get_full_name() or user.username,
        student_or_staff_id=user.student_or_staff_id,
        email=user.email,
        temporary_password=temp_password,
    )


def reset_user_password(user: User) -> ProvisionedCredential:
    temp_password = generate_random_password()
    validate_password(temp_password, user=user)
    user.set_password(temp_password)
    user.must_change_password = True
    user.save(update_fields=['password', 'must_change_password'])
    return ProvisionedCredential(
        user_id=user.id,
        username=user.username,
        full_name=user.get_full_name() or user.username,
        student_or_staff_id=user.student_or_staff_id,
        email=user.email,
        temporary_password=temp_password,
    )


def bulk_provision_students_from_csv(file_obj, dry_run: bool = False) -> dict:
    """Parse CSV (name, student_id, email[, username]) and create student accounts."""
    raw_bytes = file_obj.read()
    if isinstance(raw_bytes, bytes):
        text = raw_bytes.decode('utf-8-sig')
    else:
        text = raw_bytes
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
        if username and User.objects.filter(username=username).exists():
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
