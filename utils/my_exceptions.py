from django.db import DatabaseError
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler


def custom_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is not None:
        if isinstance(response.data, dict):
            response.data['status_code'] = response.status_code
            if isinstance(exc, APIException) and 'code' not in response.data:
                codes = exc.get_codes()
                if isinstance(codes, str):
                    response.data['code'] = codes
        return Response(response.data, status=response.status_code)
    if isinstance(exc, DatabaseError):
        return Response(
            {'detail': 'A database error occurred.', 'status_code': status.HTTP_500_INTERNAL_SERVER_ERROR},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    return None
