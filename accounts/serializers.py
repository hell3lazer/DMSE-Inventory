from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from labs.models import Lab
from .models import AccountAuditLog, LabRole
from .services import (
    generate_random_password,
    generate_unique_username,
    provision_student_account,
    record_account_audit,
    record_user_diff_audit,
    snapshot_user_state,
)

User = get_user_model()


def other_active_sys_admin_exists(exclude_user_id: int) -> bool:
    return User.objects.filter(
        is_active=True,
        is_locked_by_admin=False,
    ).filter(
        Q(is_sys_admin=True) | Q(is_superuser=True)
    ).exclude(pk=exclude_user_id).exists()


def _validate_lab_roles_input(items: list[dict] | None) -> list[tuple[Lab, str]]:
    if not items:
        return []
    valid_roles = {c[0] for c in LabRole.ROLE_CHOICES}
    resolved: list[tuple[Lab, str]] = []
    seen: set[tuple[int, str]] = set()
    for idx, entry in enumerate(items, start=1):
        lab_id = entry.get('lab')
        role = entry.get('role')
        if not lab_id or not role:
            raise serializers.ValidationError(f'Lab role entry #{idx} requires both "lab" and "role".')
        if role not in valid_roles:
            raise serializers.ValidationError(
                f'Invalid lab role "{role}". Allowed: {", ".join(sorted(valid_roles))}.'
            )
        lab = Lab.objects.filter(pk=lab_id).first()
        if not lab:
            raise serializers.ValidationError(f'Lab with id={lab_id} does not exist.')
        key = (lab.id, role)
        if key not in seen:
            seen.add(key)
            resolved.append((lab, role))
    return resolved


class LabRoleSerializer(serializers.ModelSerializer):
    lab_code = serializers.CharField(source='lab.code', read_only=True)
    lab_name = serializers.CharField(source='lab.name', read_only=True)

    class Meta:
        model = LabRole
        fields = ['id', 'user', 'lab', 'lab_code', 'lab_name', 'role', 'created_at']
        read_only_fields = ['id', 'created_at']


class AccountAuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccountAuditLog
        fields = [
            'id',
            'target_user',
            'target_username',
            'actor',
            'actor_username',
            'action',
            'source',
            'summary',
            'changes',
            'created_at',
        ]
        read_only_fields = fields


class UserProfileSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    roles = serializers.SerializerMethodField()
    is_locked = serializers.SerializerMethodField()
    is_guest = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'email',
            'first_name',
            'last_name',
            'full_name',
            'student_or_staff_id',
            'phone',
            'department',
            'must_change_password',
            'is_active',
            'is_locked',
            'is_locked_by_admin',
            'failed_login_attempts',
            'locked_until',
            'is_student',
            'is_chemist',
            'is_academic_staff',
            'is_sys_admin',
            'is_superuser',
            'is_guest',
            'roles',
            'date_joined',
            'last_login',
        ]
        read_only_fields = [
            'id',
            'date_joined',
            'last_login',
            'must_change_password',
            'failed_login_attempts',
            'locked_until',
            'is_locked',
            'is_superuser',
            'is_guest',
        ]

    def get_full_name(self, obj):
        return obj.get_full_name() or obj.username

    def get_roles(self, obj):
        return obj.get_role_summary()

    def get_is_locked(self, obj):
        now = timezone.now()
        return bool(obj.is_locked_by_admin or (obj.locked_until and obj.locked_until > now))

    def get_is_guest(self, obj):
        return False


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['username'] = user.username
        token['must_change_password'] = user.must_change_password
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data['user'] = UserProfileSerializer(self.user).data
        return data


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)

    def validate_old_password(self, value):
        user = self.context['request'].user
        if not user.check_password(value):
            raise serializers.ValidationError('Current password is incorrect.')
        return value

    def validate_new_password(self, value):
        user = self.context['request'].user
        validate_password(value, user=user)
        return value


