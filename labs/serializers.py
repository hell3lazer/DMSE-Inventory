from rest_framework import serializers

from .models import CabinetType, Lab, Location


class LabSerializer(serializers.ModelSerializer):
    location_count = serializers.IntegerField(source='locations.count', read_only=True)

    class Meta:
        model = Lab
        fields = [
            'id',
            'code',
            'name',
            'building',
            'floor',
            'room',
            'description',
            'incharge_name',
            'incharge_email',
            'incharge_phone',
            'is_active',
            'location_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'location_count']


def _is_sys_admin(serializer) -> bool:
    req = serializer.context.get('request')
    user = getattr(req, 'user', None)
    return bool(user and user.is_authenticated and user.effective_sys_admin)


class CabinetTypeSerializer(serializers.ModelSerializer):
    code = serializers.CharField(max_length=32, required=False, allow_blank=True, default='')

    class Meta:
        model = CabinetType
        fields = ['id', 'code', 'name', 'description', 'is_active', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_code(self, value):
        v = (value or '').strip()
        if not v:
            return ''
        if self.instance and v == self.instance.code:
            return v
        if not _is_sys_admin(self):
            raise serializers.ValidationError('Only System Administrators can manually set cabinet type codes.')
        qs = CabinetType.objects.filter(code__iexact=v)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(f'Cabinet type code "{v}" already exists.')
        return v


class LocationSerializer(serializers.ModelSerializer):
    code = serializers.CharField(max_length=64, required=False, allow_blank=True, default='')
    lab_code = serializers.CharField(source='lab.code', read_only=True)
    lab_name = serializers.CharField(source='lab.name', read_only=True)
    cabinet_type_name = serializers.CharField(source='cabinet_type.name', read_only=True)
    cabinet_type_code = serializers.CharField(source='cabinet_type.code', read_only=True)

    class Meta:
        model = Location
        fields = [
            'id',
            'lab',
            'lab_code',
            'lab_name',
            'cabinet_type',
            'cabinet_type_code',
            'cabinet_type_name',
            'code',
            'name',
            'cabinet',
            'row',
            'column',
            'notes',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_code(self, value):
        v = (value or '').strip()
        if not v:
            return ''
        if self.instance and v == self.instance.code:
            return v
        if not _is_sys_admin(self):
            raise serializers.ValidationError('Only System Administrators can manually set location codes.')
        return v

    def validate(self, attrs):
        if self.instance and 'lab' in attrs and attrs['lab'].id != self.instance.lab_id:
            c_count = self.instance.containers.count()
            eq_count = self.instance.equipment_assets.count()
            if c_count or eq_count:
                raise serializers.ValidationError({
                    'lab': (
                        f'Cannot move location "{self.instance.code}" to another lab while '
                        f'{c_count} container(s) and {eq_count} equipment asset(s) are assigned to it. '
                        'Transfer those items first.'
                    )
                })
        return attrs
