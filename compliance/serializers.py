from rest_framework import serializers

from inventory.models import Container
from .models import Notification, StockTake, StockTakeLine


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = [
            'id',
            'category',
            'severity',
            'title',
            'message',
            'link_path',
            'is_read',
            'read_at',
            'created_at',
        ]
        read_only_fields = fields


class StockTakeLineSerializer(serializers.ModelSerializer):
    container_code = serializers.CharField(source='container.container_code', read_only=True)
    item_name = serializers.CharField(source='container.item.name', read_only=True)

    class Meta:
        model = StockTakeLine
        fields = [
            'id',
            'container',
            'container_code',
            'item_name',
            'system_quantity',
            'counted_quantity',
            'unit',
            'note',
        ]
        read_only_fields = ['id', 'system_quantity', 'unit']


class StockTakeSerializer(serializers.ModelSerializer):
    lab_code = serializers.CharField(source='lab.code', read_only=True)
    lines = StockTakeLineSerializer(many=True, read_only=True)

    class Meta:
        model = StockTake
        fields = [
            'id',
            'lab',
            'lab_code',
            'started_by',
            'signed_off_by',
            'status',
            'notes',
            'started_at',
            'signed_off_at',
            'lines',
        ]
        read_only_fields = ['id', 'started_by', 'signed_off_by', 'status', 'started_at', 'signed_off_at']
