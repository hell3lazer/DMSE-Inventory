from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import ProtectedError
from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import AccountAuditLog, LabRole
from accounts.permissions import IsSysAdmin, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead
from accounts.serializers import other_active_sys_admin_exists
from accounts.services import record_account_audit, snapshot_user_state
from compliance.models import Notification, StockTake, StockTakeLine
from equipment.models import CheckoutRecord, EquipmentAsset
from labs.models import CabinetType, Lab, Location
from usage.models import ContainerCheckout, UsageLog
from .models import (
    ChemicalProfile,
    Container,
    Item,
    LedgerEntry,
    StorageCompatibilityRule,
    StorageGroup,
    Supplier,
)
from .services import dispose_container

User = get_user_model()

VALID_BULK_ENTITIES = (
    'containers',
    'items',
    'labs',
    'locations',
    'cabinet_types',
    'storage_groups',
    'storage_rules',
    'suppliers',
    'equipment',
    'users',
)


def _clear_history(model_cls):
    hist = getattr(model_cls, 'history', None)
    if hist is not None:
        hist.all().delete()


def _force_delete_container(c: Container):
    StockTakeLine.objects.filter(container=c).delete()
    ContainerCheckout.objects.filter(container=c).delete()
    UsageLog.objects.filter(container=c).delete()
    LedgerEntry.objects.filter(container=c).delete()
    c.delete()


def _force_delete_item(item: Item):
    for c in list(Container.objects.filter(item=item)):
        _force_delete_container(c)
    for asset in list(EquipmentAsset.objects.filter(item=item)):
        CheckoutRecord.objects.filter(asset=asset).delete()
        asset.delete()
    ChemicalProfile.objects.filter(item=item).delete()
    item.delete()


def _force_delete_equipment(asset: EquipmentAsset):
    CheckoutRecord.objects.filter(asset=asset).delete()
    asset.delete()


def _force_delete_location(loc: Location):
    for c in list(Container.objects.filter(location=loc)):
        c.location = None
        c.save(update_fields=['location', 'updated_at'])
    EquipmentAsset.objects.filter(location=loc).update(location=None)
    loc.delete()


def _force_delete_lab(lab: Lab):
    StockTakeLine.objects.filter(stock_take__lab=lab).delete()
    StockTake.objects.filter(lab=lab).delete()
    for c in list(Container.objects.filter(lab=lab)):
        _force_delete_container(c)
    for asset in list(EquipmentAsset.objects.filter(lab=lab)):
        _force_delete_equipment(asset)
    ContainerCheckout.objects.filter(destination_lab=lab).update(destination_lab=None)
    LabRole.objects.filter(lab=lab).delete()
    Location.objects.filter(lab=lab).delete()
    lab.delete()


def _force_delete_cabinet_type(cab: CabinetType):
    for loc in list(Location.objects.filter(cabinet_type=cab)):
        _force_delete_location(loc)
    StorageCompatibilityRule.objects.filter(cabinet_type=cab).delete()
    cab.delete()


def _force_delete_storage_group(sg: StorageGroup):
    ChemicalProfile.objects.filter(storage_group=sg).update(storage_group=None)
    StorageCompatibilityRule.objects.filter(storage_group=sg).delete()
    sg.delete()


def _force_delete_supplier(sup: Supplier):
    Container.objects.filter(supplier=sup).update(supplier=None)
    sup.delete()


def _force_delete_user(target: User):
    # Clear protected references safely before hard-deleting the user
    ContainerCheckout.objects.filter(user=target).delete()
    UsageLog.objects.filter(user=target).delete()
    CheckoutRecord.objects.filter(borrower=target).delete()
    StockTakeLine.objects.filter(stock_take__started_by=target).delete()
    StockTake.objects.filter(started_by=target).delete()
    LedgerEntry.objects.filter(actor=target).delete()
    Notification.objects.filter(recipient=target).delete()
    LabRole.objects.filter(user=target).delete()
    target.delete()


