from asgiref.sync import sync_to_async
from rest_framework.pagination import PageNumberPagination


class StandardPageNumberPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 1000

    async def paginate_queryset(self, queryset, request, view=None):
        return await sync_to_async(
            super().paginate_queryset, thread_sensitive=True
        )(queryset, request, view=view)
