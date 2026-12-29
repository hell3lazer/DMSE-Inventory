from rest_framework.pagination import PageNumberPagination


class FlexiblePageNumberPagination(PageNumberPagination):
    """High-capacity pagination allowing clients to request up to 5,000 rows per page."""

    page_size = 500
    page_size_query_param = 'page_size'
    max_page_size = 5000
