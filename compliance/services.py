import csv
import datetime
import io
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from accounts.models import LabRole
from inventory.models import ChemicalProfile, Container, Item, LedgerEntry
from inventory.services import adjust_container_stock, convert_quantity
from .models import Notification, StockTake, StockTakeLine

User = get_user_model()


def _create_deduped_notification(*, recipient, category, severity, title, message, link_path='', dedupe_key='', send_email=False):
    if dedupe_key and Notification.objects.filter(recipient=recipient, dedupe_key=dedupe_key).exists():
        return None
    notif = Notification.objects.create(
        recipient=recipient,
        category=category,
        severity=severity,
        title=title,
        message=message,
        link_path=link_path,
        dedupe_key=dedupe_key,
    )
    if send_email and recipient.email:
        send_mail(
            subject=f'[DMSE Inventory] {title}',
            message=message,
            from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'dmse-inventory@university.local'),
            recipient_list=[recipient.email],
            fail_silently=True,
        )
    return notif


def compute_alerts_summary(days_window: int = 90, sds_max_age_years: int = 5, lab_ids: list[int] | None = None) -> dict:
    today = timezone.localdate()
    cutoff_expiry = today + datetime.timedelta(days=days_window)
    sds_cutoff = today.replace(year=today.year - sds_max_age_years)

    containers_qs = Container.objects.select_related('item', 'lab').filter(
        status=Container.STATUS_ACTIVE,
        current_quantity__gt=0,
    )
    if lab_ids is not None:
        containers_qs = containers_qs.filter(lab_id__in=lab_ids)

    expiring_containers = []
    for c in containers_qs.filter(expiry_date__isnull=False, expiry_date__lte=cutoff_expiry).order_by('expiry_date'):
        days_left = (c.expiry_date - today).days
        expiring_containers.append({
            'id': c.id,
            'container_code': c.container_code,
            'item_id': c.item_id,
            'item_name': c.item.name,
            'lab_id': c.lab_id,
            'lab_code': c.lab.code,
            'expiry_date': c.expiry_date.isoformat(),
            'days_remaining': days_left,
            'is_expired': days_left < 0,
            'current_quantity': str(c.current_quantity),
            'unit': c.unit,
        })

    # Low stock per item (optionally scoped to labs)
    low_stock_items = []
    for item in Item.objects.filter(is_active=True, reorder_level__gt=0).select_related('chemical_profile'):
        item_containers = containers_qs.filter(item=item)
        density = getattr(getattr(item, 'chemical_profile', None), 'density_g_per_ml', None)
        total = Decimal('0')
        for c in item_containers:
            try:
                total += convert_quantity(c.current_quantity, c.unit, item.default_unit, density_g_per_ml=density)
            except Exception:
                total += c.current_quantity
        if total <= item.reorder_level:
            low_stock_items.append({
                'item_id': item.id,
                'sku': item.sku,
                'name': item.name,
                'total_quantity': str(total),
                'reorder_level': str(item.reorder_level),
                'unit': item.default_unit,
            })

    # SDS audit
    outdated_sds = []
    for prof in ChemicalProfile.objects.select_related('item').filter(item__is_active=True):
        missing = not prof.sds_file and not prof.sds_url
        stale = bool(prof.sds_revision_date and prof.sds_revision_date < sds_cutoff)
        if missing or stale:
            outdated_sds.append({
                'item_id': prof.item_id,
                'sku': prof.item.sku,
                'name': prof.item.name,
                'cas_number': prof.cas_number,
                'missing_sds': missing,
                'sds_revision_date': prof.sds_revision_date.isoformat() if prof.sds_revision_date else None,
            })

    return {
        'as_of': today.isoformat(),
        'expiring_containers': expiring_containers,
        'low_stock_items': low_stock_items,
        'outdated_sds': outdated_sds,
    }


def run_compliance_alerts(*, send_email: bool = False, sds_max_age_years: int = 5) -> dict:
    today = timezone.localdate()
    summary = compute_alerts_summary(days_window=90, sds_max_age_years=sds_max_age_years)
    chemists = list(User.objects.filter(is_active=True, is_chemist=True))
    created_count = 0

    for item_info in summary['low_stock_items']:
        dedupe = f'low_stock:{item_info["item_id"]}:{today.isoformat()}'
        for chem in chemists:
            n = _create_deduped_notification(
                recipient=chem,
                category=Notification.CAT_LOW_STOCK,
                severity=Notification.SEV_WARNING,
                title=f'Low Stock: {item_info["name"]}',
                message=f'Total stock is {item_info["total_quantity"]} {item_info["unit"]} (reorder level: {item_info["reorder_level"]}).',
                link_path='/inventory',
                dedupe_key=dedupe,
                send_email=send_email,
            )
            if n:
                created_count += 1

    for c_info in summary['expiring_containers']:
        days_left = c_info['days_remaining']
        bucket = 'expired' if days_left < 0 else ('30d' if days_left <= 30 else ('60d' if days_left <= 60 else '90d'))
        sev = Notification.SEV_CRITICAL if days_left <= 30 else Notification.SEV_WARNING
        dedupe = f'expiry:{c_info["id"]}:{bucket}:{today.isoformat()}'

        lab_staff = list(
            User.objects.filter(
                is_active=True,
                lab_roles__lab_id=c_info['lab_id'],
                lab_roles__role__in=[LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT],
            ).distinct()
        )
        recipients = {u.id: u for u in chemists + lab_staff}.values()
        status_txt = f'EXPIRED ({abs(days_left)}d ago)' if days_left < 0 else f'expires in {days_left} days'
        for rec in recipients:
            n = _create_deduped_notification(
                recipient=rec,
                category=Notification.CAT_EXPIRY,
                severity=sev,
                title=f'Expiry Alert: {c_info["container_code"]} ({c_info["item_name"]})',
                message=f'Bottle {c_info["container_code"]} in {c_info["lab_code"]} {status_txt} ({c_info["expiry_date"]}).',
                link_path='/compliance',
                dedupe_key=dedupe,
                send_email=send_email,
            )
            if n:
                created_count += 1

    return {'notifications_created': created_count, 'summary': summary}


