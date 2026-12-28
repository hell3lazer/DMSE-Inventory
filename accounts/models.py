from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from simple_history.models import HistoricalRecords


class User(AbstractUser):
    """Department user supporting additive global and per-lab roles."""

    student_or_staff_id = models.CharField(max_length=64, blank=True, default='', db_index=True)
    phone = models.CharField(max_length=32, blank=True, default='')
    department = models.CharField(max_length=128, blank=True, default='DMSE')
    must_change_password = models.BooleanField(default=False)

    # Department-wide roles (additive)
    is_student = models.BooleanField(default=False)
    is_chemist = models.BooleanField(default=False)
    is_academic_staff = models.BooleanField(default=False)
    is_sys_admin = models.BooleanField(default=False)

    # Lockout & security tracking
    failed_login_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    is_locked_by_admin = models.BooleanField(default=False)

    history = HistoricalRecords()

    class Meta:
        ordering = ['username']

    @property
    def effective_sys_admin(self) -> bool:
        return bool(self.is_superuser or self.is_sys_admin)

    def has_lab_role(self, role: str, lab_id: int) -> bool:
        if not lab_id:
            return False
        return self.lab_roles.filter(lab_id=lab_id, role=role).exists()

    def has_any_lab_role(self, roles: list[str] | tuple[str, ...], lab_id: int | None = None) -> bool:
        qs = self.lab_roles.filter(role__in=roles)
        if lab_id is not None:
            qs = qs.filter(lab_id=lab_id)
        return qs.exists()

    def managed_lab_ids(self, roles: list[str] | tuple[str, ...] | None = None) -> list[int]:
        qs = self.lab_roles.all()
        if roles:
            qs = qs.filter(role__in=roles)
        return list(qs.values_list('lab_id', flat=True).distinct())

    def is_any_technical_officer(self) -> bool:
        return self.lab_roles.filter(role=LabRole.ROLE_TECHNICAL_OFFICER).exists()

    def is_technical_officer_for(self, lab_id: int) -> bool:
        return self.has_lab_role(LabRole.ROLE_TECHNICAL_OFFICER, lab_id)

    def is_lab_attendant_for(self, lab_id: int) -> bool:
        return self.has_lab_role(LabRole.ROLE_LAB_ATTENDANT, lab_id)

    def can_review_lab(self, lab_id: int) -> bool:
        if self.effective_sys_admin or self.is_chemist:
            return True
        return self.has_any_lab_role(
            [LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT],
            lab_id=lab_id,
        )

    def can_adjust_lab(self, lab_id: int) -> bool:
        if self.effective_sys_admin or self.is_chemist:
            return True
        return self.is_technical_officer_for(lab_id)

    def can_manage_lab_locations(self, lab_id: int) -> bool:
        return self.effective_sys_admin or self.is_chemist or self.is_technical_officer_for(lab_id)

    def can_provision_students(self) -> bool:
        return self.effective_sys_admin or self.is_any_technical_officer()

    def can_submit_usage(self) -> bool:
        return bool(
            self.effective_sys_admin
            or self.is_student
            or self.is_chemist
            or self.lab_roles.exists()
        )

    def get_role_summary(self) -> dict:
        global_roles = []
        if self.effective_sys_admin:
            global_roles.append('sys_admin')
        if self.is_chemist:
            global_roles.append('chemist')
        if self.is_academic_staff:
            global_roles.append('academic_staff')
        if self.is_student:
            global_roles.append('student')
        lab_roles = [
            {
                'id': lr.id,
                'lab': lr.lab_id,
                'lab_code': lr.lab.code,
                'lab_name': lr.lab.name,
                'role': lr.role,
            }
            for lr in self.lab_roles.select_related('lab').all()
        ]
        return {
            'global_roles': global_roles,
            'lab_roles': lab_roles,
        }


class LabRole(models.Model):
    """Per-lab role assignment. A user may hold multiple LabRoles across labs."""

    ROLE_TECHNICAL_OFFICER = 'technical_officer'
    ROLE_LAB_ATTENDANT = 'lab_attendant'
    ROLE_CHOICES = [
        (ROLE_TECHNICAL_OFFICER, 'Technical Officer'),
        (ROLE_LAB_ATTENDANT, 'Lab Attendant'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='lab_roles',
    )
    lab = models.ForeignKey(
        'labs.Lab',
        on_delete=models.CASCADE,
        related_name='user_roles',
    )
    role = models.CharField(max_length=32, choices=ROLE_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='granted_lab_roles',
    )

    history = HistoricalRecords()

    class Meta:
        ordering = ['lab__code', 'role', 'user__username']
        constraints = [
            models.UniqueConstraint(fields=['user', 'lab', 'role'], name='unique_user_lab_role'),
        ]

    def __str__(self):
        return f'{self.user.username} -> {self.lab.code} ({self.role})'


class AccountAuditLog(models.Model):
    """Immutable audit log of account creation, edits, role/status changes, unlocks, and password resets."""

    ACTION_CREATED = 'created'
    ACTION_UPDATED = 'updated'
    ACTION_ROLES_CHANGED = 'roles_changed'
    ACTION_STATUS_CHANGED = 'status_changed'
    ACTION_UNLOCKED = 'unlocked'
    ACTION_PASSWORD_RESET = 'password_reset'
    ACTION_DELETED = 'deleted'
    ACTION_CHOICES = [
        (ACTION_CREATED, 'Created'),
        (ACTION_UPDATED, 'Updated'),
        (ACTION_ROLES_CHANGED, 'Roles Changed'),
        (ACTION_STATUS_CHANGED, 'Status Changed'),
        (ACTION_UNLOCKED, 'Unlocked'),
        (ACTION_PASSWORD_RESET, 'Password Reset'),
        (ACTION_DELETED, 'Deleted'),
    ]

    SOURCE_UI_API = 'ui_api'
    SOURCE_BULK_IMPORT = 'bulk_import'
    SOURCE_DATA_EXCHANGE = 'data_exchange'
    SOURCE_CHOICES = [
        (SOURCE_UI_API, 'UI / API'),
        (SOURCE_BULK_IMPORT, 'Bulk Import'),
        (SOURCE_DATA_EXCHANGE, 'Data Exchange'),
    ]

    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='account_audit_logs',
    )
    target_username = models.CharField(max_length=150, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='performed_account_audits',
    )
    actor_username = models.CharField(max_length=150, blank=True, default='system')
    action = models.CharField(max_length=32, choices=ACTION_CHOICES, db_index=True)
    source = models.CharField(max_length=32, choices=SOURCE_CHOICES, default=SOURCE_UI_API)
    summary = models.CharField(max_length=512)
    changes = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'[{self.action}] {self.target_username} by {self.actor_username}'
