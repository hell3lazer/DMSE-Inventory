from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import (
    ChemicalProfile,
    Container,
    Item,
    LedgerEntry,
    StorageCompatibilityRule,
    StorageGroup,
    Supplier,
)


@admin.register(StorageGroup)
class StorageGroupAdmin(SimpleHistoryAdmin):
    list_display = ('code', 'name')


@admin.register(StorageCompatibilityRule)
class StorageCompatibilityRuleAdmin(SimpleHistoryAdmin):
    list_display = ('storage_group', 'cabinet_type', 'rule_mode')


@admin.register(Supplier)
class SupplierAdmin(SimpleHistoryAdmin):
    list_display = ('code', 'name', 'email', 'is_active')


@admin.register(Item)
class ItemAdmin(SimpleHistoryAdmin):
    list_display = ('sku', 'name', 'item_type', 'category', 'default_unit', 'reorder_level', 'is_active')
    list_filter = ('item_type', 'category', 'is_active')
    search_fields = ('sku', 'name')


@admin.register(ChemicalProfile)
class ChemicalProfileAdmin(SimpleHistoryAdmin):
    list_display = ('item', 'cas_number', 'hazard_level', 'is_controlled', 'storage_group', 'sds_revision_date')
    list_filter = ('hazard_level', 'is_controlled', 'storage_group')
    search_fields = ('item__name', 'cas_number', 'formula')


@admin.register(Container)
class ContainerAdmin(SimpleHistoryAdmin):
    list_display = ('container_code', 'item', 'lab', 'location', 'current_quantity', 'unit', 'status', 'expiry_date')
    list_filter = ('lab', 'status', 'item__item_type')
    search_fields = ('container_code', 'qr_token', 'item__name', 'lot_number')


@admin.register(LedgerEntry)
class LedgerEntryAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'container', 'entry_type', 'delta_quantity', 'before_quantity', 'after_quantity', 'actor')
    list_filter = ('entry_type', 'container__lab')
    readonly_fields = [f.name for f in LedgerEntry._meta.fields]
