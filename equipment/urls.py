from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import CheckoutRecordViewSet, EquipmentAssetViewSet

router = DefaultRouter()
router.register(r'equipment-assets', EquipmentAssetViewSet, basename='equipment-asset')
router.register(r'equipment-checkouts', CheckoutRecordViewSet, basename='equipment-checkout')

urlpatterns = [
    path('', include(router.urls)),
]
