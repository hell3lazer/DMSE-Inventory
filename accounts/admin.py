from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from simple_history.admin import SimpleHistoryAdmin

from .models import LabRole, User


@admin.register(User)
class UserAdmin(BaseUserAdmin, SimpleHistoryAdmin):
    list_display = (
        'username',
        'email',
        'student_or_staff_id',
        'is_student',
        'is_chemist',
        'is_academic_staff',
        'is_sys_admin',
        'must_change_password',
        'failed_login_attempts',
        'locked_until',
        'is_locked_by_admin',
        'is_active',
    )
    fieldsets = BaseUserAdmin.fieldsets + (
        (
            'DMSE Roles & Profile',
            {
                'fields': (
                    'student_or_staff_id',
                    'phone',
                    'department',
                    'must_change_password',
                    'is_student',
                    'is_chemist',
                    'is_academic_staff',
                    'is_sys_admin',
                    'failed_login_attempts',
                    'locked_until',
                    'is_locked_by_admin',
                )
            },
        ),
    )


@admin.register(LabRole)
class LabRoleAdmin(SimpleHistoryAdmin):
    list_display = ('user', 'lab', 'role', 'created_at', 'created_by')
    list_filter = ('role', 'lab')
