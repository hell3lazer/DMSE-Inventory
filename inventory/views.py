from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import ProtectedError, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import LabRole
from accounts.permissions import (
    IsSysAdmin,
    IsSysAdminOrChemist,
    PasswordChangeNotRequired,
    RejectGuestUnlessAllowedRead,
)
from labs.models import Location
from .duplicates import detect_duplicates, merge_duplicates
from .exporter import export_full_backup_xlsx, export_roundtrip_csv, export_roundtrip_xlsx
from .importer import build_import_template_csv, build_import_template_xlsx, import_inventory_file
from .labels import render_container_labels_pdf, render_container_qr_svg
from .models import (
    ChemicalProfile,
    Container,
    Item,
    LedgerEntry,
    StorageCompatibilityRule,
    StorageGroup,
    Supplier,
)
from .serializers import (
    ChemicalProfileSerializer,
    ContainerAssignSerializer,
    ContainerPreprintBatchSerializer,
    ContainerReceiveSerializer,
    ContainerSerializer,
    ContainerUpdateSerializer,
    ItemSerializer,
    LedgerEntrySerializer,
    StorageCompatibilityRuleSerializer,
    StorageGroupSerializer,
    SupplierSerializer,
)
from .services import (
    adjust_container_stock,
    dispose_container,
    preprint_unassigned_containers,
    transfer_container,
)


def _safe_destroy(instance, label: str):
    try:
        instance.delete()
    except ProtectedError as exc:
        raise ValidationError(
            f'Cannot delete {label} because {len(exc.protected_objects)} dependent record(s) still reference it. '
            'Reassign, merge, or deactivate/dispose it instead.'
        )


class CanReceiveOrMoveContainer(permissions.BasePermission):
    """Lab Attendant / Technical Officer (own lab) or Chemist (all labs) for receiving & transfers."""

    def has_permission(self, request, view):
        u = request.user
        if not (u and u.is_authenticated):
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        if u.effective_sys_admin or u.is_chemist:
            return True
        if request.method == 'POST' and view.action == 'create':
            lab_id = request.data.get('lab')
            if lab_id is not None:
                try:
                    return u.can_review_lab(int(lab_id))
                except (TypeError, ValueError):
                    return False
        return u.has_any_lab_role([LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT])


class CanImportInventory(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and (u.is_chemist or u.effective_sys_admin or u.is_any_technical_officer()))


class CanPrintQRLabels(permissions.BasePermission):
    """Chemist, Sys Admin, or Technical Officers (for their own labs) can print QR labels."""

    def has_permission(self, request, view):
        u = request.user
        return bool(
            u
            and u.is_authenticated
            and (u.is_chemist or u.effective_sys_admin or u.is_any_technical_officer())
        )


class StorageGroupViewSet(viewsets.ModelViewSet):
    allow_guest_read = True
    queryset = StorageGroup.objects.all()
    serializer_class = StorageGroupSerializer
    search_fields = ['code', 'name']

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), IsSysAdminOrChemist()]

    def perform_destroy(self, instance):
        _safe_destroy(instance, f'storage group "{instance.code}"')


class StorageCompatibilityRuleViewSet(viewsets.ModelViewSet):
    queryset = StorageCompatibilityRule.objects.select_related('storage_group', 'cabinet_type').all()
    serializer_class = StorageCompatibilityRuleSerializer
    filterset_fields = ['storage_group', 'cabinet_type', 'rule_mode']

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), IsSysAdminOrChemist()]


class SupplierViewSet(viewsets.ModelViewSet):
    queryset = Supplier.objects.all()
    serializer_class = SupplierSerializer
    filterset_fields = ['is_active']
    search_fields = ['code', 'name']

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), CanImportInventory()]

    def perform_destroy(self, instance):
        _safe_destroy(instance, f'supplier "{instance.name}"')


