import math
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenRefreshView

from .guest import GuestUser, mint_guest_access_token
from .models import AccountAuditLog, LabRole
from .permissions import (
    CanProvisionStudents,
    IsSysAdmin,
    PasswordChangeNotRequired,
    RejectGuestUnlessAllowedRead,
)
from .serializers import (
    AccountAuditLogSerializer,
    AdminUserCreateSerializer,
    AdminUserUpdateSerializer,
    ChangePasswordSerializer,
    CustomTokenObtainPairSerializer,
    LabRoleSerializer,
    StudentProvisionSerializer,
    UserProfileSerializer,
    other_active_sys_admin_exists,
)
from .services import (
    build_account_import_template_bytes,
    bulk_provision_accounts,
    bulk_provision_students_from_csv,
    record_account_audit,
    render_credential_slips_pdf,
    reset_user_password,
    snapshot_user_state,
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
            return Response(
                {'code': 'invalid_credentials', 'detail': 'Invalid username or password.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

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

        if not user.is_active or user.is_locked_by_admin:
            return Response(
                {
                    'code': 'account_disabled',
                    'detail': 'This account has been disabled or locked by an administrator.',
                },
                status=status.HTTP_403_FORBIDDEN,
            )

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
    Sys Admin: full user CRUD (single & bulk multi-role), editing with safety guardrails,
    audit log viewer, password reset, and unlock.
    Technical Officer: list students, provision single/bulk student accounts, reset/unlock student accounts.
    """

    queryset = User.objects.prefetch_related('lab_roles__lab').all().order_by('username')
    search_fields = ['username', 'email', 'first_name', 'last_name', 'student_or_staff_id', 'department']
    filterset_fields = [
        'is_active',
        'is_student',
        'is_chemist',
        'is_academic_staff',
        'is_sys_admin',
        'is_locked_by_admin',
    ]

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
        if self.action in ('update', 'partial_update'):
            return AdminUserUpdateSerializer
        return UserProfileSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        payload = UserProfileSerializer(user).data
        temp_pw = getattr(serializer, '_temporary_password', None)
        if temp_pw:
            payload['temporary_password'] = temp_pw
        return Response(payload, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(
            instance,
            data=request.data,
            partial=partial,
            context={'request': request},
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserProfileSerializer(user).data)

    def perform_destroy(self, instance):
        if instance.pk == self.request.user.pk:
            raise ValidationError('You cannot delete your own account.')
        if instance.effective_sys_admin and instance.is_active and not instance.is_locked_by_admin:
            if not other_active_sys_admin_exists(instance.pk):
                raise ValidationError('Cannot delete the last active System Administrator.')
        state = snapshot_user_state(instance)
        uname = instance.username
        instance.delete()
        record_account_audit(
            target_user=None,
            target_username=uname,
            actor=self.request.user,
            action=AccountAuditLog.ACTION_DELETED,
            source=AccountAuditLog.SOURCE_UI_API,
            summary=f'Deleted account {uname}.',
            changes={'deleted_state': {'from': state, 'to': None}},
        )

    @action(detail=False, methods=['post'], url_path='bulk-provision', parser_classes=[MultiPartParser, FormParser])
    def bulk_provision(self, request):
        upload = request.FILES.get('file')
        if not upload:
            return Response(
                {'detail': 'CSV or XLSX file is required under field "file".'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        dry_run = str(request.query_params.get('dry_run', 'false')).lower() in ('1', 'true', 'yes')
        result = bulk_provision_accounts(
            upload,
            filename=getattr(upload, 'name', '') or '',
            actor=request.user,
            dry_run=dry_run,
        )
        if result['error_count'] > 0:
            code = status.HTTP_200_OK if dry_run else status.HTTP_400_BAD_REQUEST
        else:
            code = status.HTTP_200_OK if dry_run else status.HTTP_201_CREATED
        return Response(result, status=code)

    @action(detail=False, methods=['get'], url_path='bulk-provision/template')
    def bulk_provision_template(self, request):
        output = (request.query_params.get('output') or 'xlsx').strip().lower()
        data, content_type, filename = build_account_import_template_bytes(output=output)
        resp = HttpResponse(data, content_type=content_type)
        resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        return resp

    @action(detail=False, methods=['get'], url_path='audit-logs')
    def all_audit_logs(self, request):
        qs = AccountAuditLog.objects.all()
        action_filter = (request.query_params.get('action') or '').strip()
        if action_filter:
            qs = qs.filter(action=action_filter)
        search = (request.query_params.get('search') or '').strip()
        if search:
            qs = qs.filter(target_username__icontains=search) | qs.filter(summary__icontains=search) | qs.filter(actor_username__icontains=search)
        page = self.paginate_queryset(qs)
        if page is not None:
            return self.get_paginated_response(AccountAuditLogSerializer(page, many=True).data)
        return Response(AccountAuditLogSerializer(qs, many=True).data)

    @action(detail=True, methods=['get'], url_path='audit-logs')
    def user_audit_logs(self, request, pk=None):
        target = self.get_object()
        qs = AccountAuditLog.objects.filter(target_username=target.username)
        return Response(AccountAuditLogSerializer(qs, many=True).data)

    @action(detail=False, methods=['post'], url_path='students/provision')
    def provision_student(self, request):
        serializer = StudentProvisionSerializer(data=request.data, context={'request': request})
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
        result = bulk_provision_students_from_csv(upload, dry_run=dry_run, actor=request.user)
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
        cred = reset_user_password(target, actor=request.user)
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
        was_admin_locked = target.is_locked_by_admin
        prev_attempts = target.failed_login_attempts
        target.failed_login_attempts = 0
        target.locked_until = None
        target.is_locked_by_admin = False
        target.save(update_fields=['failed_login_attempts', 'locked_until', 'is_locked_by_admin'])
        record_account_audit(
            target_user=target,
            actor=request.user,
            action=AccountAuditLog.ACTION_UNLOCKED,
            source=AccountAuditLog.SOURCE_UI_API,
            summary=f'Unlocked account {target.username}.',
            changes={
                'is_locked_by_admin': {'from': was_admin_locked, 'to': False},
                'failed_login_attempts': {'from': prev_attempts, 'to': 0},
            },
        )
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
        lr = serializer.save(created_by=self.request.user)
        record_account_audit(
            target_user=lr.user,
            actor=self.request.user,
            action=AccountAuditLog.ACTION_ROLES_CHANGED,
            source=AccountAuditLog.SOURCE_UI_API,
            summary=f'Granted lab role {lr.lab.code}:{lr.role} to {lr.user.username}.',
            changes={'lab_role_added': {'from': None, 'to': f'{lr.lab.code}:{lr.role}'}},
        )

    def perform_destroy(self, instance):
        user = instance.user
        label = f'{instance.lab.code}:{instance.role}'
        instance.delete()
        record_account_audit(
            target_user=user,
            actor=self.request.user,
            action=AccountAuditLog.ACTION_ROLES_CHANGED,
            source=AccountAuditLog.SOURCE_UI_API,
            summary=f'Removed lab role {label} from {user.username}.',
            changes={'lab_role_removed': {'from': label, 'to': None}},
        )
