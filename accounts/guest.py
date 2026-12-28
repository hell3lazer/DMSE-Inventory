from datetime import timedelta

from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import AccessToken


class GuestUser:
    """In-memory read-only principal for credential-free Guest sessions."""

    id = None
    pk = None
    username = 'guest'
    email = ''
    first_name = 'Guest'
    last_name = 'Viewer'
    student_or_staff_id = ''
    phone = ''
    department = 'DMSE'
    must_change_password = False
    is_active = True
    is_authenticated = True
    is_anonymous = False
    is_superuser = False
    is_staff = False
    is_student = False
    is_chemist = False
    is_academic_staff = False
    is_sys_admin = False
    is_guest = True

    @property
    def effective_sys_admin(self) -> bool:
        return False

    def get_full_name(self) -> str:
        return 'Guest (Read-Only)'

    def has_lab_role(self, role: str, lab_id: int) -> bool:
        return False

    def has_any_lab_role(self, roles, lab_id=None) -> bool:
        return False

    def managed_lab_ids(self, roles=None) -> list[int]:
        return []

    def is_any_technical_officer(self) -> bool:
        return False

    def is_technical_officer_for(self, lab_id: int) -> bool:
        return False

    def is_lab_attendant_for(self, lab_id: int) -> bool:
        return False

    def can_review_lab(self, lab_id: int) -> bool:
        return False

    def can_adjust_lab(self, lab_id: int) -> bool:
        return False

    def can_manage_lab_locations(self, lab_id: int) -> bool:
        return False

    def can_provision_students(self) -> bool:
        return False

    def can_submit_usage(self) -> bool:
        return False

    def get_role_summary(self) -> dict:
        return {'global_roles': ['guest'], 'lab_roles': []}

    def to_profile_dict(self) -> dict:
        return {
            'id': None,
            'username': 'guest',
            'email': '',
            'first_name': 'Guest',
            'last_name': 'Viewer',
            'full_name': 'Guest (Read-Only)',
            'student_or_staff_id': '',
            'phone': '',
            'department': 'DMSE',
            'must_change_password': False,
            'is_active': True,
            'is_student': False,
            'is_chemist': False,
            'is_academic_staff': False,
            'is_sys_admin': False,
            'is_guest': True,
            'roles': self.get_role_summary(),
            'date_joined': None,
            'last_login': None,
        }


def mint_guest_access_token(lifetime_hours: int = 4) -> str:
    token = AccessToken()
    token.set_exp(lifetime=timedelta(hours=lifetime_hours))
    token['is_guest'] = True
    token['username'] = 'guest'
    token['must_change_password'] = False
    return str(token)


class DMSEJWTAuthentication(JWTAuthentication):
    """JWT authentication supporting stateless read-only Guest tokens."""

    def get_user(self, validated_token):
        if validated_token.get('is_guest'):
            return GuestUser()
        return super().get_user(validated_token)
