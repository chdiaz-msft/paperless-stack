import uuid

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("documents", "0009_archive")]

    operations = [
        migrations.CreateModel(
            name="ModelJob",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("grouping", models.CharField(max_length=64)),
                ("revision", models.PositiveIntegerField()),
                ("prompt", models.CharField(max_length=64)),
                ("kind", models.CharField(blank=True, max_length=64)),
                ("state", models.CharField(db_index=True, default="Pending", max_length=16)),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("available", models.DateTimeField(default=django.utils.timezone.now)),
                ("lease", models.DateTimeField(null=True)),
                ("error", models.CharField(blank=True, max_length=32)),
                (
                    "document",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="model_jobs", to="documents.document"
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("document", "grouping", "revision", "prompt"), name="one_model_job"
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("state", "Running")), fields=("state",), name="one_model_call"
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ModelAttempt",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("input_tokens", models.PositiveIntegerField(null=True)),
                ("cached_tokens", models.PositiveIntegerField(null=True)),
                ("output_tokens", models.PositiveIntegerField(null=True)),
                ("reasoning_tokens", models.PositiveIntegerField(null=True)),
                ("estimated_usd", models.DecimalField(decimal_places=10, max_digits=18, null=True)),
                (
                    "job",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="usage", to="documents.modeljob"
                    ),
                ),
            ],
        ),
    ]
