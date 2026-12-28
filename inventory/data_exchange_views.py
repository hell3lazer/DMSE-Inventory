from django.http import HttpResponse
from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import PasswordChangeNotRequired, RejectGuestUnlessAllowedRead
from .data_exchange import (
    ENTITY_SPECS,
    SPEC_BY_KEY,
    build_template_bytes,
    can_user_export_entity,
    can_user_import_entity,
    export_entities_bytes,
    get_allowed_entities_payload,
    import_combined_workbook,
    import_entity_file,
)


class DataExchangeEntitiesView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def get(self, request):
        return Response({'entities': get_allowed_entities_payload(request.user)})


class DataExchangeTemplateView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def get(self, request):
        entity = (request.query_params.get('entity') or 'containers').strip().lower()
        output = (request.query_params.get('output') or 'xlsx').strip().lower()
        if entity != 'all':
            if entity not in SPEC_BY_KEY:
                raise ValidationError({'entity': f'Unknown entity "{entity}".'})
            if not can_user_import_entity(request.user, entity):
                raise PermissionDenied(f'You do not have import permission for "{entity}".')
        data, content_type, filename = build_template_bytes(entity, output=output, user=request.user)
        resp = HttpResponse(data, content_type=content_type)
        resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        return resp


class DataExchangeImportView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        entity = (request.query_params.get('entity') or 'containers').strip().lower()
        dry_run = str(request.query_params.get('dry_run', 'false')).lower() in ('1', 'true', 'yes')
        existing_mode = (request.query_params.get('existing_mode') or 'merge').lower()
        if existing_mode not in ('merge', 'overwrite', 'skip', 'update', 'error'):
            existing_mode = 'merge'
        replace_missing = str(request.query_params.get('replace_missing', 'false')).lower() in ('1', 'true', 'yes')
        if replace_missing and not request.user.effective_sys_admin:
            raise PermissionDenied('Only System Administrators can use Replace Entire Table mode.')

        upload = request.FILES.get('file')
        if not upload:
            raise ValidationError({'file': 'Upload an .xlsx or .csv file under field "file".'})

        if entity == 'all':
            result = import_combined_workbook(
                upload,
                actor=request.user,
                dry_run=dry_run,
                existing_mode=existing_mode,
                replace_missing=replace_missing,
            )
            code = status.HTTP_200_OK if (dry_run or result['error_count']) else status.HTTP_201_CREATED
            return Response(result, status=code)

        if entity not in SPEC_BY_KEY:
            raise ValidationError({'entity': f'Unknown entity "{entity}".'})
        if not can_user_import_entity(request.user, entity):
            raise PermissionDenied(f'You do not have import permission for "{entity}".')

        result = import_entity_file(
            upload,
            entity_key=entity,
            filename=upload.name,
            actor=request.user,
            dry_run=dry_run,
            existing_mode=existing_mode,
            replace_missing=replace_missing,
        )
        code = status.HTTP_200_OK if (dry_run or result['error_count']) else status.HTTP_201_CREATED
        return Response(result, status=code)


class DataExchangeExportView(APIView):
    permission_classes = [permissions.IsAuthenticated, PasswordChangeNotRequired, RejectGuestUnlessAllowedRead]

    def get(self, request):
        raw_entities = (request.query_params.get('entities') or 'all').strip().lower()
        template_format = str(request.query_params.get('template_format', 'false')).lower() in ('1', 'true', 'yes')
        if raw_entities == 'all':
            entity_keys = [
                s['key'] for s in ENTITY_SPECS
                if can_user_export_entity(request.user, s['key']) and (not template_format or s['importable'])
            ]
        else:
            entity_keys = [k.strip() for k in raw_entities.split(',') if k.strip()]
            for k in entity_keys:
                if k not in SPEC_BY_KEY:
                    raise ValidationError({'entities': f'Unknown entity "{k}".'})
                if not can_user_export_entity(request.user, k):
                    raise PermissionDenied(f'You do not have export permission for "{k}".')

        if not entity_keys:
            raise PermissionDenied('You do not have permission to export data.')

        lab_param = request.query_params.get('lab')
        lab_id = int(lab_param) if lab_param else None
        status_filter = request.query_params.get('status') or None
        output = (request.query_params.get('output') or 'xlsx').strip().lower()
        quantity_mode = (request.query_params.get('quantity_mode') or 'current').strip().lower()
        if quantity_mode not in ('current', 'initial'):
            quantity_mode = 'current'

        data, content_type, filename = export_entities_bytes(
            entity_keys=entity_keys,
            output=output,
            user=request.user,
            lab_id=lab_id,
            status_filter=status_filter,
            quantity_mode=quantity_mode,
            template_format=template_format,
            request=request,
        )
        resp = HttpResponse(data, content_type=content_type)
        resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        return resp
