from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import CabinetTypeViewSet, LabViewSet, LocationViewSet

router = DefaultRouter()
router.register(r'labs', LabViewSet, basename='lab')
router.register(r'cabinet-types', CabinetTypeViewSet, basename='cabinet-type')
router.register(r'locations', LocationViewSet, basename='location')

urlpatterns = [
    path('', include(router.urls)),
]