class ItemViewSet(viewsets.ModelViewSet):
    allow_guest_read = True
    queryset = Item.objects.select_related('chemical_profile', 'chemical_profile__storage_group').all()
    serializer_class = ItemSerializer
    filterset_fields = ['item_type', 'category', 'is_active', 'chemical_profile__is_controlled', 'chemical_profile__hazard_level']
    search_fields = ['sku', 'name', 'chemical_profile__cas_number', 'chemical_profile__formula']

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), IsSysAdminOrChemist()]

    def perform_destroy(self, instance):
        _safe_destroy(instance, f'catalogue item "{instance.name}" ({instance.sku})')

    @action(
        detail=True,
        methods=['post'],
        url_path='sds',
        parser_classes=[MultiPartParser, FormParser],
    )
    def upload_sds(self, request, pk=None):
        item = self.get_object()
        profile, _ = ChemicalProfile.objects.get_or_create(item=item)
        sds_file = request.FILES.get('sds_file')
        if sds_file:
            profile.sds_file = sds_file
        if 'sds_url' in request.data:
            profile.sds_url = request.data['sds_url']
        if 'sds_revision_date' in request.data and request.data['sds_revision_date']:
            profile.sds_revision_date = request.data['sds_revision_date']
        profile.save()
        return Response(ChemicalProfileSerializer(profile).data)


