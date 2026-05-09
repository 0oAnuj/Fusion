from .models import StockRequest


def get_stock_requests_queryset():
    return StockRequest.objects.select_related("requested_by", "requested_by__user").all().order_by("-created_at")
