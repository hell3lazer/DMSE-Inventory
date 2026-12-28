from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Notification, StockTake, StockTakeLine


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'recipient', 'category', 'severity', 'title', 'is_read')
    list_filter = ('category', 'severity', 'is_read')


@admin.register(StockTake)
class StockTakeAdmin(SimpleHistoryAdmin):
    list_display = ('id', 'lab', 'status', 'started_by', 'signed_off_by', 'started_at', 'signed_off_at')
    list_filter = ('lab', 'status')


@admin.register(StockTakeLine)
class StockTakeLineAdmin(admin.ModelAdmin):
    list_display = ('stock_take', 'container', 'system_quantity', 'counted_quantity', 'unit')