class ContainerViewSet(viewsets.ModelViewSet):
    allow_guest_read = True
    queryset = Container.objects.select_related(
        'item',
        'item__chemical_profile',
        'item__chemical_profile__storage_group',
        'lab',
        'location',
        'location__cabinet_type',
        'supplier',
    ).all()
    filterset_fields = ['lab', 'location', 'item', 'status', 'item__item_type', 'item__chemical_profile__is_controlled']
    search_fields = ['container_code', 'lot_number', 'manufacturer_sku', 'item__name', 'item__chemical_profile__cas_number']

    def get_serializer_class(self):
        if self.action == 'create':
            return ContainerReceiveSerializer
        if self.action in ('update', 'partial_update'):
            return ContainerUpdateSerializer
        return ContainerSerializer

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead()]
        if self.action in ('labels_pdf', 'preprint_batch'):
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), CanPrintQRLabels()]
        if self.action in ('adjust', 'dispose', 'quarantine'):
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), CanImportInventory()]
        if self.action in ('create', 'transfer', 'assign', 'update', 'partial_update'):
            return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), CanReceiveOrMoveContainer()]
        return [permissions.IsAuthenticated(), PasswordChangeNotRequired(), RejectGuestUnlessAllowedRead(), IsSysAdminOrChemist()]

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        if instance.lab_id is not None:
            if not request.user.can_review_lab(instance.lab_id):
                raise PermissionDenied('You do not have permission to edit containers in this lab.')
        elif not (request.user.is_chemist or request.user.effective_sys_admin or request.user.is_any_technical_officer()):
            raise PermissionDenied('Only lab staff, Chemist, or Sys Admin can edit unassigned containers.')
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        payload = ContainerSerializer(updated, context={'request': request}).data
        warning = getattr(serializer, '_storage_warning', None)
        if warning:
            payload['storage_warning'] = warning
        return Response(payload)

    @action(detail=True, methods=['post'], url_path='assign')
    def assign(self, request, pk=None):
        container = self.get_object()
        serializer = ContainerAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target_lab = serializer.validated_data['lab']
        if not (request.user.is_chemist or request.user.effective_sys_admin or request.user.can_review_lab(target_lab.id)):
            raise PermissionDenied('You do not have permission to assign containers into this lab.')
        updated = serializer.assign(container, request.user)
        payload = ContainerSerializer(updated, context={'request': request}).data
        warning = getattr(serializer, '_storage_warning', None)
        if warning:
            payload['storage_warning'] = warning
        return Response(payload)

    @action(detail=False, methods=['post'], url_path='preprint-batch')
    def preprint_batch(self, request):
        serializer = ContainerPreprintBatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        lab = d.get('lab')
        if lab is not None and not (
            request.user.is_chemist
            or request.user.effective_sys_admin
            or request.user.can_adjust_lab(lab.id)
        ):
            raise PermissionDenied('You can only pre-print QR stickers for labs you manage.')
        try:
            containers = preprint_unassigned_containers(
                actor=request.user,
                count=d['count'],
                lab=lab,
                prefix=d.get('prefix', 'DMSE-CH'),
                notes=d.get('notes', ''),
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))

        output = (request.query_params.get('output') or request.data.get('output') or 'pdf').lower()
        if output == 'json':
            return Response(
                {
                    'count': len(containers),
                    'containers': ContainerSerializer(containers, many=True, context={'request': request}).data,
                },
                status=status.HTTP_201_CREATED,
            )

        pdf_bytes = render_container_labels_pdf(
            containers,
            preset=d.get('preset'),
            rows=d.get('rows') if d.get('preset') is None else None,
            cols=d.get('cols') if d.get('preset') is None else None,
            margin_x_mm=d.get('margin_x_mm') if d.get('preset') is None else None,
            margin_y_mm=d.get('margin_y_mm') if d.get('preset') is None else None,
            gap_x_mm=d.get('gap_x_mm') if d.get('preset') is None else None,
            gap_y_mm=d.get('gap_y_mm') if d.get('preset') is None else None,
            show_grid=bool(d.get('show_grid', False)),
            start_offset=d.get('start_offset', 0),
            request=request,
        )
        resp = HttpResponse(pdf_bytes, content_type='application/pdf')
        resp['Content-Disposition'] = 'attachment; filename="dmse_blank_qr_labels.pdf"'
        resp['X-Created-Codes'] = ','.join(c.container_code for c in containers)
        return resp

    def perform_destroy(self, instance):
        _safe_destroy(instance, f'container "{instance.container_code}"')

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        container = serializer.save()
        payload = ContainerSerializer(container, context={'request': request}).data
        warning = getattr(serializer, '_storage_warning', None)
        if warning:
            payload['storage_warning'] = warning
        return Response(payload, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['get'], url_path=r'resolve/(?P<token>[^/.]+)')
    def resolve_token(self, request, token=None):
        container = self.get_queryset().filter(
            Q(container_code__iexact=token) | Q(qr_token=token)
        ).first()
        if not container:
            return Response({'detail': 'Container not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(ContainerSerializer(container, context={'request': request}).data)

    @action(detail=False, methods=['get'], url_path='resolve-code')
    def resolve_code(self, request):
        code = (request.query_params.get('code') or '').strip()
        if not code:
            raise ValidationError({'code': 'Provide ?code=<container_code, qr_token, or qr_url>.'})
        container = self.get_queryset().filter(
            Q(container_code__iexact=code) | Q(qr_token=code) | Q(custom_qr_url__iexact=code)
        ).first()
        if not container:
            return Response({'detail': 'Container not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(ContainerSerializer(container, context={'request': request}).data)

    @action(detail=True, methods=['post'], url_path='transfer')
    def transfer(self, request, pk=None):
        container = self.get_object()
        if container.status == Container.STATUS_UNASSIGNED or container.lab_id is None:
            raise ValidationError('Assign a chemical and lab to this pre-printed container before transferring.')
        if not request.user.can_review_lab(container.lab_id):
            raise PermissionDenied('You do not have permission to move containers in this lab.')
        location_id = request.data.get('location')
        if not location_id:
            raise ValidationError({'location': 'Target location is required.'})
        target_location = get_object_or_404(Location.objects.select_related('lab', 'cabinet_type'), pk=location_id)
        try:
            updated, warning = transfer_container(
                container_id=container.id,
                target_location=target_location,
                actor=request.user,
                note=request.data.get('note', ''),
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        data = ContainerSerializer(updated).data
        if warning:
            data['storage_warning'] = warning
        return Response(data)

    @action(detail=True, methods=['post'], url_path='adjust')
    def adjust(self, request, pk=None):
        container = self.get_object()
        if container.status == Container.STATUS_UNASSIGNED or container.lab_id is None:
            raise ValidationError('Assign a chemical to this pre-printed container before adjusting stock.')
        if not request.user.can_adjust_lab(container.lab_id):
            raise PermissionDenied('Only this lab\'s Technical Officer or the Chemist can adjust stock.')
        new_qty = request.data.get('new_quantity')
        if new_qty is None:
            raise ValidationError({'new_quantity': 'new_quantity is required.'})
        try:
            updated = adjust_container_stock(
                container_id=container.id,
                new_quantity=Decimal(str(new_qty)),
                actor=request.user,
                note=request.data.get('note', ''),
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(ContainerSerializer(updated).data)

    @action(detail=True, methods=['post'], url_path='dispose')
    def dispose(self, request, pk=None):
        container = self.get_object()
        if container.lab_id is not None and not request.user.can_adjust_lab(container.lab_id):
            raise PermissionDenied('Only this lab\'s Technical Officer or the Chemist can dispose containers.')
        try:
            updated = dispose_container(
                container_id=container.id,
                actor=request.user,
                note=request.data.get('note', ''),
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(ContainerSerializer(updated).data)

    @action(detail=True, methods=['post'], url_path='quarantine')
    def quarantine(self, request, pk=None):
        container = self.get_object()
        if container.status == Container.STATUS_UNASSIGNED or container.lab_id is None:
            raise ValidationError('Assign a chemical to this pre-printed container before changing quarantine status.')
        if not request.user.can_adjust_lab(container.lab_id):
            raise PermissionDenied('Only this lab\'s Technical Officer or the Chemist can quarantine containers.')
        release = bool(request.data.get('release', False))
        if container.status == Container.STATUS_DISPOSED:
            raise ValidationError('Disposed containers cannot change quarantine status.')
        if release:
            container.status = Container.STATUS_ACTIVE if container.current_quantity > 0 else Container.STATUS_EMPTY
        else:
            container.status = Container.STATUS_QUARANTINED
        container.save(update_fields=['status', 'updated_at'])
        return Response(ContainerSerializer(container, context={'request': request}).data)

    @action(detail=True, methods=['get'], url_path='qr-svg')
    def qr_svg(self, request, pk=None):
        container = self.get_object()
        svg_bytes = render_container_qr_svg(container, request=request)
        return HttpResponse(svg_bytes, content_type='image/svg+xml')

    @action(detail=False, methods=['post'], url_path='labels/pdf')
    def labels_pdf(self, request):
        ids = request.data.get('container_ids', [])
        if not isinstance(ids, list) or not ids:
            raise ValidationError({'container_ids': 'Provide a non-empty list of container IDs.'})
        containers = list(self.get_queryset().filter(id__in=ids).order_by('container_code'))
        if not containers:
            return Response({'detail': 'No matching containers found.'}, status=status.HTTP_404_NOT_FOUND)
        if not (request.user.is_chemist or request.user.effective_sys_admin):
            allowed_labs = set(request.user.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER]))
            if any(c.lab_id is not None and c.lab_id not in allowed_labs for c in containers):
                raise PermissionDenied('Technical Officers can only print QR labels for bottles in their assigned labs (or unassigned stickers).')
        preset = request.data.get('preset')
        rows = request.data.get('rows')
        cols = request.data.get('cols')
        margin_x_mm = request.data.get('margin_x_mm')
        margin_y_mm = request.data.get('margin_y_mm')
        gap_x_mm = request.data.get('gap_x_mm')
        gap_y_mm = request.data.get('gap_y_mm')
        show_grid = bool(request.data.get('show_grid', False))
        start_offset = int(request.data.get('start_offset', 0) or 0)
        pdf_bytes = render_container_labels_pdf(
            containers,
            preset=preset,
            rows=int(rows) if rows is not None else None,
            cols=int(cols) if cols is not None else None,
            margin_x_mm=float(margin_x_mm) if margin_x_mm is not None else None,
            margin_y_mm=float(margin_y_mm) if margin_y_mm is not None else None,
            gap_x_mm=float(gap_x_mm) if gap_x_mm is not None else None,
            gap_y_mm=float(gap_y_mm) if gap_y_mm is not None else None,
            show_grid=show_grid,
            start_offset=start_offset,
            request=request,
        )
        resp = HttpResponse(pdf_bytes, content_type='application/pdf')
        resp['Content-Disposition'] = 'attachment; filename="dmse_qr_labels.pdf"'
        return resp


class LedgerEntryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = LedgerEntry.objects.select_related('container', 'container__item', 'container__lab', 'actor').all()
    serializer_class = LedgerEntrySerializer
    filterset_fields = ['container', 'container__lab', 'entry_type', 'actor']
    search_fields = ['container__container_code', 'container__item__name', 'source_reference', 'note']

    def get_queryset(self):
        u = self.request.user
        qs = super().get_queryset()
        if u.effective_sys_admin or u.is_chemist or u.is_academic_staff:
            return qs
        lab_ids = u.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER, LabRole.ROLE_LAB_ATTENDANT])
        if lab_ids:
            return qs.filter(container__lab_id__in=lab_ids)
        return qs.none()


class InventoryImportTemplateView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead, CanImportInventory]

    def get(self, request):
        output = (request.query_params.get('output') or 'xlsx').lower()
        if output == 'csv':
            resp = HttpResponse(build_import_template_csv(), content_type='text/csv')
            resp['Content-Disposition'] = 'attachment; filename="dmse_inventory_import_template.csv"'
            return resp
        xlsx_bytes = build_import_template_xlsx()
        resp = HttpResponse(
            xlsx_bytes,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = 'attachment; filename="dmse_inventory_import_template.xlsx"'
        return resp


class InventoryImportView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead, CanImportInventory]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        upload = request.FILES.get('file')
        if not upload:
            raise ValidationError({'file': 'Upload an .xlsx or .csv file under "file".'})
        dry_run = str(request.query_params.get('dry_run', 'false')).lower() in ('1', 'true', 'yes')
        existing_mode = (request.query_params.get('existing_mode') or 'merge').lower()
        if existing_mode not in ('skip', 'update', 'merge', 'overwrite', 'error'):
            existing_mode = 'merge'
        result = import_inventory_file(
            upload,
            filename=upload.name,
            actor=request.user,
            dry_run=dry_run,
            existing_mode=existing_mode,
        )
        status_code = status.HTTP_200_OK if (dry_run or result['error_count']) else status.HTTP_201_CREATED
        return Response(result, status=status_code)


class InventoryExportView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def get(self, request):
        u = request.user
        if not (u.is_chemist or u.effective_sys_admin or u.is_academic_staff or u.is_any_technical_officer()):
            raise PermissionDenied('Only Technical Officers, Chemist, Academic Staff, or Sys Admin can export inventory.')

        lab_param = request.query_params.get('lab')
        if u.is_chemist or u.effective_sys_admin or u.is_academic_staff:
            lab_ids = [int(lab_param)] if lab_param else None
        else:
            managed = u.managed_lab_ids([LabRole.ROLE_TECHNICAL_OFFICER])
            if lab_param:
                req_lab = int(lab_param)
                if req_lab not in managed:
                    raise PermissionDenied('You do not manage the requested lab.')
                lab_ids = [req_lab]
            else:
                lab_ids = managed

        qs = Container.objects.select_related(
            'item',
            'item__chemical_profile',
            'item__chemical_profile__storage_group',
            'lab',
            'location',
            'supplier',
        ).order_by('lab__code', 'container_code')
        if lab_ids is not None:
            qs = qs.filter(lab_id__in=lab_ids)
        status_param = request.query_params.get('status')
        if status_param:
            qs = qs.filter(status=status_param)

        containers = list(qs)
        mode = (request.query_params.get('mode') or 'roundtrip').lower()
        output = (request.query_params.get('output') or 'xlsx').lower()
        quantity_mode = (request.query_params.get('quantity_mode') or 'current').lower()
        if quantity_mode not in ('current', 'initial'):
            quantity_mode = 'current'
        stamp = timezone.localdate().isoformat()

        if mode == 'full_backup':
            xlsx_bytes = export_full_backup_xlsx(
                containers=containers,
                lab_ids=lab_ids,
                quantity_mode=quantity_mode,
            )
            resp = HttpResponse(
                xlsx_bytes,
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            )
            resp['Content-Disposition'] = f'attachment; filename="dmse_full_backup_{stamp}.xlsx"'
            return resp

        if output == 'csv':
            csv_bytes = export_roundtrip_csv(containers, quantity_mode=quantity_mode)
            resp = HttpResponse(csv_bytes, content_type='text/csv')
            resp['Content-Disposition'] = f'attachment; filename="dmse_inventory_export_{stamp}.csv"'
            return resp

        xlsx_bytes = export_roundtrip_xlsx(containers, quantity_mode=quantity_mode)
        resp = HttpResponse(
            xlsx_bytes,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = f'attachment; filename="dmse_inventory_export_{stamp}.xlsx"'
        return resp


class DuplicatesView(APIView):
    """SysAdmin-only duplicate detection across items, containers, locations, and suppliers."""

    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead, IsSysAdmin]

    def get(self, request):
        entity_type = (request.query_params.get('entity_type') or 'all').strip().lower()
        return Response(detect_duplicates(entity_type=entity_type))


class DuplicatesMergeView(APIView):
    """SysAdmin-only atomic duplicate merge preserving primary SKU, container_code, and QR."""

    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead, IsSysAdmin]

    def post(self, request):
        entity_type = (request.data.get('entity_type') or '').strip().lower()
        primary_id = request.data.get('primary_id')
        duplicate_ids = request.data.get('duplicate_ids') or []
        sum_quantities = bool(request.data.get('sum_quantities', True))
        if not entity_type or not primary_id or not isinstance(duplicate_ids, list) or not duplicate_ids:
            raise ValidationError('entity_type, primary_id, and non-empty duplicate_ids list are required.')
        try:
            result = merge_duplicates(
                entity_type=entity_type,
                primary_id=int(primary_id),
                duplicate_ids=[int(x) for x in duplicate_ids],
                actor=request.user,
                sum_quantities=sum_quantities,
            )
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, 'messages') else str(exc))
        return Response(result)
