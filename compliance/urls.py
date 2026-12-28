from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    ComplianceAlertsSummaryView,
    ControlledRegisterView,
    NotificationViewSet,
    StockTakeViewSet,
)

router = DefaultRouter()
router.register(r'notifications', NotificationViewSet, basename='notification')
router.register(r'stock-takes', StockTakeViewSet, basename='stock-take')

urlpatterns = [
    path('compliance/alerts/', ComplianceAlertsSummaryView.as_view(), name='compliance-alerts'),
    path('compliance/controlled-register/', ControlledRegisterView.as_view(), name='controlled-register'),
    path('', include(router.urls)),
]
