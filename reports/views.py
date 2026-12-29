import csv
import datetime
import io

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.http import HttpResponse
from django.utils import timezone
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import LabRole
from accounts.permissions import PasswordChangeNotRequired, RejectGuestUnlessAllowedRead
from compliance.services import compute_alerts_summary
from inventory.models import Container, Item, LedgerEntry
from labs.models import Lab
from usage.models import ContainerCheckout, UsageLog


def _get_scoped_lab_ids(user, requested_lab_id=None, *, include_lab_attendant: bool = False) -> list[int] | None:
    """Return None if user has department-wide visibility, list of lab IDs if lab staff, or [] if denied."""
    if getattr(user, 'is_guest', False):
        return []
    if user.is_chemist or user.is_academic_staff or user.effective_sys_admin:
        if requested_lab_id:
            return [int(requested_lab_id)]
        return None
    roles = [LabRole.ROLE_TECHNICAL_OFFICER]
    if include_lab_attendant:
        roles.append(LabRole.ROLE_LAB_ATTENDANT)
    lab_ids = user.managed_lab_ids(roles)
    if not lab_ids:
        return []
    if requested_lab_id:
        req_id = int(requested_lab_id)
        return [req_id] if req_id in lab_ids else []
    return lab_ids


class OversightDashboardView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def get(self, request):
        requested_lab = request.query_params.get('lab')
        lab_ids = _get_scoped_lab_ids(request.user, requested_lab, include_lab_attendant=True)
        if lab_ids == []:
            raise PermissionDenied('Only Academic Staff, Chemist, Sys Admin, Technical Officers, or Lab Attendants (own lab) can access oversight dashboards.')

        containers = Container.objects.filter(status__in=[Container.STATUS_ACTIVE, Container.STATUS_QUARANTINED])
        logs = UsageLog.objects.all()
        checkouts = ContainerCheckout.objects.all()
        labs_qs = Lab.objects.filter(is_active=True)

        if lab_ids is not None:
            containers = containers.filter(lab_id__in=lab_ids)
            logs = logs.filter(container__lab_id__in=lab_ids)
            checkouts = checkouts.filter(container__lab_id__in=lab_ids)
            labs_qs = labs_qs.filter(id__in=lab_ids)

        alerts = compute_alerts_summary(days_window=90, lab_ids=lab_ids)
        since_30d = timezone.now() - datetime.timedelta(days=30)

        daily_trend = list(
            logs.filter(created_at__gte=since_30d)
            .annotate(day=TruncDate('created_at'))
            .values('day')
            .annotate(count=Count('id'))
            .order_by('day')
        )
        for row in daily_trend:
            row['day'] = row['day'].isoformat() if row['day'] else ''

        top_consumed = list(
            logs.filter(created_at__gte=since_30d, status__in=[UsageLog.STATUS_SUBMITTED, UsageLog.STATUS_VERIFIED, UsageLog.STATUS_CORRECTED])
            .values('container__item__id', 'container__item__name', 'container__unit')
            .annotate(log_count=Count('id'), total_used=Sum('amount_container_unit'))
            .order_by('-log_count')[:10]
        )

        per_lab = []
        for lab in labs_qs:
            c_lab = containers.filter(lab=lab)
            l_lab = logs.filter(container__lab=lab)
            ch_lab = checkouts.filter(container__lab=lab)
            per_lab.append({
                'lab_id': lab.id,
                'lab_code': lab.code,
                'lab_name': lab.name,
                'active_containers': c_lab.filter(status=Container.STATUS_ACTIVE).count(),
                'quarantined_containers': c_lab.filter(status=Container.STATUS_QUARANTINED).count(),
                'controlled_containers': c_lab.filter(item__chemical_profile__is_controlled=True).count(),
                'pending_review_logs': l_lab.filter(status=UsageLog.STATUS_SUBMITTED).count(),
                'pending_chemist_logs': l_lab.filter(status=UsageLog.STATUS_PENDING_CHEMIST).count(),
                'active_off_shelf': ch_lab.filter(status=ContainerCheckout.STATUS_CHECKED_OUT).count(),
            })

        now_ts = timezone.now()
        unassigned_qs = Container.objects.filter(status=Container.STATUS_UNASSIGNED)
        if lab_ids is not None:
            unassigned_qs = unassigned_qs.filter(Q(lab_id__in=lab_ids) | Q(lab__isnull=True))
        return Response({
            'kpis': {
                'total_items': Item.objects.filter(is_active=True).count(),
                'active_containers': containers.filter(status=Container.STATUS_ACTIVE).count(),
                'unassigned_containers': unassigned_qs.count(),
                'controlled_containers': containers.filter(item__chemical_profile__is_controlled=True).count(),
                'low_stock_count': len(alerts['low_stock_items']),
                'expiring_90d_count': len(alerts['expiring_containers']),
                'outdated_sds_count': len(alerts['outdated_sds']),
                'pending_chemist_count': logs.filter(status=UsageLog.STATUS_PENDING_CHEMIST).count() + checkouts.filter(status=ContainerCheckout.STATUS_PENDING_CHEMIST).count(),
                'pending_review_count': logs.filter(status=UsageLog.STATUS_SUBMITTED).count(),
                'active_off_shelf_count': checkouts.filter(status=ContainerCheckout.STATUS_CHECKED_OUT).count(),
                'overdue_off_shelf_count': checkouts.filter(status=ContainerCheckout.STATUS_CHECKED_OUT, expected_return_at__lt=now_ts).count(),
            },
            'per_lab': per_lab,
            'daily_usage_trend': daily_trend,
            'top_consumed': top_consumed,
        })


