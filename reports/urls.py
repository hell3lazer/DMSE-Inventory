from django.urls import path

from .views import InventoryExportView, OversightDashboardView, UsageExportView

urlpatterns = [
    path('reports/overview/', OversightDashboardView.as_view(), name='reports-overview'),
    path('reports/inventory-export/', InventoryExportView.as_view(), name='reports-inventory-export'),
    path('reports/usage-export/', UsageExportView.as_view(), name='reports-usage-export'),
]
