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


class CabinetTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = CabinetType
        fields = ['id', 'code', 'name', 'description', 'is_active', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']


class LocationSerializer(serializers.ModelSerializer):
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
            'room',
            'cabinet',
            'shelf',
            'notes',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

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
