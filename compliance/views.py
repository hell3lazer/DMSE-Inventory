from decimal import Decimal

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import LabRole
from accounts.permissions import PasswordChangeNotRequired, RejectGuestUnlessAllowedRead
from inventory.models import Container, LedgerEntry
from .models import Notification, StockTake, StockTakeLine
from .serializers import NotificationSerializer, StockTakeSerializer
from .services import (
    build_controlled_register_rows,
    compute_alerts_summary,
    render_controlled_register_csv,
    render_controlled_register_pdf,
    run_compliance_alerts,
    sign_off_stock_take,
)


def _allowed_compliance_lab_ids(user) -> list[int] | None:
    if user.is_chemist or user.is_academic_staff or user.effective_sys_admin:
        return None
    return user.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER])


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]
    filterset_fields = ['is_read', 'category', 'severity']

    def get_queryset(self):
        return Notification.objects.filter(recipient=self.request.user)

    @action(detail=True, methods=['post'], url_path='mark-read')
    def mark_read(self, request, pk=None):
        notif = self.get_object()
        notif.is_read = True
        notif.read_at = timezone.now()
        notif.save(update_fields=['is_read', 'read_at'])
        return Response(NotificationSerializer(notif).data)

    @action(detail=False, methods=['post'], url_path='mark-all-read')
    def mark_all_read(self, request):
        updated = self.get_queryset().filter(is_read=False).update(is_read=True, read_at=timezone.now())
        return Response({'marked_read': updated})

    @action(detail=False, methods=['get'], url_path='unread-count')
    def unread_count(self, request):
        return Response({'unread_count': self.get_queryset().filter(is_read=False).count()})


class ComplianceAlertsSummaryView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def get(self, request):
        u = request.user
        lab_ids = None if (u.is_chemist or u.is_academic_staff or u.effective_sys_admin) else u.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT])
        if lab_ids == []:
            raise PermissionDenied('Only lab staff, Chemist, or Academic Staff can view compliance alerts.')
        days = int(request.query_params.get('days', 90) or 90)
        sds_years = int(request.query_params.get('sds_years', 5) or 5)
        return Response(compute_alerts_summary(days_window=days, sds_max_age_years=sds_years, lab_ids=lab_ids))

    def post(self, request):
        if not (request.user.is_chemist or request.user.effective_sys_admin):
            raise PermissionDenied('Only Chemist or Sys Admin can trigger compliance alert dispatch.')
        result = run_compliance_alerts(send_email=bool(request.data.get('send_email', False)))
        return Response({'notifications_created': result['notifications_created']})


class ControlledRegisterView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def get(self, request):
        u = request.user
        allowed_labs = _allowed_compliance_lab_ids(u)
        if allowed_labs == []:
            raise PermissionDenied('Only Chemist, Academic Staff, or a Technical Officer (own lab) can access the controlled register.')

        qs = LedgerEntry.objects.filter(container__item__chemical_profile__is_controlled=True)
        if allowed_labs is not None:
            qs = qs.filter(container__lab_id__in=allowed_labs)

        lab_id = request.query_params.get('lab')
        if lab_id:
            qs = qs.filter(container__lab_id=lab_id)
        item_id = request.query_params.get('item')
        if item_id:
            qs = qs.filter(container__item_id=item_id)

        rows = build_controlled_register_rows(qs.order_by('-created_at', '-id'))
        output = (request.query_params.get('output') or 'json').lower()
        if output == 'csv':
            resp = HttpResponse(render_controlled_register_csv(rows), content_type='text/csv')
            resp['Content-Disposition'] = 'attachment; filename="controlled_register.csv"'
            return resp
        if output == 'pdf':
            resp = HttpResponse(render_controlled_register_pdf(rows), content_type='application/pdf')
            resp['Content-Disposition'] = 'attachment; filename="controlled_register.pdf"'
            return resp
        return Response({'count': len(rows), 'results': rows})


class StockTakeViewSet(viewsets.ModelViewSet):
    queryset = StockTake.objects.select_related('lab', 'started_by', 'signed_off_by').prefetch_related('lines__container__item').all()
    serializer_class = StockTakeSerializer
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]
    filterset_fields = ['lab', 'status']

    def get_queryset(self):
        u = self.request.user
        qs = super().get_queryset()
        if u.is_chemist or u.is_academic_staff or u.effective_sys_admin:
            return qs
        lab_ids = u.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT])
        if lab_ids:
            return qs.filter(lab_id__in=lab_ids)
        return qs.none()

    def perform_create(self, serializer):
        u = self.request.user
        lab = serializer.validated_data['lab']
        if not u.can_review_lab(lab.id):
            raise PermissionDenied('You cannot start a stock-take for this lab.')
        st = serializer.save(started_by=u)
        # Pre-populate lines for all active/empty containers in the lab
        containers = Container.objects.filter(
            lab=lab,
            status__in=[Container.STATUS_ACTIVE, Container.STATUS_QUARANTINED],
        )
        StockTakeLine.objects.bulk_create([
            StockTakeLine(
                stock_take=st,
                container=c,
                system_quantity=c.current_quantity,
                counted_quantity=c.current_quantity,
                unit=c.unit,
            )
            for c in containers
        ])

    @action(detail=True, methods=['post'], url_path='update-counts')
    def update_counts(self, request, pk=None):
        st = self.get_object()
        if not request.user.can_review_lab(st.lab_id):
            raise PermissionDenied('You cannot update counts in this lab.')
        if st.status != StockTake.STATUS_DRAFT:
            raise ValidationError('Cannot update counts after stock-take sign-off.')
        counts = request.data.get('lines', [])
        for entry in counts:
            cid = entry.get('container')
            qty = entry.get('counted_quantity')
            note = entry.get('note', '')
            if cid is None or qty is None:
                continue
            line = get_object_or_404(StockTakeLine, stock_take=st, container_id=cid)
            line.counted_quantity = Decimal(str(qty))
            line.note = note
            line.save(update_fields=['counted_quantity', 'note'])
        st.refresh_from_db()
        return Response(StockTakeSerializer(st).data)

    @action(detail=True, methods=['post'], url_path='sign-off')
    def sign_off(self, request, pk=None):
        st = self.get_object()
        try:
            signed = sign_off_stock_take(stock_take_id=st.id, actor=request.user)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc))
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(StockTakeSerializer(signed).data)
