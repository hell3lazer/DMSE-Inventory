from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied

from .models import LabRole


class PasswordChangeNotRequired(permissions.BasePermission):
    """Block API usage until a user clears their forced first-login password change."""

    message = 'Password change required before accessing the system.'

    def has_permission(self, request, view):
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated or getattr(user, 'is_guest', False):
            return True
        if getattr(view, 'allow_must_change_password', False):
            return True
        if user.must_change_password:
            raise PermissionDenied(
                detail='Password change required on first login.',
                code='password_change_required',
            )
        return True


class RejectGuestUnlessAllowedRead(permissions.BasePermission):
    """Restrict Guest tokens strictly to SAFE_METHODS on views marked allow_guest_read = True."""

    message = 'Guest access is read-only and restricted to inventory views.'

    def has_permission(self, request, view):
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated or not getattr(user, 'is_guest', False):
            return True
        if request.method not in permissions.SAFE_METHODS:
            raise PermissionDenied(
                detail='Guest sessions are read-only.',
                code='guest_read_only',
            )
        if not getattr(view, 'allow_guest_read', False):
            raise PermissionDenied(
                detail='Guest access is restricted to inventory views.',
                code='guest_restricted',
            )
        return True


class IsSysAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and not getattr(u, 'is_guest', False) and u.effective_sys_admin)


class IsChemist(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and not getattr(u, 'is_guest', False) and u.is_chemist)


class IsSysAdminOrChemist(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and not getattr(u, 'is_guest', False) and (u.effective_sys_admin or u.is_chemist))


class CanProvisionStudents(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and not getattr(u, 'is_guest', False) and u.can_provision_students())


class IsStaffMemberOrAcademicReadOnly(permissions.BasePermission):
    """Allow read-only for Academic Staff/Sys Admin/Chemist/Lab Staff; restrict writes."""

    def has_permission(self, request, view):
        u = request.user
        if not (u and u.is_authenticated):
            return False
        if request.method in permissions.SAFE_METHODS:
            return not getattr(u, 'is_guest', False)
        return bool(
            not getattr(u, 'is_guest', False)
            and (
                u.effective_sys_admin
                or u.is_chemist
                or u.has_any_lab_role([LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT])
            )
        )


def resolve_object_lab_id(obj) -> int | None:
    if obj is None:
        return None
    if hasattr(obj, 'lab_id'):
        return obj.lab_id
    if hasattr(obj, 'container') and getattr(obj.container, 'lab_id', None):
        return obj.container.lab_id
    if hasattr(obj, 'id') and obj.__class__.__name__ == 'Lab':
        return obj.id
    return None
