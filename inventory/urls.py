from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .data_exchange_views import (
    DataExchangeEntitiesView,
    DataExchangeExportView,
    DataExchangeImportView,
    DataExchangeTemplateView,
)
from .maintenance import BulkDeleteView, DatabaseResetView
from .views import (
    ContainerViewSet,
    DuplicatesMergeView,
    DuplicatesView,
    InventoryExportView,
    InventoryImportTemplateView,
    InventoryImportView,
    ItemViewSet,
    LedgerEntryViewSet,
    StorageCompatibilityRuleViewSet,
    StorageGroupViewSet,
    SupplierViewSet,
)

router = DefaultRouter()
router.register(r'storage-groups', StorageGroupViewSet, basename='storage-group')
router.register(r'storage-rules', StorageCompatibilityRuleViewSet, basename='storage-rule')
router.register(r'suppliers', SupplierViewSet, basename='supplier')
router.register(r'items', ItemViewSet, basename='item')
router.register(r'containers', ContainerViewSet, basename='container')
router.register(r'ledger', LedgerEntryViewSet, basename='ledger')

urlpatterns = [
    path('inventory/import/template/', InventoryImportTemplateView.as_view(), name='inventory-import-template'),
    path('inventory/import/', InventoryImportView.as_view(), name='inventory-import'),
    path('inventory/export/', InventoryExportView.as_view(), name='inventory-export'),
    path('data-exchange/entities/', DataExchangeEntitiesView.as_view(), name='data-exchange-entities'),
    path('data-exchange/template/', DataExchangeTemplateView.as_view(), name='data-exchange-template'),
    path('data-exchange/import/', DataExchangeImportView.as_view(), name='data-exchange-import'),
    path('data-exchange/export/', DataExchangeExportView.as_view(), name='data-exchange-export'),
    path('duplicates/', DuplicatesView.as_view(), name='duplicates-list'),
    path('duplicates/merge/', DuplicatesMergeView.as_view(), name='duplicates-merge'),
    path('system/bulk-delete/', BulkDeleteView.as_view(), name='system-bulk-delete'),
    path('system/database-reset/', DatabaseResetView.as_view(), name='system-database-reset'),
    path('', include(router.urls)),
]