class InventoryExportView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def get(self, request):
        lab_ids = _get_scoped_lab_ids(request.user, request.query_params.get('lab'))
        if lab_ids == []:
            raise PermissionDenied('You do not have permission to export department/lab inventory.')

        qs = Container.objects.select_related('item', 'item__chemical_profile', 'lab', 'location').order_by('lab__code', 'container_code')
        if lab_ids is not None:
            qs = qs.filter(lab_id__in=lab_ids)

        rows = []
        for c in qs:
            prof = getattr(c.item, 'chemical_profile', None) if c.item_id else None
            rows.append({
                'container_code': c.container_code,
                'lab_code': c.lab.code if c.lab_id else '',
                'location': c.location.code if c.location else '',
                'item_name': c.item.name if c.item_id else 'Unassigned QR',
                'item_type': c.item.item_type if c.item_id else '',
                'cas_number': prof.cas_number if prof else '',
                'is_controlled': 'Yes' if (prof and prof.is_controlled) else 'No',
                'current_quantity': str(c.current_quantity),
                'unit': c.unit,
                'status': c.status,
                'expiry_date': c.expiry_date.isoformat() if c.expiry_date else '',
            })

        output = (request.query_params.get('output') or 'csv').lower()
        if output == 'pdf':
            buf = io.BytesIO()
            p = canvas.Canvas(buf, pagesize=landscape(A4))
            w, h = landscape(A4)
            y = h - 14 * mm
            p.setFont('Helvetica-Bold', 12)
            p.drawString(12 * mm, y, 'DMSE Inventory - Department Stock Export')
            y -= 8 * mm
            p.setFont('Helvetica-Bold', 8)
            p.drawString(12 * mm, y, 'Code | Lab | Item | CAS | Qty | Status | Expiry')
            y -= 5 * mm
            p.setFont('Helvetica', 7.5)
            for r in rows:
                if y < 15 * mm:
                    p.showPage()
                    y = h - 15 * mm
                    p.setFont('Helvetica', 7.5)
                line = f"{r['container_code']} | {r['lab_code']} | {r['item_name'][:32]} | {r['cas_number'] or '-'} | {r['current_quantity']} {r['unit']} | {r['status']} | {r['expiry_date'] or '-'}"
                p.drawString(12 * mm, y, line)
                y -= 4.8 * mm
            p.save()
            resp = HttpResponse(buf.getvalue(), content_type='application/pdf')
            resp['Content-Disposition'] = 'attachment; filename="dmse_inventory_export.pdf"'
            return resp

        buf = io.StringIO()
        headers = ['container_code', 'lab_code', 'location', 'item_name', 'item_type', 'cas_number', 'is_controlled', 'current_quantity', 'unit', 'status', 'expiry_date']
        writer = csv.DictWriter(buf, fieldnames=headers)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
        resp = HttpResponse(buf.getvalue().encode('utf-8'), content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="dmse_inventory_export.csv"'
        return resp


class UsageExportView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def get(self, request):
        lab_ids = _get_scoped_lab_ids(request.user, request.query_params.get('lab'))
        if lab_ids == []:
            raise PermissionDenied('You do not have permission to export usage logs.')

        qs = UsageLog.objects.select_related('user', 'container', 'container__item', 'container__lab').order_by('-created_at')
        if lab_ids is not None:
            qs = qs.filter(container__lab_id__in=lab_ids)

        buf = io.StringIO()
        headers = ['id', 'timestamp', 'lab_code', 'container_code', 'item_name', 'user', 'amount_entered', 'unit_entered', 'amount_container_unit', 'corrected_amount', 'status', 'purpose']
        writer = csv.DictWriter(buf, fieldnames=headers)
        writer.writeheader()
        for log in qs:
            writer.writerow({
                'id': log.id,
                'timestamp': log.created_at.isoformat(),
                'lab_code': log.container.lab.code,
                'container_code': log.container.container_code,
                'item_name': log.container.item.name,
                'user': log.user.username,
                'amount_entered': str(log.amount_entered),
                'unit_entered': log.unit_entered,
                'amount_container_unit': str(log.amount_container_unit),
                'corrected_amount': str(log.corrected_amount_container_unit or ''),
                'status': log.status,
                'purpose': log.purpose,
            })
        resp = HttpResponse(buf.getvalue().encode('utf-8'), content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="dmse_usage_export.csv"'
        return resp
