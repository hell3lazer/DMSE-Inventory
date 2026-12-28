from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import ContainerCheckoutViewSet, UsageLogViewSet

router = DefaultRouter()
router.register(r'usage-logs', UsageLogViewSet, basename='usage-log')
router.register(r'container-checkouts', ContainerCheckoutViewSet, basename='container-checkout')

urlpatterns = [
    path('', include(router.urls)),
]
