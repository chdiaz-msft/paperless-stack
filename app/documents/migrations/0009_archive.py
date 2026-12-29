import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0008_ap_followup"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="HostingBudget",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("month", models.DateField()),
                ("pages", models.PositiveIntegerField(default=0)),
                ("original_bytes", models.PositiveBigIntegerField(default=0)),
                ("requests", models.PositiveIntegerField(default=0)),
                ("downloads", models.PositiveIntegerField(default=0)),
                ("egress", models.PositiveBigIntegerField(default=0)),
                ("projected_usd", models.DecimalField(decimal_places=6, max_digits=14)),
                ("paused", models.BooleanField(default=True)),
                ("restricted", models.BooleanField(default=False)),
            ],
        ),
        migrations.CreateModel(
            name="Archive",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("sha256", models.CharField(max_length=64)),
                ("filename", models.TextField()),
                ("size", models.PositiveBigIntegerField()),
                ("pages", models.PositiveIntegerField()),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                (
                    "receipt",
                    models.OneToOneField(null=True, on_delete=django.db.models.deletion.PROTECT, to="documents.source"),
                ),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("owner", "sha256"), name="archive_original")],
            },
        ),
    ]