class AdminUserCreateSerializer(serializers.ModelSerializer):
    username = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    full_name = serializers.CharField(max_length=150, write_only=True, required=False, allow_blank=True, default='')
    email = serializers.EmailField(required=True)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, default='')
    must_change_password = serializers.BooleanField(required=False, default=True)
    lab_roles_input = serializers.ListField(
        child=serializers.DictField(),
        write_only=True,
        required=False,
        default=list,
    )

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'full_name',
            'email',
            'first_name',
            'last_name',
            'student_or_staff_id',
            'phone',
            'department',
            'is_active',
            'must_change_password',
            'is_student',
            'is_chemist',
            'is_academic_staff',
            'is_sys_admin',
            'password',
            'lab_roles_input',
        ]
        read_only_fields = ['id']

    def validate_email(self, value):
        email = value.strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError('A user with this email already exists.')
        return email

    def validate_username(self, value):
        uname = value.strip()
        if uname and User.objects.filter(username__iexact=uname).exists():
            raise serializers.ValidationError('This username is already taken.')
        return uname

    def validate(self, attrs):
        resolved_lab_roles = _validate_lab_roles_input(attrs.get('lab_roles_input'))
        attrs['_resolved_lab_roles'] = resolved_lab_roles

        has_any_role = any([
            attrs.get('is_student', False),
            attrs.get('is_chemist', False),
            attrs.get('is_academic_staff', False),
            attrs.get('is_sys_admin', False),
            bool(resolved_lab_roles),
        ])
        if not has_any_role:
            raise serializers.ValidationError('Assign at least one global role or per-lab role.')

        full_name = (attrs.get('full_name') or '').strip()
        first_name = (attrs.get('first_name') or '').strip()
        last_name = (attrs.get('last_name') or '').strip()
        if full_name and not first_name and not last_name:
            parts = full_name.split(None, 1)
            attrs['first_name'] = parts[0]
            attrs['last_name'] = parts[1] if len(parts) > 1 else ''
        elif not first_name and not last_name and not full_name:
            raise serializers.ValidationError({'full_name': 'Provide full_name or first_name / last_name.'})
        return attrs

    def create(self, validated_data):
        lab_pairs = validated_data.pop('_resolved_lab_roles', [])
        validated_data.pop('lab_roles_input', None)
        full_name = validated_data.pop('full_name', '')
        raw_password = validated_data.pop('password', '') or ''
        must_change = validated_data.pop('must_change_password', True)

        generated = False
        if not raw_password:
            raw_password = generate_random_password()
            must_change = True
            generated = True

        resolved_username = validated_data.get('username') or generate_unique_username(
            email=validated_data.get('email', ''),
            student_id=validated_data.get('student_or_staff_id', ''),
            full_name=full_name or f"{validated_data.get('first_name', '')} {validated_data.get('last_name', '')}".strip(),
        )
        validated_data['username'] = resolved_username
        if not validated_data.get('department'):
            validated_data['department'] = 'DMSE'

        request = self.context.get('request')
        creator = request.user if request and request.user.is_authenticated else None

        with transaction.atomic():
            user = User(**validated_data)
            user.must_change_password = must_change
            validate_password(raw_password, user=user)
            user.set_password(raw_password)
            user.save()

            for lab, role_code in lab_pairs:
                LabRole.objects.get_or_create(
                    user=user,
                    lab=lab,
                    role=role_code,
                    defaults={'created_by': creator},
                )

            state = snapshot_user_state(user)
            record_account_audit(
                target_user=user,
                actor=creator,
                action=AccountAuditLog.ACTION_CREATED,
                source=AccountAuditLog.SOURCE_UI_API,
                summary=f'Created account {user.username}.',
                changes={
                    'email': {'from': None, 'to': state['email']},
                    'is_active': {'from': None, 'to': state['is_active']},
                    'global_roles': {
                        'from': None,
                        'to': [k for k in ('is_sys_admin', 'is_chemist', 'is_academic_staff', 'is_student') if state[k]],
                    },
                    'lab_roles': {'from': None, 'to': state['lab_roles']},
                },
            )

        self._temporary_password = raw_password if generated else None
        return user


