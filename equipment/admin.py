from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import CheckoutRecord, EquipmentAsset


@admin.register(EquipmentAsset)
class EquipmentAssetAdmin(SimpleHistoryAdmin):
    list_display = ('asset_tag', 'item', 'lab', 'status', 'calibration_due_date')
    list_filter = ('lab', 'status')


@admin.register(CheckoutRecord)
class CheckoutRecordAdmin(SimpleHistoryAdmin):
    list_display = ('asset', 'borrower', 'status', 'checked_out_at', 'returned_at')
    list_filter = ('status', 'asset__lab')
