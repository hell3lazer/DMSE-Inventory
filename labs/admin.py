from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import CabinetType, Lab, Location


@admin.register(Lab)
class LabAdmin(SimpleHistoryAdmin):
    list_display = ('code', 'name', 'building', 'room', 'is_active')
    search_fields = ('code', 'name', 'building')


@admin.register(CabinetType)
class CabinetTypeAdmin(SimpleHistoryAdmin):
    list_display = ('code', 'name', 'is_active')


@admin.register(Location)
class LocationAdmin(SimpleHistoryAdmin):
    list_display = ('code', 'name', 'lab', 'cabinet_type', 'is_active')
    list_filter = ('lab', 'cabinet_type', 'is_active')
