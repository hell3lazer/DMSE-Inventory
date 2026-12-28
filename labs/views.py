from django.db.models import ProtectedError
from rest_framework import permissions, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError

from accounts.permissions import (
    IsSysAdmin,
    IsSysAdminOrChemist,
    PasswordChangeNotRequired,
    RejectGuestUnlessAllowedRead,
)
from .models import CabinetType, Lab, Location
from .serializers import CabinetTypeSerializer, LabSerializer, LocationSerializer


class CanManageLocationPermission(permissions.BasePermission):
    """Technical Officers can manage locations in their own lab(s); Chemist & Sys Admin across all labs."""

    def has_permission(self, request, view):
        u = request.user
        if not (u and u.is_authenticated):
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        if u.effective_sys_admin or u.is_chemist:
            return True
        if request.method == 'POST':
            lab_id = request.data.get('lab')
            if lab_id is not None:
                try:
                    return u.is_technical_officer_for(int(lab_id))
                except (TypeError, ValueError):
                    return False
        return u.is_any_technical_officer()

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.can_manage_lab_locations(obj.lab_id)


def _safe_delete(instance, label: str):
    try:
        instance.delete()
    except ProtectedError as exc:
        count = len(exc.protected_objects)
        raise ValidationError(
            f'Cannot delete {label} because {count} dependent record(s) still reference it. '
            'Reassign, merge, or deactivate it instead.'
        )


class LabViewSet(viewsets.ModelViewSet):
    allow_guest_read = True
    queryset = Lab.objects.all()
    serializer_class = LabSerializer
    filterset_fields = ['is_active', 'building']
    search_fields = ['code', 'name', 'building', 'room']

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), IsSysAdmin()]

    def perform_destroy(self, instance):
        _safe_delete(instance, f'lab "{instance.code}"')


class CabinetTypeViewSet(viewsets.ModelViewSet):
    allow_guest_read = True
    queryset = CabinetType.objects.all()
    serializer_class = CabinetTypeSerializer
    filterset_fields = ['is_active']
    search_fields = ['code', 'name']

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), IsSysAdminOrChemist()]

    def perform_destroy(self, instance):
        _safe_delete(instance, f'cabinet type "{instance.name}"')


class LocationViewSet(viewsets.ModelViewSet):
    allow_guest_read = True
    queryset = Location.objects.select_related('lab', 'cabinet_type').all()
    serializer_class = LocationSerializer
    permission_classes = [
        permissions.IsAuthenticated,
        PasswordChangeNotRequired,
        RejectGuestUnlessAllowedRead,
        CanManageLocationPermission,
    ]
    filterset_fields = ['lab', 'cabinet_type', 'is_active']
    search_fields = ['code', 'name', 'room', 'cabinet', 'shelf']

    def perform_update(self, serializer):
        new_lab = serializer.validated_data.get('lab', serializer.instance.lab)
        if not self.request.user.can_manage_lab_locations(new_lab.id):
            raise PermissionDenied('You cannot move or edit locations in a lab you do not manage.')
        serializer.save()

    def perform_destroy(self, instance):
        if not self.request.user.can_manage_lab_locations(instance.lab_id):
            raise PermissionDenied('You cannot delete locations in a lab you do not manage.')
        _safe_delete(instance, f'location "{instance.code}"')
