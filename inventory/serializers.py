from decimal import Decimal
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from .labels import build_qr_url
from .models import (
    ChemicalProfile,
    Container,
    Item,
    LedgerEntry,
    StorageCompatibilityRule,
    StorageGroup,
    Supplier,
)
from .services import check_storage_compatibility, receive_container


class StorageGroupSerializer(serializers.ModelSerializer):
    class Meta:
        model = StorageGroup
        fields = ['id', 'code', 'name', 'description']


class StorageCompatibilityRuleSerializer(serializers.ModelSerializer):
    storage_group_code = serializers.CharField(source='storage_group.code', read_only=True)
    storage_group_name = serializers.CharField(source='storage_group.name', read_only=True)
    cabinet_type_code = serializers.CharField(source='cabinet_type.code', read_only=True)
    cabinet_type_name = serializers.CharField(source='cabinet_type.name', read_only=True)

    class Meta:
        model = StorageCompatibilityRule
        fields = [
            'id',
            'storage_group',
            'storage_group_code',
            'storage_group_name',
            'cabinet_type',
            'cabinet_type_code',
            'cabinet_type_name',
            'rule_mode',
            'note',
        ]


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = ['id', 'code', 'name', 'contact_name', 'email', 'phone', 'catalog_url', 'notes', 'is_active']


class ChemicalProfileSerializer(serializers.ModelSerializer):
    storage_group_name = serializers.CharField(source='storage_group.name', read_only=True)
    storage_group_code = serializers.CharField(source='storage_group.code', read_only=True)

    class Meta:
        model = ChemicalProfile
        fields = [
            'cas_number',
            'formula',
            'molecular_weight',
            'physical_state',
            'density_g_per_ml',
            'hazard_level',
            'ghs_pictograms',
            'signal_word',
            'h_statements',
            'p_statements',
            'safety_notes',
            'storage_group',
            'storage_group_code',
            'storage_group_name',
            'is_controlled',
            'regulation_category',
            'sds_file',
            'sds_url',
            'sds_revision_date',
        ]


