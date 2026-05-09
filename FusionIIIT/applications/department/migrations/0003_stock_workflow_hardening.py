from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("department", "0002_department_resources"),
        ("globals", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="DepartmentFeedback",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("department", models.CharField(max_length=40)),
                ("rating", models.CharField(max_length=20)),
                ("remark", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name="StockRequest",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("item_name", models.CharField(max_length=200)),
                ("quantity", models.PositiveIntegerField(default=1)),
                ("department", models.CharField(max_length=40)),
                ("description", models.TextField(blank=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("Pending", "Pending"),
                            ("Approved", "Approved"),
                            ("Rejected", "Rejected"),
                            ("Allocated", "Allocated"),
                        ],
                        default="Pending",
                        max_length=20,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "requested_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        to="globals.extrainfo",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(fields=["status"], name="dep_stkreq_status_idx"),
                    models.Index(fields=["department"], name="dep_stkreq_dept_idx"),
                    models.Index(fields=["created_at"], name="dep_stkreq_created_idx"),
                ]
            },
        ),
        migrations.CreateModel(
            name="StockAllocation",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("item", models.CharField(max_length=200)),
                ("quantity", models.PositiveIntegerField(default=1)),
                ("department", models.CharField(max_length=40)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "allocated_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        to="globals.extrainfo",
                    ),
                ),
                (
                    "related_request",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="allocation_record",
                        to="department.stockrequest",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(fields=["department"], name="dep_stkalloc_dept_idx"),
                    models.Index(fields=["created_at"], name="dep_stkalloc_created_idx"),
                ]
            },
        ),
    ]
