from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from accounts.models import LabRole
from accounts.permissions import (
    IsSysAdminOrChemist,
    PasswordChangeNotRequired,
    RejectGuestUnlessAllowedRead,
)
from .models import ContainerCheckout, UsageLog
from .serializers import (
    ContainerCheckoutCreateSerializer,
    ContainerCheckoutSerializer,
    ContainerReturnSerializer,
    UsageLogCreateSerializer,
    UsageLogReviewSerializer,
    UsageLogSerializer,
)
from .services import (
    chemist_decide_container_checkout,
    chemist_decide_controlled_log,
    return_container_checkout,
    review_usage_log,
    submit_container_checkout,
    submit_usage_log,
)


class CanSubmitUsage(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and u.can_submit_usage())


class CanReviewLabUsage(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(
            u
            and u.is_authenticated
            and (
                u.effective_sys_admin
                or u.is_chemist
                or u.has_any_lab_role([LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT])
            )
        )


class UsageLogViewSet(viewsets.ModelViewSet):
    queryset = UsageLog.objects.select_related(
        'user',
        'container',
        'container__item',
        'container__lab',
        'chemist_confirmed_by',
        'reviewed_by',
    ).all()
    http_method_names = ['get', 'post', 'head', 'options']
    filterset_fields = ['status', 'container', 'container__lab', 'user', 'is_controlled_snapshot']
    search_fields = ['container__container_code', 'container__item__name', 'purpose', 'user__username']

    def get_serializer_class(self):
        if self.action == 'create':
            return UsageLogCreateSerializer
        if self.action == 'review':
            return UsageLogReviewSerializer
        return UsageLogSerializer

    def get_permissions(self):
        if self.action in ('chemist_confirm', 'chemist_reject'):
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), IsSysAdminOrChemist()]
        if self.action == 'review':
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), CanReviewLabUsage()]
        if self.action == 'create':
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), CanSubmitUsage()]
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]

    def get_queryset(self):
        u = self.request.user
        qs = super().get_queryset()
        if u.effective_sys_admin or u.is_chemist or u.is_academic_staff:
            return qs
        managed_labs = u.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT])
        if managed_labs:
            return qs.filter(Q(user=u) | Q(container__lab_id__in=managed_labs))
        return qs.filter(user=u)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        try:
            log, was_duplicate = submit_usage_log(
                user=request.user,
                container_id=d['container'].id,
                amount=d['amount'],
                unit=d['unit'],
                purpose=d['purpose'],
                notes=d.get('notes', ''),
                client_uuid=d.get('client_uuid'),
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))

        data = UsageLogSerializer(log).data
        data['idempotent_replay'] = was_duplicate
        return Response(
            data,
            status=status.HTTP_200_OK if was_duplicate else status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'], url_path='chemist-confirm')
    def chemist_confirm(self, request, pk=None):
        log = self.get_object()
        try:
            updated = chemist_decide_controlled_log(
                log_id=log.id,
                chemist=request.user,
                approve=True,
                note=request.data.get('note', ''),
            )
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc))
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(UsageLogSerializer(updated).data)

    @action(detail=True, methods=['post'], url_path='chemist-reject')
    def chemist_reject(self, request, pk=None):
        log = self.get_object()
        try:
            updated = chemist_decide_controlled_log(
                log_id=log.id,
                chemist=request.user,
                approve=False,
                note=request.data.get('note', ''),
            )
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc))
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(UsageLogSerializer(updated).data)

    @action(detail=True, methods=['post'], url_path='review')
    def review(self, request, pk=None):
        log = self.get_object()
        serializer = UsageLogReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        try:
            updated = review_usage_log(
                log_id=log.id,
                reviewer=request.user,
                decision=d['decision'],
                corrected_amount=d.get('corrected_amount'),
                corrected_unit=d.get('corrected_unit') or None,
                note=d.get('note', ''),
            )
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc))
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(UsageLogSerializer(updated).data)