class ItemSerializer(serializers.ModelSerializer):
    sku = serializers.CharField(max_length=64, required=False, allow_blank=True, default='')
    chemical_profile = ChemicalProfileSerializer(required=False)

    class Meta:
        model = Item
        fields = [
            'id',
            'sku',
            'name',
            'item_type',
            'category',
            'default_unit',
            'reorder_level',
            'description',
            'is_active',
            'chemical_profile',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_sku(self, value):
        v = (value or '').strip()
        if not v:
            return ''
        qs = Item.objects.filter(sku__iexact=v)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError(f'SKU "{v}" is already in use.')
        return v

    @transaction.atomic
    def create(self, validated_data):
        profile_data = validated_data.pop('chemical_profile', None)
        item = Item.objects.create(**validated_data)
        if item.item_type == Item.TYPE_CHEMICAL or profile_data is not None:
            ChemicalProfile.objects.create(item=item, **(profile_data or {}))
        return item

    @transaction.atomic
    def update(self, instance, validated_data):
        profile_data = validated_data.pop('chemical_profile', None)
        # Preserve existing SKU when omitted or blank during edit
        if 'sku' in validated_data and not validated_data['sku']:
            validated_data.pop('sku')
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        if profile_data is not None:
            profile, _ = ChemicalProfile.objects.get_or_create(item=instance)
            for attr, val in profile_data.items():
                setattr(profile, attr, val)
            profile.save()
        return instance


class ContainerSerializer(serializers.ModelSerializer):
    item_name = serializers.CharField(source='item.name', read_only=True)
    item_type = serializers.CharField(source='item.item_type', read_only=True)
    item_sku = serializers.CharField(source='item.sku', read_only=True)
    lab_code = serializers.CharField(source='lab.code', read_only=True)
    lab_name = serializers.CharField(source='lab.name', read_only=True)
    location_name = serializers.CharField(source='location.name', read_only=True)
    location_code = serializers.CharField(source='location.code', read_only=True)
    supplier_name = serializers.CharField(source='supplier.name', read_only=True)
    chemical_profile = ChemicalProfileSerializer(source='item.chemical_profile', read_only=True)
    qr_url = serializers.SerializerMethodField()
    is_expired = serializers.BooleanField(read_only=True)
    active_checkout = serializers.SerializerMethodField()

    class Meta:
        model = Container
        fields = [
            'id',
            'container_code',
            'qr_token',
            'qr_url',
            'custom_qr_url',
            'item',
            'item_name',
            'item_type',
            'item_sku',
            'chemical_profile',
            'lab',
            'lab_code',
            'lab_name',
            'location',
            'location_code',
            'location_name',
            'supplier',
            'supplier_name',
            'lot_number',
            'catalog_number',
            'initial_quantity',
            'current_quantity',
            'unit',
            'received_date',
            'opened_date',
            'expiry_date',
            'is_expired',
            'status',
            'active_checkout',
            'notes',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'container_code',
            'qr_token',
            'current_quantity',
            'created_at',
            'updated_at',
        ]

    def get_qr_url(self, obj):
        return build_qr_url(obj, request=self.context.get('request'))

    def get_active_checkout(self, obj):
        checkout = (
            obj.checkouts.filter(status='checked_out')
            .select_related('user', 'destination_lab')
            .order_by('-checked_out_at', '-id')
            .first()
        )
        if not checkout:
            return None
        request = self.context.get('request')
        is_guest = bool(request and getattr(request.user, 'is_guest', False))
        return {
            'id': checkout.id,
            'user': None if is_guest else checkout.user_id,
            'username': 'redacted' if is_guest else checkout.user.username,
            'user_full_name': 'Lab User' if is_guest else (checkout.user.get_full_name() or checkout.user.username),
            'removal_scope': checkout.removal_scope,
            'destination_lab': checkout.destination_lab_id,
            'destination_lab_code': checkout.destination_lab.code if checkout.destination_lab else None,
            'destination_room': checkout.destination_room,
            'keeping_spot': checkout.keeping_spot,
            'supervisor_name': '' if is_guest else checkout.supervisor_name,
            'purpose': '' if is_guest else checkout.purpose,
            'expected_return_at': checkout.expected_return_at.isoformat() if checkout.expected_return_at else None,
            'checked_out_at': checkout.checked_out_at.isoformat() if checkout.checked_out_at else None,
            'is_overdue': checkout.is_overdue,
        }


class ContainerUpdateSerializer(serializers.ModelSerializer):
    """Editable container metadata while preserving container_code and QR binding."""

    class Meta:
        model = Container
        fields = [
            'location',
            'supplier',
            'lot_number',
            'catalog_number',
            'received_date',
            'opened_date',
            'expiry_date',
            'status',
            'custom_qr_url',
            'notes',
        ]

    def validate(self, attrs):
        instance: Container = self.instance
        new_loc = attrs.get('location', instance.location)
        if new_loc and new_loc.lab_id != instance.lab_id:
            raise serializers.ValidationError({'location': 'Location must belong to the container\'s lab. Use Transfer to move between labs.'})
        if new_loc:
            try:
                compat = check_storage_compatibility(instance.item, new_loc)
                self._storage_warning = compat.get('warning')
            except DjangoValidationError as exc:
                raise serializers.ValidationError({'location': exc.messages if hasattr(exc, 'messages') else str(exc)})
        return attrs


class ContainerReceiveSerializer(serializers.Serializer):
    item = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all())
    lab = serializers.PrimaryKeyRelatedField(queryset=Container._meta.get_field('lab').related_model.objects.all())
    location = serializers.PrimaryKeyRelatedField(
        queryset=Container._meta.get_field('location').related_model.objects.all(),
        required=False,
        allow_null=True,
    )
    supplier = serializers.PrimaryKeyRelatedField(
        queryset=Supplier.objects.all(),
        required=False,
        allow_null=True,
    )
    container_code = serializers.CharField(max_length=40, required=False, allow_blank=True, default='')
    custom_qr_url = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')
    lot_number = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    catalog_number = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    initial_quantity = serializers.DecimalField(max_digits=14, decimal_places=4, min_value=Decimal('0.0001'))
    unit = serializers.CharField(max_length=16)
    received_date = serializers.DateField(required=False)
    expiry_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default='')

    def validate_container_code(self, value):
        v = (value or '').strip()
        if v and Container.objects.filter(container_code__iexact=v).exists():
            raise serializers.ValidationError(f'Container code "{v}" is already in use.')
        return v

    def create(self, validated_data):
        actor = self.context['request'].user
        location = validated_data.pop('location', None)
        try:
            container, warning = receive_container(actor=actor, location=location, **validated_data)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        self._storage_warning = warning
        return container


class LedgerEntrySerializer(serializers.ModelSerializer):
    container_code = serializers.CharField(source='container.container_code', read_only=True)
    item_name = serializers.CharField(source='container.item.name', read_only=True)
    lab_code = serializers.CharField(source='container.lab.code', read_only=True)
    actor_username = serializers.CharField(source='actor.username', read_only=True)

    class Meta:
        model = LedgerEntry
        fields = [
            'id',
            'container',
            'container_code',
            'item_name',
            'lab_code',
            'entry_type',
            'delta_quantity',
            'before_quantity',
            'after_quantity',
            'unit',
            'actor',
            'actor_username',
            'source_reference',
            'note',
            'created_at',
        ]
