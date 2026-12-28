from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from labs.models import Lab
from .models import LabRole
from .services import generate_random_password, provision_student_account

User = get_user_model()


class LabRoleSerializer(serializers.ModelSerializer):
    lab_code = serializers.CharField(source='lab.code', read_only=True)
    lab_name = serializers.CharField(source='lab.name', read_only=True)

    class Meta:
        model = LabRole
        fields = ['id', 'user', 'lab', 'lab_code', 'lab_name', 'role', 'created_at']
        read_only_fields = ['id', 'created_at']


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
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    lab_roles_input = serializers.ListField(
        child=serializers.DictField(),
        write_only=True,
        required=False,
    )

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'email',
            'first_name',
            'last_name',
            'student_or_staff_id',
            'phone',
            'department',
            'is_active',
            'is_student',
            'is_chemist',
            'is_academic_staff',
            'is_sys_admin',
            'password',
            'lab_roles_input',
        ]
        read_only_fields = ['id']

    def create(self, validated_data):
        lab_roles_data = validated_data.pop('lab_roles_input', [])
        raw_password = validated_data.pop('password', '')
        generated = False
        if not raw_password:
            raw_password = generate_random_password()
            generated = True

        user = User(**validated_data)
        user.must_change_password = True
        validate_password(raw_password, user=user)
        user.set_password(raw_password)
        user.save()

        request = self.context.get('request')
        creator = request.user if request and request.user.is_authenticated else None
        for item in lab_roles_data:
            lab_id = item.get('lab')
            role = item.get('role')
            if lab_id and role:
                LabRole.objects.get_or_create(
                    user=user,
                    lab_id=lab_id,
                    role=role,
                    defaults={'created_by': creator},
                )

        self._temporary_password = raw_password if generated else None
        return user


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
        if v and User.objects.filter(username=v).exists():
            raise serializers.ValidationError('This username is already taken.')
        return v

    def create(self, validated_data):
        return provision_student_account(**validated_data)
