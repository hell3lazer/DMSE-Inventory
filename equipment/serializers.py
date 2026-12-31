from rest_framework import serializers

from .models import CheckoutRecord, EquipmentAsset


class EquipmentAssetSerializer(serializers.ModelSerializer):
    asset_tag = serializers.CharField(max_length=64, required=False, allow_blank=True, default='')
    item_name = serializers.CharField(source='item.name', read_only=True)
    item_type = serializers.CharField(source='item.item_type', read_only=True)
    lab_code = serializers.CharField(source='lab.code', read_only=True)
    location_name = serializers.CharField(source='location.name', read_only=True)

    class Meta:
        model = EquipmentAsset
        fields = [
            'id',
            'item',
            'item_name',
            'item_type',
            'asset_tag',
            'serial_number',
            'lab',
            'lab_code',
            'location',
            'location_name',
            'status',
            'last_calibrated_date',
            'calibration_due_date',
            'maintenance_notes',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_asset_tag(self, value):
        v = (value or '').strip()
        if not v:
            return ''
        if self.instance and v == self.instance.asset_tag:
            return v
        req = self.context.get('request')
        user = getattr(req, 'user', None)
        if not (user and user.is_authenticated and user.effective_sys_admin):
            raise serializers.ValidationError('Only System Administrators can manually set equipment asset tags.')
        qs = EquipmentAsset.objects.filter(asset_tag__iexact=v)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(f'Asset tag "{v}" already exists.')
        return v


class CheckoutRecordSerializer(serializers.ModelSerializer):
    asset_tag = serializers.CharField(source='asset.asset_tag', read_only=True)
    item_name = serializers.CharField(source='asset.item.name', read_only=True)
    lab_code = serializers.CharField(source='asset.lab.code', read_only=True)
    borrower_username = serializers.CharField(source='borrower.username', read_only=True)

    class Meta:
        model = CheckoutRecord
        fields = [
            'id',
            'asset',
            'asset_tag',
            'item_name',
            'lab_code',
            'borrower',
            'borrower_username',
            'issued_by',
            'returned_to',
            'purpose',
            'expected_return_date',
            'status',
            'checked_out_at',
            'returned_at',
            'condition_on_return',
            'notes',
            'created_at',
        ]
        read_only_fields = ['id', 'borrower', 'issued_by', 'returned_to', 'status', 'checked_out_at', 'returned_at', 'created_at']
