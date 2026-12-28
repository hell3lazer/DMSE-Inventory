import math
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenRefreshView

from .guest import GuestUser, mint_guest_access_token
from .models import LabRole
from .permissions import (
    CanProvisionStudents,
    IsSysAdmin,
    PasswordChangeNotRequired,
    RejectGuestUnlessAllowedRead,
)
from .serializers import (
    AdminUserCreateSerializer,
    ChangePasswordSerializer,
    CustomTokenObtainPairSerializer,
    LabRoleSerializer,
    StudentProvisionSerializer,
    UserProfileSerializer,
)
from .services import (
    bulk_provision_students_from_csv,
    render_credential_slips_pdf,
    reset_user_password,
)

User = get_user_model()


class LoginView(APIView):
    """Non-leaking authentication endpoint with automatic temporary lockout."""

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        username = (request.data.get('username') or '').strip()
        password = request.data.get('password') or ''
        if not username or not password:
            return Response(
                {'code': 'missing_credentials', 'detail': 'Username and password are required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        max_attempts = int(getattr(settings, 'LOGIN_MAX_ATTEMPTS', 5))
        lock_minutes = int(getattr(settings, 'LOGIN_LOCKOUT_MINUTES', 15))
        now = timezone.now()

        user = User.objects.filter(username=username).first()
        if user is None:
            # Uniform 401 message to prevent username enumeration
            return Response(
                {'code': 'invalid_credentials', 'detail': 'Invalid username or password.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Check active temporary lockout before evaluating password
        if user.locked_until and user.locked_until > now:
            remaining_sec = (user.locked_until - now).total_seconds()
            remaining_min = max(1, math.ceil(remaining_sec / 60))
            return Response(
                {
                    'code': 'account_locked',
                    'detail': f'Account temporarily locked after multiple failed attempts. Try again in {remaining_min} minute(s) or contact a System Administrator.',
                    'locked_until': user.locked_until.isoformat(),
                },
                status=423,
            )

        # If password is wrong, increment failed_login_attempts & apply lockout at threshold
        if not user.check_password(password):
            attempts = user.failed_login_attempts + 1
            update_fields = ['failed_login_attempts']
            user.failed_login_attempts = attempts
            if attempts >= max_attempts:
                user.locked_until = now + timedelta(minutes=lock_minutes)
                update_fields.append('locked_until')
                user.save(update_fields=update_fields)
                return Response(
                    {
                        'code': 'account_locked',
                        'detail': f'Account temporarily locked after {max_attempts} failed attempts. Try again in {lock_minutes} minute(s) or contact a System Administrator.',
                        'locked_until': user.locked_until.isoformat(),
                    },
                    status=423,
                )
            user.save(update_fields=update_fields)
            return Response(
                {'code': 'invalid_credentials', 'detail': 'Invalid username or password.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Password matched — now check disabled / admin-locked status (no leak on wrong password!)
        if not user.is_active or user.is_locked_by_admin:
            return Response(
                {
                    'code': 'account_disabled',
                    'detail': 'This account has been disabled or locked by an administrator.',
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        # Successful login: clear lockout counters and update last_login
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login = now
        user.save(update_fields=['failed_login_attempts', 'locked_until', 'last_login'])

        refresh = CustomTokenObtainPairSerializer.get_token(user)
        return Response({
            'refresh': str(refresh),
            'access': str(refresh.access_token),
            'user': UserProfileSerializer(user).data,
        })


class GuestLoginView(APIView):
    """Issue a credential-free, read-only Guest JWT token."""

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        guest = GuestUser()
        hours = int(getattr(settings, 'GUEST_TOKEN_LIFETIME_HOURS', 4))
        access_token = mint_guest_access_token(lifetime_hours=hours)
        return Response({
            'access': access_token,
            'refresh': '',
            'user': guest.to_profile_dict(),
        })


class RefreshView(TokenRefreshView):
    permission_classes = [permissions.AllowAny]


class MeView(APIView):
    allow_must_change_password = True
    allow_guest_read = True
    permission_classes = [permissions.IsAuthenticated, RejectGuestUnlessAllowedRead]

    def get(self, request):
        if getattr(request.user, 'is_guest', False):
            return Response(request.user.to_profile_dict())
        return Response(UserProfileSerializer(request.user).data)


class ChangePasswordView(APIView):
    allow_must_change_password = True
    permission_classes = [permissions.IsAuthenticated, RejectGuestUnlessAllowedRead]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data['new_password'])
        user.must_change_password = False
        user.save(update_fields=['password', 'must_change_password'])
        return Response({'detail': 'Password changed successfully.', 'must_change_password': False})


class UserManagementViewSet(viewsets.ModelViewSet):
    """
    Sys Admin: full user CRUD + role assignment + reset/unlock any user.
    Technical Officer: list students, provision single/bulk student accounts, reset/unlock student accounts.
    """

    queryset = User.objects.prefetch_related('lab_roles__lab').all().order_by('username')

    def get_permissions(self):
        if self.action in (
            'list',
            'retrieve',
            'provision_student',
            'bulk_import_students',
            'reset_password',
            'unlock',
            'credential_slips_pdf',
        ):
            return [
                permissions.IsAuthenticated(),
                PasswordChangeNotRequired(),
                RejectGuestUnlessAllowedRead(),
                CanProvisionStudents(),
            ]
        return [
            permissions.IsAuthenticated(),
            PasswordChangeNotRequired(),
            RejectGuestUnlessAllowedRead(),
            IsSysAdmin(),
        ]

    def get_queryset(self):
        user = self.request.user
        qs = super().get_queryset()
        if user.effective_sys_admin:
            return qs
        return qs.filter(is_student=True)

    def get_serializer_class(self):
        if self.action == 'create':
            return AdminUserCreateSerializer
        return UserProfileSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        payload = UserProfileSerializer(user).data
        temp_pw = getattr(serializer, '_temporary_password', None)
        if temp_pw:
            payload['temporary_password'] = temp_pw
        return Response(payload, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='students/provision')
    def provision_student(self, request):
        serializer = StudentProvisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cred = serializer.save()
        user = User.objects.get(id=cred.user_id)
        return Response(
            {
                'user': UserProfileSerializer(user).data,
                'temporary_password': cred.temporary_password,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=False,
        methods=['post'],
        url_path='students/bulk-import',
        parser_classes=[MultiPartParser, FormParser],
    )
    def bulk_import_students(self, request):
        upload = request.FILES.get('file')
        if not upload:
            return Response({'detail': 'CSV file is required under field "file".'}, status=status.HTTP_400_BAD_REQUEST)
        dry_run = str(request.query_params.get('dry_run', 'false')).lower() in ('1', 'true', 'yes')
        result = bulk_provision_students_from_csv(upload, dry_run=dry_run)
        if str(request.query_params.get('output', '')).lower() == 'pdf' and not dry_run:
            pdf_bytes = render_credential_slips_pdf(result['created'])
            resp = HttpResponse(pdf_bytes, content_type='application/pdf')
            resp['Content-Disposition'] = 'attachment; filename="student_credentials.pdf"'
            return resp
        return Response(result, status=status.HTTP_200_OK if dry_run else status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='reset-password')
    def reset_password(self, request, pk=None):
        target = self.get_object()
        if not request.user.effective_sys_admin:
            if (
                not target.is_student
                or target.effective_sys_admin
                or target.is_chemist
                or target.is_academic_staff
                or target.lab_roles.exists()
            ):
                raise PermissionDenied('Technical Officers can only reset student accounts.')
        cred = reset_user_password(target)
        return Response({
            'user_id': cred.user_id,
            'username': cred.username,
            'full_name': cred.full_name,
            'student_or_staff_id': cred.student_or_staff_id,
            'email': cred.email,
            'temporary_password': cred.temporary_password,
            'must_change_password': True,
        })

    @action(detail=True, methods=['post'], url_path='unlock')
    def unlock(self, request, pk=None):
        target = self.get_object()
        if not request.user.effective_sys_admin:
            if (
                not target.is_student
                or target.effective_sys_admin
                or target.is_chemist
                or target.is_academic_staff
                or target.lab_roles.exists()
            ):
                raise PermissionDenied('Technical Officers can only unlock student accounts.')
        target.failed_login_attempts = 0
        target.locked_until = None
        target.is_locked_by_admin = False
        target.save(update_fields=['failed_login_attempts', 'locked_until', 'is_locked_by_admin'])
        return Response(UserProfileSerializer(target).data)

    @action(detail=False, methods=['post'], url_path='credential-slips', parser_classes=[JSONParser])
    def credential_slips_pdf(self, request):
        credentials = request.data.get('credentials', [])
        if not isinstance(credentials, list) or not credentials:
            return Response({'detail': 'Provide a non-empty list of credentials.'}, status=status.HTTP_400_BAD_REQUEST)
        pdf_bytes = render_credential_slips_pdf(credentials)
        resp = HttpResponse(pdf_bytes, content_type='application/pdf')
        resp['Content-Disposition'] = 'attachment; filename="credential_slips.pdf"'
        return resp


class LabRoleViewSet(viewsets.ModelViewSet):
    queryset = LabRole.objects.select_related('user', 'lab').all()
    serializer_class = LabRoleSerializer
    permission_classes = [
        permissions.IsAuthenticated,
        PasswordChangeNotRequired,
        RejectGuestUnlessAllowedRead,
        IsSysAdmin,
    ]
    filterset_fields = ['user', 'lab', 'role']

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)
