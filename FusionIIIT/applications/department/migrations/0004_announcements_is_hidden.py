from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("department", "0003_stock_workflow_hardening"),
    ]

    operations = [
        migrations.AddField(
            model_name="announcements",
            name="is_hidden",
            field=models.BooleanField(default=False),
        ),
    ]