def build_controlled_register_rows(queryset) -> list[dict]:
    rows = []
    for entry in queryset.select_related('container', 'container__item', 'container__item__chemical_profile', 'container__lab', 'actor'):
        prof = getattr(entry.container.item, 'chemical_profile', None)
        rows.append({
            'id': entry.id,
            'timestamp': entry.created_at.isoformat(),
            'lab_code': entry.container.lab.code,
            'container_code': entry.container.container_code,
            'chemical_name': entry.container.item.name,
            'cas_number': prof.cas_number if prof else '',
            'regulation_category': prof.regulation_category if prof else '',
            'entry_type': entry.entry_type,
            'delta_quantity': str(entry.delta_quantity),
            'before_quantity': str(entry.before_quantity),
            'after_quantity': str(entry.after_quantity),
            'unit': entry.unit,
            'actor': entry.actor.username,
            'source_reference': entry.source_reference,
            'note': entry.note,
        })
    return rows


def render_controlled_register_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    headers = [
        'timestamp', 'lab_code', 'container_code', 'chemical_name', 'cas_number',
        'regulation_category', 'entry_type', 'delta_quantity', 'before_quantity',
        'after_quantity', 'unit', 'actor', 'source_reference', 'note',
    ]
    writer = csv.DictWriter(buf, fieldnames=headers)
    writer.writeheader()
    for r in rows:
        writer.writerow({k: r.get(k, '') for k in headers})
    return buf.getvalue().encode('utf-8')


def render_controlled_register_pdf(rows: list[dict]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=landscape(A4))
    w, h = landscape(A4)

    def draw_header(y_start):
        c.setFont('Helvetica-Bold', 13)
        c.drawString(12 * mm, y_start, 'DMSE Inventory - Controlled Chemical Register')
        c.setFont('Helvetica', 8)
        c.drawString(12 * mm, y_start - 5 * mm, f'Generated: {timezone.now().strftime("%Y-%m-%d %H:%M UTC")} | Entries: {len(rows)}')
        y_hdr = y_start - 12 * mm
        c.setFont('Helvetica-Bold', 7.5)
        cols = [
            (12, 'Date/Time'), (48, 'Lab'), (66, 'Container'), (95, 'Chemical'),
            (142, 'Type'), (165, 'Delta'), (188, 'Balance'), (214, 'Actor'), (238, 'Note'),
        ]
        for x_mm, label in cols:
            c.drawString(x_mm * mm, y_hdr, label)
        c.line(12 * mm, y_hdr - 2 * mm, w - 12 * mm, y_hdr - 2 * mm)
        return y_hdr - 6 * mm

    y = draw_header(h - 14 * mm)
    c.setFont('Helvetica', 7.2)
    for r in rows:
        if y < 16 * mm:
            c.showPage()
            y = draw_header(h - 14 * mm)
            c.setFont('Helvetica', 7.2)
        c.drawString(12 * mm, y, r['timestamp'][:16])
        c.drawString(48 * mm, y, r['lab_code'][:10])
        c.drawString(66 * mm, y, r['container_code'][:16])
        c.drawString(95 * mm, y, r['chemical_name'][:25])
        c.drawString(142 * mm, y, r['entry_type'][:12])
        c.drawString(165 * mm, y, f"{r['delta_quantity']} {r['unit']}"[:14])
        c.drawString(188 * mm, y, f"{r['after_quantity']} {r['unit']}"[:14])
        c.drawString(214 * mm, y, r['actor'][:14])
        c.drawString(238 * mm, y, r['note'][:30])
        y -= 5 * mm

    c.save()
    return buf.getvalue()


@transaction.atomic
def sign_off_stock_take(*, stock_take_id: int, actor) -> StockTake:
    st = StockTake.objects.select_for_update().select_related('lab').get(pk=stock_take_id)
    if not actor.can_adjust_lab(st.lab_id):
        raise PermissionDenied('Only this lab\'s Technical Officer or the Chemist can sign off stock-takes.')
    if st.status == StockTake.STATUS_SIGNED_OFF:
        raise ValidationError('Stock-take is already signed off.')

    for line in st.lines.select_related('container').all():
        if line.counted_quantity != line.container.current_quantity:
            adjust_container_stock(
                container_id=line.container_id,
                new_quantity=line.counted_quantity,
                actor=actor,
                note=f'StockTake #{st.id} sign-off adjustment. {line.note}'.strip(),
            )

    st.status = StockTake.STATUS_SIGNED_OFF
    st.signed_off_by = actor
    st.signed_off_at = timezone.now()
    st.save(update_fields=['status', 'signed_off_by', 'signed_off_at'])
    return st