class BulkDeleteView(APIView):
    """Multi-select bulk delete across all management modules with audit-safe auto-retire and SysAdmin force cascade."""

    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def post(self, request):
        user = request.user
        entity = (request.data.get('entity') or '').strip().lower()
        raw_ids = request.data.get('ids') or []
        force_cascade = bool(request.data.get('force_cascade', False))

        if entity not in VALID_BULK_ENTITIES:
            raise ValidationError({'entity': f'Unsupported entity "{entity}".'})
        if not isinstance(raw_ids, list) or not raw_ids:
            raise ValidationError({'ids': 'Provide a non-empty list of IDs.'})
        if force_cascade and not user.effective_sys_admin:
            raise PermissionDenied('Only System Administrators can use force permanent delete.')

        try:
            ids = list({int(x) for x in raw_ids})
        except (TypeError, ValueError):
            raise ValidationError({'ids': 'All IDs must be valid integers.'})

        # Entity-level permission checks
        if entity in ('labs', 'users') and not user.effective_sys_admin:
            raise PermissionDenied(f'Only System Administrators can bulk delete {entity}.')
        if entity in ('items', 'cabinet_types', 'storage_groups', 'storage_rules') and not (user.effective_sys_admin or user.is_chemist):
            raise PermissionDenied(f'Only Chemist or System Administrators can bulk delete {entity}.')
        if entity in ('containers', 'locations', 'suppliers', 'equipment') and not (
            user.effective_sys_admin or user.is_chemist or user.is_any_technical_officer()
        ):
            raise PermissionDenied(f'You do not have permission to bulk delete {entity}.')

        allowed_lab_ids = None if (user.effective_sys_admin or user.is_chemist) else set(
            user.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER])
        )

        deleted_ids = []
        retired_ids = []
        skipped_ids = []
        errors = []

        with transaction.atomic():
            if entity == 'containers':
                qs = Container.objects.filter(id__in=ids)
                for obj in qs:
                    if allowed_lab_ids is not None and obj.lab_id is not None and obj.lab_id not in allowed_lab_ids:
                        errors.append({'id': obj.id, 'label': obj.container_code, 'error': 'Outside your assigned lab(s).'})
                        skipped_ids.append(obj.id)
                        continue
                    if force_cascade:
                        _force_delete_container(obj)
                        deleted_ids.append(obj.id)
                        continue
                    try:
                        obj.delete()
                        deleted_ids.append(obj.id)
                    except ProtectedError:
                        if obj.status != Container.STATUS_DISPOSED:
                            if obj.item_id and obj.lab_id:
                                dispose_container(container_id=obj.id, actor=user, note='Disposed via bulk delete')
                            else:
                                obj.status = Container.STATUS_DISPOSED
                                obj.save(update_fields=['status', 'updated_at'])
                            retired_ids.append(obj.id)
                        else:
                            skipped_ids.append(obj.id)

            elif entity == 'items':
                for obj in Item.objects.filter(id__in=ids):
                    if force_cascade:
                        _force_delete_item(obj)
                        deleted_ids.append(obj.id)
                        continue
                    try:
                        obj.delete()
                        deleted_ids.append(obj.id)
                    except ProtectedError:
                        if obj.is_active:
                            obj.is_active = False
                            obj.save(update_fields=['is_active', 'updated_at'])
                            retired_ids.append(obj.id)
                        else:
                            skipped_ids.append(obj.id)

            elif entity == 'labs':
                for obj in Lab.objects.filter(id__in=ids):
                    if force_cascade:
                        _force_delete_lab(obj)
                        deleted_ids.append(obj.id)
                        continue
                    try:
                        obj.delete()
                        deleted_ids.append(obj.id)
                    except ProtectedError:
                        if obj.is_active:
                            obj.is_active = False
                            obj.save(update_fields=['is_active', 'updated_at'])
                            retired_ids.append(obj.id)
                        else:
                            skipped_ids.append(obj.id)

            elif entity == 'locations':
                for obj in Location.objects.filter(id__in=ids):
                    if allowed_lab_ids is not None and obj.lab_id not in allowed_lab_ids:
                        errors.append({'id': obj.id, 'label': obj.code, 'error': 'Outside your assigned lab(s).'})
                        skipped_ids.append(obj.id)
                        continue
                    if force_cascade:
                        _force_delete_location(obj)
                        deleted_ids.append(obj.id)
                        continue
                    try:
                        obj.delete()
                        deleted_ids.append(obj.id)
                    except ProtectedError:
                        if obj.is_active:
                            obj.is_active = False
                            obj.save(update_fields=['is_active', 'updated_at'])
                            retired_ids.append(obj.id)
                        else:
                            skipped_ids.append(obj.id)

            elif entity == 'cabinet_types':
                for obj in CabinetType.objects.filter(id__in=ids):
                    if force_cascade:
                        _force_delete_cabinet_type(obj)
                        deleted_ids.append(obj.id)
                        continue
                    try:
                        obj.delete()
                        deleted_ids.append(obj.id)
                    except ProtectedError:
                        if obj.is_active:
                            obj.is_active = False
                            obj.save(update_fields=['is_active', 'updated_at'])
                            retired_ids.append(obj.id)
                        else:
                            skipped_ids.append(obj.id)

            elif entity == 'storage_groups':
                for obj in StorageGroup.objects.filter(id__in=ids):
                    if force_cascade:
                        _force_delete_storage_group(obj)
                        deleted_ids.append(obj.id)
                        continue
                    try:
                        obj.delete()
                        deleted_ids.append(obj.id)
                    except ProtectedError:
                        errors.append({'id': obj.id, 'label': obj.code, 'error': 'In use by catalogue items or rules.'})
                        skipped_ids.append(obj.id)

            elif entity == 'storage_rules':
                qs = StorageCompatibilityRule.objects.filter(id__in=ids)
                for obj in qs:
                    obj.delete()
                    deleted_ids.append(obj.id)

            elif entity == 'suppliers':
                for obj in Supplier.objects.filter(id__in=ids):
                    if force_cascade:
                        _force_delete_supplier(obj)
                        deleted_ids.append(obj.id)
                        continue
                    try:
                        obj.delete()
                        deleted_ids.append(obj.id)
                    except ProtectedError:
                        if obj.is_active:
                            obj.is_active = False
                            obj.save(update_fields=['is_active'])
                            retired_ids.append(obj.id)
                        else:
                            skipped_ids.append(obj.id)

            elif entity == 'equipment':
                for obj in EquipmentAsset.objects.filter(id__in=ids):
                    if allowed_lab_ids is not None and obj.lab_id not in allowed_lab_ids:
                        errors.append({'id': obj.id, 'label': obj.asset_tag, 'error': 'Outside your assigned lab(s).'})
                        skipped_ids.append(obj.id)
                        continue
                    if force_cascade:
                        _force_delete_equipment(obj)
                        deleted_ids.append(obj.id)
                        continue
                    try:
                        obj.delete()
                        deleted_ids.append(obj.id)
                    except ProtectedError:
                        if obj.status != EquipmentAsset.STATUS_RETIRED:
                            obj.status = EquipmentAsset.STATUS_RETIRED
                            obj.save(update_fields=['status', 'updated_at'])
                            retired_ids.append(obj.id)
                        else:
                            skipped_ids.append(obj.id)

            elif entity == 'users':
                for obj in User.objects.filter(id__in=ids):
                    if obj.pk == user.pk:
                        errors.append({'id': obj.id, 'label': obj.username, 'error': 'You cannot delete your own account.'})
                        skipped_ids.append(obj.id)
                        continue
                    if obj.effective_sys_admin and obj.is_active and not obj.is_locked_by_admin:
                        if not other_active_sys_admin_exists(obj.pk):
                            errors.append({'id': obj.id, 'label': obj.username, 'error': 'Cannot delete the last active System Administrator.'})
                            skipped_ids.append(obj.id)
                            continue
                    state = snapshot_user_state(obj)
                    uname = obj.username
                    if force_cascade:
                        _force_delete_user(obj)
                        deleted_ids.append(obj.id)
                        record_account_audit(
                            target_user=None,
                            target_username=uname,
                            actor=user,
                            action=AccountAuditLog.ACTION_DELETED,
                            source=AccountAuditLog.SOURCE_UI_API,
                            summary=f'Force-deleted account {uname} via bulk delete.',
                            changes={'deleted_state': {'from': state, 'to': None}},
                        )
                        continue
                    try:
                        obj.delete()
                        deleted_ids.append(obj.id)
                        record_account_audit(
                            target_user=None,
                            target_username=uname,
                            actor=user,
                            action=AccountAuditLog.ACTION_DELETED,
                            source=AccountAuditLog.SOURCE_UI_API,
                            summary=f'Deleted account {uname} via bulk delete.',
                            changes={'deleted_state': {'from': state, 'to': None}},
                        )
                    except ProtectedError:
                        if obj.is_active:
                            obj.is_active = False
                            obj.save(update_fields=['is_active'])
                            retired_ids.append(obj.id)
                            record_account_audit(
                                target_user=obj,
                                target_username=uname,
                                actor=user,
                                action=AccountAuditLog.ACTION_STATUS_CHANGED,
                                source=AccountAuditLog.SOURCE_UI_API,
                                summary=f'Deactivated account {uname} via bulk delete (history protected).',
                                changes={'is_active': {'from': True, 'to': False}},
                            )
                        else:
                            skipped_ids.append(obj.id)

        return Response({
            'entity': entity,
            'force_cascade': force_cascade,
            'deleted_count': len(deleted_ids),
            'retired_count': len(retired_ids),
            'skipped_count': len(skipped_ids),
            'deleted_ids': deleted_ids,
            'retired_ids': retired_ids,
            'skipped_ids': skipped_ids,
            'errors': errors,
        }, status=status.HTTP_200_OK)


