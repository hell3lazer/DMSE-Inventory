from django.db import transaction
from django.utils import timezone
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from accounts.models import LabRole
from accounts.permissions import PasswordChangeNotRequired, RejectGuestUnlessAllowedRead
from .models import CheckoutRecord, EquipmentAsset
from .serializers import CheckoutRecordSerializer, EquipmentAssetSerializer


class EquipmentAssetViewSet(viewsets.ModelViewSet):
    allow_guest_read = True
    queryset = EquipmentAsset.objects.select_related('item', 'lab', 'location').all()
    serializer_class = EquipmentAssetSerializer
    filterset_fields = ['lab', 'status', 'item__item_type']
    search_fields = ['asset_tag', 'serial_number', 'item__name']

    def get_permissions(self):
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]

    def create(self, request, *args, **kwargs):
        lab_id = request.data.get('lab')
        if lab_id not in (None, ''):
            try:
                if not request.user.can_manage_lab_locations(int(lab_id)):
                    raise PermissionDenied('Only lab Technical Officer, Chemist, or Sys Admin can register equipment assets.')
            except (TypeError, ValueError):
                pass
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        lab = serializer.validated_data['lab']
        if not self.request.user.can_manage_lab_locations(lab.id):
            raise PermissionDenied('Only lab Technical Officer, Chemist, or Sys Admin can register equipment assets.')
        serializer.save()

    def perform_update(self, serializer):
        if not self.request.user.can_manage_lab_locations(serializer.instance.lab_id):
            raise PermissionDenied('Only lab Technical Officer, Chemist, or Sys Admin can update equipment assets.')
        serializer.save()

    def perform_destroy(self, instance):
        if not self.request.user.can_manage_lab_locations(instance.lab_id):
            raise PermissionDenied('Only lab Technical Officer, Chemist, or Sys Admin can delete equipment assets.')
        from django.db.models import ProtectedError
        try:
            instance.delete()
        except ProtectedError as exc:
            raise ValidationError(f'Cannot delete equipment "{instance.asset_tag}": {len(exc.protected_objects)} dependent checkout record(s) exist.')


class CheckoutRecordViewSet(viewsets.ModelViewSet):
    queryset = CheckoutRecord.objects.select_related('asset', 'asset__item', 'asset__lab', 'borrower').all()
    serializer_class = CheckoutRecordSerializer
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]
    http_method_names = ['get', 'post', 'head', 'options']
    filterset_fields = ['status', 'asset__lab', 'borrower']

    def get_queryset(self):
        u = self.request.user
        qs = super().get_queryset()
        if u.effective_sys_admin or u.is_chemist or u.is_academic_staff:
            return qs
        labs = u.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT])
        if labs:
            return qs.filter(asset__lab_id__in=labs)
        return qs.filter(borrower=u)

    def perform_create(self, serializer):
        asset = serializer.validated_data['asset']
        if asset.status != EquipmentAsset.STATUS_AVAILABLE:
            raise ValidationError(f'Asset "{asset.asset_tag}" is currently "{asset.status}" and cannot be requested.')
        serializer.save(borrower=self.request.user, status=CheckoutRecord.STATUS_REQUESTED)

    @action(detail=True, methods=['post'], url_path='approve-checkout')
    @transaction.atomic
    def approve_checkout(self, request, pk=None):
        rec = CheckoutRecord.objects.select_for_update().select_related('asset').get(pk=pk)
        if not request.user.can_review_lab(rec.asset.lab_id):
            raise PermissionDenied('Only lab staff or Chemist can approve equipment checkout.')
        if rec.status != CheckoutRecord.STATUS_REQUESTED:
            raise ValidationError('Only requested checkouts can be approved.')
        if rec.asset.status != EquipmentAsset.STATUS_AVAILABLE:
            raise ValidationError('Equipment asset is no longer available.')
        rec.asset.status = EquipmentAsset.STATUS_CHECKED_OUT
        rec.asset.save(update_fields=['status', 'updated_at'])
        rec.status = CheckoutRecord.STATUS_CHECKED_OUT
        rec.issued_by = request.user
        rec.checked_out_at = timezone.now()
        rec.save(update_fields=['status', 'issued_by', 'checked_out_at'])
        return Response(CheckoutRecordSerializer(rec).data)

    @action(detail=True, methods=['post'], url_path='mark-returned')
    @transaction.atomic
    def mark_returned(self, request, pk=None):
        rec = CheckoutRecord.objects.select_for_update().select_related('asset').get(pk=pk)
        if not request.user.can_review_lab(rec.asset.lab_id):
            raise PermissionDenied('Only lab staff or Chemist can process equipment returns.')
        if rec.status != CheckoutRecord.STATUS_CHECKED_OUT:
            raise ValidationError('Only checked-out records can be marked returned.')
        rec.asset.status = EquipmentAsset.STATUS_AVAILABLE
        rec.asset.save(update_fields=['status', 'updated_at'])
        rec.status = CheckoutRecord.STATUS_RETURNED
        rec.returned_to = request.user
        rec.returned_at = timezone.now()
        rec.condition_on_return = request.data.get('condition_on_return', '')
        rec.save(update_fields=['status', 'returned_to', 'returned_at', 'condition_on_return'])
        return Response(CheckoutRecordSerializer(rec).data)
