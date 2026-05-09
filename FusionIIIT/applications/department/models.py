from datetime import timezone
from django.db import models
from datetime import date

# Create your models here.
from applications.globals.models import ExtraInfo
  
class SpecialRequest(models.Model):
    request_maker = models.ForeignKey(ExtraInfo, on_delete=models.CASCADE)
    request_date = models.DateTimeField(default=date.today)
    brief = models.CharField(max_length=20, default='--')
    request_details = models.CharField(max_length=200)
    upload_request = models.FileField(blank=True)
    status = models.CharField(max_length=50,default='Pending')
    remarks = models.CharField(max_length=300, default="--")
    request_receiver = models.CharField(max_length=30, default="--")

    def __str__(self):
        return str(self.request_maker.user.username)


class Announcements(models.Model):
    maker_id = models.ForeignKey(ExtraInfo, on_delete=models.CASCADE)
    ann_date = models.DateTimeField(default="04-04-2021")
    message = models.CharField(max_length=200)
    batch = models.CharField(max_length=40, default="Year-1")
    department = models.CharField(max_length=40, default="ALL")
    programme = models.CharField(max_length=10)
    upload_announcement = models.FileField(upload_to='department/upload_announcement', null=True, default=" ")
    is_hidden = models.BooleanField(default=False)

    def __str__(self):
        return str(self.maker_id.user.username)


class DepartmentFeedback(models.Model):
    department = models.CharField(max_length=40)
    rating = models.CharField(max_length=20)
    remark = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.department} - {self.rating}"


class StockRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "Pending", "Pending"
        APPROVED = "Approved", "Approved"
        REJECTED = "Rejected", "Rejected"
        ALLOCATED = "Allocated", "Allocated"

    item_name = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(default=1)
    department = models.CharField(max_length=40)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    requested_by = models.ForeignKey(ExtraInfo, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["status"], name="dep_stkreq_status_idx"),
            models.Index(fields=["department"], name="dep_stkreq_dept_idx"),
            models.Index(fields=["created_at"], name="dep_stkreq_created_idx"),
        ]

    def __str__(self):
        return f"{self.item_name} ({self.quantity}) - {self.department}"


class StockAllocation(models.Model):
    item = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(default=1)
    department = models.CharField(max_length=40)
    notes = models.TextField(blank=True)
    allocated_by = models.ForeignKey(ExtraInfo, on_delete=models.SET_NULL, null=True)
    related_request = models.OneToOneField(
        StockRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="allocation_record",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["department"], name="dep_stkalloc_dept_idx"),
            models.Index(fields=["created_at"], name="dep_stkalloc_created_idx"),
        ]

    def __str__(self):
        return f"{self.item} allocated to {self.department}"


class DepartmentInformation(models.Model):
    department = models.CharField(max_length=60, unique=True)
    phone_number = models.CharField(max_length=20, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.department


class DepartmentLab(models.Model):
    name = models.CharField(max_length=120)
    capacity = models.PositiveIntegerField(default=0)
    location = models.CharField(max_length=200, blank=True, default="")
    department = models.CharField(max_length=60)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.department})"


class DepartmentFacility(models.Model):
    name = models.CharField(max_length=120)
    branch = models.CharField(max_length=60)
    location = models.CharField(max_length=200, blank=True, default="")
    amount = models.PositiveIntegerField(default=0)
    picture = models.ImageField(upload_to='department/facilities/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.branch})"
