from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import ContainerCheckout, UsageLog


@admin.register(UsageLog)
class UsageLogAdmin(SimpleHistoryAdmin):
    list_display = ('id', 'user', 'container', 'amount_entered', 'unit_entered', 'status', 'is_controlled_snapshot', 'created_at')
    list_filter = ('status', 'is_controlled_snapshot', 'container__lab')
    search_fields = ('user__username', 'container__container_code', 'purpose')


@admin.register(ContainerCheckout)
class ContainerCheckoutAdmin(SimpleHistoryAdmin):
    list_display = ('id', 'container', 'user', 'removal_scope', 'destination_room', 'keeping_spot', 'status', 'expected_return_at')
    list_filter = ('status', 'removal_scope', 'is_controlled_snapshot', 'container__lab')
    search_fields = ('user__username', 'container__container_code', 'destination_room', 'keeping_spot', 'supervisor_name')
