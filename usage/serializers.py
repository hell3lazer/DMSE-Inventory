from decimal import Decimal
import uuid

from rest_framework import serializers

from inventory.models import Container
from labs.models import Lab
from .models import ContainerCheckout, UsageLog


class UsageLogSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    user_full_name = serializers.SerializerMethodField()
    container_code = serializers.CharField(source='container.container_code', read_only=True)
    item_name = serializers.CharField(source='container.item.name', read_only=True)
    lab = serializers.IntegerField(source='container.lab_id', read_only=True)
    lab_code = serializers.CharField(source='container.lab.code', read_only=True)
    container_unit = serializers.CharField(source='container.unit', read_only=True)
    chemist_confirmed_by_username = serializers.CharField(
        source='chemist_confirmed_by.username',
        read_only=True,
        default=None,
    )
    reviewed_by_username = serializers.CharField(
        source='reviewed_by.username',
        read_only=True,
        default=None,
    )

    class Meta:
        model = UsageLog
        fields = [
            'id',
            'user',
            'username',
            'user_full_name',
            'container',
            'container_code',
            'item_name',
            'lab',
            'lab_code',
            'amount_entered',
            'unit_entered',
            'amount_container_unit',
            'corrected_amount_container_unit',
            'container_unit',
            'purpose',
            'notes',
            'client_uuid',
            'status',
            'is_controlled_snapshot',
            'warning_flags',
            'chemist_confirmed_by',
            'chemist_confirmed_by_username',
            'chemist_confirmed_at',
            'chemist_note',
            'reviewed_by',
            'reviewed_by_username',
            'reviewed_at',
            'review_note',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    def get_user_full_name(self, obj):
        return obj.user.get_full_name() or obj.user.username


class UsageLogCreateSerializer(serializers.Serializer):
    container = serializers.PrimaryKeyRelatedField(queryset=Container.objects.all())
    amount = serializers.DecimalField(max_digits=14, decimal_places=4, min_value=Decimal('0.0001'))
    unit = serializers.CharField(max_length=16)
    purpose = serializers.CharField(max_length=255)
    notes = serializers.CharField(required=False, allow_blank=True, default='')
    client_uuid = serializers.UUIDField(required=False, default=uuid.uuid4)


class UsageLogReviewSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=['verify', 'correct', 'reject'])
    corrected_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=4,
        required=False,
        allow_null=True,
    )
    corrected_unit = serializers.CharField(max_length=16, required=False, allow_blank=True, default='')
    note = serializers.CharField(required=False, allow_blank=True, default='')


class ContainerCheckoutSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    user_full_name = serializers.SerializerMethodField()
    container_code = serializers.CharField(source='container.container_code', read_only=True)
    qr_token = serializers.CharField(source='container.qr_token', read_only=True)
    item_name = serializers.CharField(source='container.item.name', read_only=True)
    home_lab = serializers.IntegerField(source='container.lab_id', read_only=True)
    home_lab_code = serializers.CharField(source='container.lab.code', read_only=True)
    destination_lab_code = serializers.CharField(source='destination_lab.code', read_only=True, default=None)
    container_unit = serializers.CharField(source='container.unit', read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)

    class Meta:
        model = ContainerCheckout
        fields = [
            'id',
            'container',
            'container_code',
            'qr_token',
            'item_name',
            'home_lab',
            'home_lab_code',
            'container_unit',
            'user',
            'username',
            'user_full_name',
            'client_uuid',
            'removal_scope',
            'destination_lab',
            'destination_lab_code',
            'destination_room',
            'keeping_spot',
            'supervisor_name',
            'purpose',
            'expected_return_at',
            'status',
            'is_controlled_snapshot',
            'is_overdue',
            'upfront_usage_log',
            'return_usage_log',
            'checked_out_at',
            'returned_at',
            'returned_by',
            'return_notes',
            'chemist_confirmed_by',
            'chemist_confirmed_at',
            'chemist_note',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    def get_user_full_name(self, obj):
        return obj.user.get_full_name() or obj.user.username


class ContainerCheckoutCreateSerializer(serializers.Serializer):
    container = serializers.PrimaryKeyRelatedField(queryset=Container.objects.all())
    removal_scope = serializers.ChoiceField(choices=ContainerCheckout.SCOPE_CHOICES)
    destination_lab = serializers.PrimaryKeyRelatedField(queryset=Lab.objects.all(), required=False, allow_null=True)
    destination_room = serializers.CharField(max_length=160)
    keeping_spot = serializers.CharField(max_length=160)
    supervisor_name = serializers.CharField(max_length=160, required=False, allow_blank=True, default='')
    purpose = serializers.CharField(max_length=255)
    expected_return_at = serializers.DateTimeField()
    upfront_amount = serializers.DecimalField(max_digits=14, decimal_places=4, required=False, allow_null=True)
    upfront_unit = serializers.CharField(max_length=16, required=False, allow_blank=True, default='')
    client_uuid = serializers.UUIDField(required=False, default=uuid.uuid4)


class ContainerReturnSerializer(serializers.Serializer):
    consumed_amount = serializers.DecimalField(max_digits=14, decimal_places=4, required=False, allow_null=True)
    consumed_unit = serializers.CharField(max_length=16, required=False, allow_blank=True, default='')
    return_notes = serializers.CharField(required=False, allow_blank=True, default='')