class AdminUserUpdateSerializer(serializers.ModelSerializer):
    lab_roles_input = serializers.ListField(
        child=serializers.DictField(),
        write_only=True,
        required=False,
    )

    class Meta:
        model = User
        fields = [
            'username',
            'email',
            'first_name',
            'last_name',
            'student_or_staff_id',
            'phone',
            'department',
            'is_active',
            'is_locked_by_admin',
            'must_change_password',
            'is_student',
            'is_chemist',
            'is_academic_staff',
            'is_sys_admin',
            'lab_roles_input',
        ]

    def validate_email(self, value):
        email = value.strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError('A user with this email already exists.')
        return email

    def validate_username(self, value):
        uname = value.strip()
        if not uname:
            raise serializers.ValidationError('Username cannot be blank.')
        if User.objects.filter(username__iexact=uname).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError('This username is already taken.')
        return uname

    def validate(self, attrs):
        instance: User = self.instance
        request = self.context.get('request')
        actor = request.user if request and request.user.is_authenticated else None

        lab_roles_provided = 'lab_roles_input' in attrs
        if lab_roles_provided:
            resolved_lab_roles = _validate_lab_roles_input(attrs.get('lab_roles_input'))
            attrs['_resolved_lab_roles'] = resolved_lab_roles
            resulting_has_lab_role = bool(resolved_lab_roles)
        else:
            resulting_has_lab_role = instance.lab_roles.exists()

        new_is_active = attrs.get('is_active', instance.is_active)
        new_is_locked = attrs.get('is_locked_by_admin', instance.is_locked_by_admin)
        new_is_student = attrs.get('is_student', instance.is_student)
        new_is_chemist = attrs.get('is_chemist', instance.is_chemist)
        new_is_academic = attrs.get('is_academic_staff', instance.is_academic_staff)
        new_is_sys_admin = attrs.get('is_sys_admin', instance.is_sys_admin)
        new_effective_admin = bool(instance.is_superuser or new_is_sys_admin)

        if new_is_active and not (new_is_student or new_is_chemist or new_is_academic or new_effective_admin or resulting_has_lab_role):
            raise serializers.ValidationError('Active accounts must have at least one global or per-lab role.')

        # Guardrail 1: Self-protection
        if actor and actor.pk == instance.pk:
            if not new_is_active:
                raise serializers.ValidationError({'is_active': 'You cannot deactivate your own account.'})
            if new_is_locked:
                raise serializers.ValidationError({'is_locked_by_admin': 'You cannot lock your own account.'})
            if not new_effective_admin:
                raise serializers.ValidationError({'is_sys_admin': 'You cannot remove your own System Administrator role.'})

        # Guardrail 2: Last active unlocked SysAdmin protection
        was_active_admin = bool(instance.effective_sys_admin and instance.is_active and not instance.is_locked_by_admin)
        will_be_active_admin = bool(new_effective_admin and new_is_active and not new_is_locked)
        if was_active_admin and not will_be_active_admin:
            if not other_active_sys_admin_exists(instance.pk):
                raise serializers.ValidationError(
                    'Cannot deactivate, lock, or demote the last active System Administrator.'
                )

        return attrs

    def update(self, instance: User, validated_data):
        lab_roles_provided = 'lab_roles_input' in validated_data
        lab_pairs = validated_data.pop('_resolved_lab_roles', None)
        validated_data.pop('lab_roles_input', None)

        request = self.context.get('request')
        actor = request.user if request and request.user.is_authenticated else None

        before = snapshot_user_state(instance)
        was_locked_by_admin = instance.is_locked_by_admin

        with transaction.atomic():
            for attr, val in validated_data.items():
                setattr(instance, attr, val)
            if was_locked_by_admin and not instance.is_locked_by_admin:
                instance.failed_login_attempts = 0
                instance.locked_until = None
            instance.save()

            if lab_roles_provided and lab_pairs is not None:
                desired_keys = {(lab.id, role_code) for lab, role_code in lab_pairs}
                for existing_lr in list(instance.lab_roles.all()):
                    if (existing_lr.lab_id, existing_lr.role) not in desired_keys:
                        existing_lr.delete()
                for lab, role_code in lab_pairs:
                    LabRole.objects.get_or_create(
                        user=instance,
                        lab=lab,
                        role=role_code,
                        defaults={'created_by': actor},
                    )

            after = snapshot_user_state(instance)
            record_user_diff_audit(
                target_user=instance,
                before=before,
                after=after,
                actor=actor,
                source=AccountAuditLog.SOURCE_UI_API,
            )

        return instance


class StudentProvisionSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    student_or_staff_id = serializers.CharField(max_length=64, required=False, allow_blank=True, default='')
    username = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    department = serializers.CharField(max_length=128, required=False, allow_blank=True, default='DMSE')

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value.strip()).exists():
            raise serializers.ValidationError('A user with this email already exists.')
        return value.strip().lower()

    def validate_username(self, value):
        v = value.strip()
        if not v:
            return ''
        request = self.context.get('request')
        actor = getattr(request, 'user', None)
        if actor and actor.is_authenticated and not actor.effective_sys_admin:
            raise serializers.ValidationError('Only System Administrators can manually override usernames.')
        if User.objects.filter(username__iexact=v).exists():
            raise serializers.ValidationError('This username is already taken.')
        return v

    def create(self, validated_data):
        request = self.context.get('request')
        actor = request.user if request and request.user.is_authenticated else None
        return provision_student_account(actor=actor, **validated_data)
