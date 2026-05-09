from types import SimpleNamespace

from django.db import connection, transaction
from django.utils import timezone

from .models import StockAllocation, StockRequest
from .selectors import get_stock_requests_queryset


STOCK_STATUS_PENDING = "Pending"
STOCK_STATUS_APPROVED = "Approved"
STOCK_STATUS_REJECTED = "Rejected"
STOCK_STATUS_ALLOCATED = "Allocated"


class StockWorkflowError(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


_HAS_RELATED_REQUEST_COLUMN = None


def _stockallocation_has_related_request_column():
    global _HAS_RELATED_REQUEST_COLUMN

    if _HAS_RELATED_REQUEST_COLUMN is not None:
        return _HAS_RELATED_REQUEST_COLUMN

    try:
        with connection.cursor() as cursor:
            table_description = connection.introspection.get_table_description(
                cursor,
                StockAllocation._meta.db_table,
            )
        column_names = {column.name for column in table_description}
        _HAS_RELATED_REQUEST_COLUMN = "related_request_id" in column_names
    except Exception:
        _HAS_RELATED_REQUEST_COLUMN = True

    return _HAS_RELATED_REQUEST_COLUMN


def _is_stock_transition_valid(current_status, next_status):
    allowed = {
        STOCK_STATUS_PENDING: {STOCK_STATUS_APPROVED, STOCK_STATUS_REJECTED},
        STOCK_STATUS_APPROVED: {STOCK_STATUS_ALLOCATED},
        STOCK_STATUS_REJECTED: set(),
        STOCK_STATUS_ALLOCATED: set(),
    }
    return next_status in allowed.get(current_status, set())


def serialize_stock_request(item):
    return {
        "id": item.id,
        "item_name": item.item_name,
        "quantity": item.quantity,
        "department": item.department,
        "description": item.description,
        "status": item.status,
        "requested_by": item.requested_by.user.username if item.requested_by else None,
        "created_at": item.created_at.isoformat(),
    }


def list_stock_requests(department=None, status=None, page=None, page_size=None):
    requests_qs = get_stock_requests_queryset()

    if department:
        requests_qs = requests_qs.filter(department=department)
    if status:
        requests_qs = requests_qs.filter(status__iexact=status)

    if page is not None and page_size is not None:
        page = max(int(page), 1)
        page_size = max(min(int(page_size), 200), 1)
        start = (page - 1) * page_size
        end = start + page_size
        total_count = requests_qs.count()
        rows = requests_qs[start:end]
        return {
            "results": [serialize_stock_request(item) for item in rows],
            "count": total_count,
            "page": page,
            "page_size": page_size,
        }

    return [serialize_stock_request(item) for item in requests_qs]


def create_stock_request(item_name, quantity, department, description, requestor):
    if not item_name or not quantity:
        raise StockWorkflowError("Item name and quantity are required.", 400)

    return StockRequest.objects.create(
        item_name=item_name,
        quantity=quantity,
        department=department,
        description=description,
        requested_by=requestor,
    )


def approve_stock_request(request_id):
    with transaction.atomic():
        stock_request = StockRequest.objects.select_for_update().filter(id=request_id).first()
        if not stock_request:
            raise StockWorkflowError("Stock request not found", 404)

        if not _is_stock_transition_valid(stock_request.status, STOCK_STATUS_APPROVED):
            raise StockWorkflowError(
                f"Cannot approve stock request from '{stock_request.status}' state",
                409,
            )

        stock_request.status = STOCK_STATUS_APPROVED
        stock_request.save(update_fields=["status"])
        return stock_request


def reject_stock_request(request_id):
    with transaction.atomic():
        stock_request = StockRequest.objects.select_for_update().filter(id=request_id).first()
        if not stock_request:
            raise StockWorkflowError("Stock request not found", 404)

        if not _is_stock_transition_valid(stock_request.status, STOCK_STATUS_REJECTED):
            raise StockWorkflowError(
                f"Cannot reject stock request from '{stock_request.status}' state",
                409,
            )

        stock_request.status = STOCK_STATUS_REJECTED
        stock_request.save(update_fields=["status"])
        return stock_request


def allocate_stock(request_id, item, quantity, department, notes, allocator):
    with transaction.atomic():
        stock_request = None
        has_related_request_column = _stockallocation_has_related_request_column()

        if request_id:
            stock_request = StockRequest.objects.select_for_update().filter(id=request_id).first()
            if not stock_request:
                raise StockWorkflowError("Stock request not found", 404)

            if not _is_stock_transition_valid(stock_request.status, STOCK_STATUS_ALLOCATED):
                raise StockWorkflowError(
                    f"Cannot allocate stock request from '{stock_request.status}' state",
                    409,
                )

            if has_related_request_column and StockAllocation.objects.filter(related_request=stock_request).exists():
                raise StockWorkflowError("This stock request is already allocated", 409)

            item = item or stock_request.item_name
            quantity = quantity or stock_request.quantity
            department = department or stock_request.department

        if not item or not quantity:
            raise StockWorkflowError("Item and quantity are required.", 400)

        if has_related_request_column:
            allocation = StockAllocation.objects.create(
                item=item,
                quantity=quantity,
                department=department,
                notes=notes,
                allocated_by=allocator,
                related_request=stock_request,
            )
        else:
            created_at = timezone.now()
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO department_stockallocation
                    (item, quantity, department, notes, allocated_by_id, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    [item, quantity, department, notes or "", allocator.id if allocator else None, created_at],
                )
                allocation_id = cursor.fetchone()[0]

            allocation = SimpleNamespace(
                id=allocation_id,
                item=item,
                quantity=quantity,
                department=department,
                notes=notes,
                allocated_by=allocator,
                related_request=stock_request,
                created_at=created_at,
            )

        if stock_request:
            stock_request.status = STOCK_STATUS_ALLOCATED
            stock_request.save(update_fields=["status"])

        return allocation