class DatabaseResetView(APIView):
    """SysAdmin-only database purge/reset protected by confirmation phrase and current password."""

    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead, IsSysAdmin]

    def post(self, request):
        scope = (request.data.get('scope') or '').strip().lower()
        confirm_phrase = (request.data.get('confirm_phrase') or '').strip()
        password = request.data.get('password') or ''

        if scope not in ('inventory_and_logs', 'full_factory_reset'):
            raise ValidationError({'scope': 'Scope must be "inventory_and_logs" or "full_factory_reset".'})
        if confirm_phrase != 'PURGE DATABASE':
            raise ValidationError({'confirm_phrase': 'Type "PURGE DATABASE" exactly to confirm this irreversible action.'})
        if not password or not request.user.check_password(password):
            raise PermissionDenied('Incorrect administrator password. Database reset aborted.')

        cleared = {}
        with transaction.atomic():
            # Always clear operational data, logs, checkouts, containers, items, and suppliers
            for key, model_cls in (
                ('stock_take_lines', StockTakeLine),
                ('stock_takes', StockTake),
                ('notifications', Notification),
                ('container_checkouts', ContainerCheckout),
                ('usage_logs', UsageLog),
                ('equipment_checkouts', CheckoutRecord),
                ('equipment_assets', EquipmentAsset),
                ('ledger_entries', LedgerEntry),
                ('containers', Container),
                ('chemical_profiles', ChemicalProfile),
                ('items', Item),
                ('suppliers', Supplier),
            ):
                count = model_cls.objects.count()
                model_cls.objects.all().delete()
                _clear_history(model_cls)
                cleared[key] = count

            preserved = 'Users, roles, labs, locations, cabinet types, and storage rules'

            if scope == 'full_factory_reset':
                for key, model_cls in (
                    ('storage_rules', StorageCompatibilityRule),
                    ('storage_groups', StorageGroup),
                    ('lab_roles', LabRole),
                    ('locations', Location),
                    ('cabinet_types', CabinetType),
                    ('labs', Lab),
                ):
                    count = model_cls.objects.count()
                    model_cls.objects.all().delete()
                    _clear_history(model_cls)
                    cleared[key] = count

                other_users = User.objects.exclude(pk=request.user.pk)
                cleared['users'] = other_users.count()
                other_users.delete()
                cleared['account_audit_logs'] = AccountAuditLog.objects.count()
                AccountAuditLog.objects.all().delete()
                preserved = f'Only current SysAdmin account ({request.user.username})'

            record_account_audit(
                target_user=request.user,
                target_username=request.user.username,
                actor=request.user,
                action=AccountAuditLog.ACTION_UPDATED,
                source=AccountAuditLog.SOURCE_UI_API,
                summary=f'Executed database reset (scope: {scope}).',
                changes={'scope': {'from': None, 'to': scope}, 'cleared': {'from': None, 'to': cleared}},
            )

        return Response({
            'scope': scope,
            'cleared_counts': cleared,
            'preserved': preserved,
        }, status=status.HTTP_200_OK)