class ContainerCheckoutViewSet(viewsets.ModelViewSet):
    queryset = ContainerCheckout.objects.select_related(
        'user',
        'container',
        'container__item',
        'container__lab',
        'destination_lab',
        'returned_by',
        'chemist_confirmed_by',
    ).all()
    http_method_names = ['get', 'post', 'head', 'options']
    filterset_fields = ['status', 'removal_scope', 'container', 'container__lab', 'user', 'is_controlled_snapshot']
    search_fields = [
        'container__container_code',
        'container__item__name',
        'destination_room',
        'keeping_spot',
        'supervisor_name',
        'user__username',
    ]

    def get_serializer_class(self):
        if self.action == 'create':
            return ContainerCheckoutCreateSerializer
        if self.action == 'return_bottle':
            return ContainerReturnSerializer
        return ContainerCheckoutSerializer

    def get_permissions(self):
        if self.action in ('chemist_confirm', 'chemist_reject'):
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), IsSysAdminOrChemist()]
        if self.action == 'create':
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), CanSubmitUsage()]
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]

    def get_queryset(self):
        u = self.request.user
        qs = super().get_queryset()
        if str(self.request.query_params.get('overdue', '')).lower() in ('1', 'true', 'yes'):
            qs = qs.filter(status=ContainerCheckout.STATUS_CHECKED_OUT, expected_return_at__lt=timezone.now())
        if u.effective_sys_admin or u.is_chemist or u.is_academic_staff:
            return qs
        managed_labs = u.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT])
        if managed_labs:
            return qs.filter(Q(user=u) | Q(container__lab_id__in=managed_labs))
        return qs.filter(user=u)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        try:
            checkout, was_duplicate = submit_container_checkout(
                user=request.user,
                container_id=d['container'].id,
                removal_scope=d['removal_scope'],
                destination_lab_id=d['destination_lab'].id if d.get('destination_lab') else None,
                destination_room=d['destination_room'],
                keeping_spot=d['keeping_spot'],
                supervisor_name=d.get('supervisor_name', ''),
                purpose=d['purpose'],
                expected_return_at=d['expected_return_at'],
                upfront_amount=d.get('upfront_amount'),
                upfront_unit=d.get('upfront_unit') or None,
                client_uuid=d.get('client_uuid'),
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))

        data = ContainerCheckoutSerializer(checkout).data
        data['idempotent_replay'] = was_duplicate
        return Response(
            data,
            status=status.HTTP_200_OK if was_duplicate else status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'], url_path='chemist-confirm')
    def chemist_confirm(self, request, pk=None):
        checkout = self.get_object()
        try:
            updated = chemist_decide_container_checkout(
                checkout_id=checkout.id,
                chemist=request.user,
                approve=True,
                note=request.data.get('note', ''),
            )
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc))
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(ContainerCheckoutSerializer(updated).data)

    @action(detail=True, methods=['post'], url_path='chemist-reject')
    def chemist_reject(self, request, pk=None):
        checkout = self.get_object()
        try:
            updated = chemist_decide_container_checkout(
                checkout_id=checkout.id,
                chemist=request.user,
                approve=False,
                note=request.data.get('note', ''),
            )
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc))
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(ContainerCheckoutSerializer(updated).data)

    @action(detail=True, methods=['post'], url_path='return-bottle')
    def return_bottle(self, request, pk=None):
        checkout = ContainerCheckout.objects.select_related('container').filter(pk=pk).first()
        if not checkout:
            return Response({'detail': 'Checkout not found.'}, status=status.HTTP_404_NOT_FOUND)
        serializer = ContainerReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        try:
            updated = return_container_checkout(
                checkout_id=checkout.id,
                actor=request.user,
                consumed_amount=d.get('consumed_amount'),
                consumed_unit=d.get('consumed_unit') or None,
                return_notes=d.get('return_notes', ''),
            )
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc))
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(ContainerCheckoutSerializer(updated).data)
