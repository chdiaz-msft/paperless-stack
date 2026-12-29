import uuid
from collections.abc import Iterable
from typing import Never

from django.conf import settings
from django.db import models
from django.db.models.base import ModelBase
from typing_extensions import override

from . import ap_exception_models, ap_repeat_models  # noqa: F401 -- register AP models during Django model discovery


class Record(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class Batch(Record):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    def __str__(self) -> str:
        return f"Batch {self.pk}"


class Source(Record):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    viewers = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="shared_sources")
    filename = models.TextField()
    sha256 = models.CharField(max_length=64)
    data = models.BinaryField()
    analysis = models.JSONField(default=list)
    revision = models.PositiveIntegerField(default=0)
    state = models.CharField(max_length=32, default="Received", db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    lease = models.DateTimeField(null=True)
    error = models.TextField(blank=True)
    # Worker progress for the live intake view: {"stage", "done", "total"}.
    progress = models.JSONField(default=dict, db_default={})

    class Meta:
        constraints = (models.UniqueConstraint(fields=["owner", "sha256"], name="owned_source"),)

    def __str__(self) -> str:
        return self.filename


class Upload(Record):
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="uploads")
    filename = models.TextField()
    source = models.ForeignKey(Source, on_delete=models.PROTECT, null=True)
    outcome = models.TextField()

    def __str__(self) -> str:
        return f"{self.filename}: {self.outcome}"


class Archive(Record):
    """A charged reservation; receipt is set only after both copies verify."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64)
    filename = models.TextField()
    size = models.PositiveBigIntegerField()
    pages = models.PositiveIntegerField()
    attempts = models.PositiveIntegerField(default=0)
    receipt = models.OneToOneField(Source, null=True, on_delete=models.PROTECT)

    class Meta:
        constraints = (models.UniqueConstraint(fields=["owner", "sha256"], name="archive_original"),)

    def __str__(self) -> str:
        return f"Archive {self.pk}"


class HostingBudget(models.Model):
    month = models.DateField()
    pages = models.PositiveIntegerField(default=0)
    original_bytes = models.PositiveBigIntegerField(default=0)
    requests = models.PositiveIntegerField(default=0)
    downloads = models.PositiveIntegerField(default=0)
    egress = models.PositiveBigIntegerField(default=0)
    projected_usd = models.DecimalField(max_digits=14, decimal_places=6)
    paused = models.BooleanField(default=True)
    restricted = models.BooleanField(default=False)

    def __str__(self) -> str:
        return f"Hosting budget {self.month}"


class VendorAlias(models.Model):
    alias = models.TextField(unique=True)
    canonical = models.TextField()

    def __str__(self) -> str:
        return f"{self.alias} -> {self.canonical}"


class Document(Record):
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="documents")
    active = models.BooleanField(default=True)
    revision = models.PositiveIntegerField(default=1)
    grouping_revision = models.PositiveIntegerField(default=1)
    group_position = models.PositiveIntegerField(default=0)
    extraction_issues = models.JSONField(default=list)
    pages = models.JSONField(default=list)
    state = models.CharField(max_length=32, default="Needs review", db_index=True)
    doc_type = models.CharField(max_length=64, blank=True)
    headers = models.JSONField(default=dict)
    evidence = models.JSONField(default=dict)
    issues = models.JSONField(default=list)
    candidate = models.JSONField(null=True)
    vendor = models.TextField(blank=True, db_index=True)
    doc_date = models.DateField(null=True, db_index=True)
    total_amount = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    sync_state = models.TextField(default="Local only")
    paperless_id = models.PositiveIntegerField(null=True)

    def __str__(self) -> str:
        return f"{self.doc_type or 'Document'} {self.pk} (pages {self.pages})"


class Projection(Record):
    document = models.ForeignKey(Document, on_delete=models.PROTECT)
    revision = models.PositiveIntegerField()
    task_id = models.TextField(blank=True)
    state = models.TextField(default="Pending")
    error = models.TextField(blank=True)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = (models.UniqueConstraint(fields=["document", "revision"], name="one_projection"),)

    def __str__(self) -> str:
        return f"Projection of {self.document_id} r{self.revision}: {self.state}"


class POReference(models.Model):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="links")
    key = models.CharField(max_length=128, db_index=True)
    page = models.PositiveIntegerField(null=True)
    origin = models.CharField(max_length=24, default="unknown")
    reviewed = models.BooleanField(default=False)

    class Meta:
        constraints = (models.UniqueConstraint(fields=["document", "key"], name="one_po_link"),)

    def __str__(self) -> str:
        return f"{self.key} on {self.document_id}"


class Line(Record):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="lines")
    run = models.ForeignKey("Run", on_delete=models.PROTECT, null=True)
    position = models.PositiveIntegerField()
    page = models.PositiveIntegerField()
    pages = models.JSONField(default=list)
    evidence = models.JSONField(default=dict)
    overrides = models.JSONField(default=list)
    parents = models.JSONField(default=list)
    reviewed = models.BooleanField(default=False)
    cells = models.JSONField()
    ordered_quantity = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    picked_quantity = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    shipped_quantity = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    backordered_quantity = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    invoiced_quantity = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    unit_price = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    discount_percent = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    discount_amount = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    line_amount = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    line_weight = models.DecimalField(max_digits=24, decimal_places=8, null=True)
    search_text = models.TextField(blank=True)

    class Meta:
        ordering = ("position",)
        constraints = (models.UniqueConstraint(fields=["document", "position"], name="line_order"),)

    def __str__(self) -> str:
        return f"Line {self.position} of {self.document_id}"


class RunQuerySet(models.QuerySet["Run"]):
    @override
    def update(self, **kwargs: object) -> Never:
        raise ValueError("Extraction runs are immutable.")

    @override
    def delete(self) -> Never:
        raise ValueError("Extraction runs are immutable.")


class Run(Record):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="runs")
    version = models.TextField()
    result = models.JSONField()

    objects = RunQuerySet.as_manager()

    def __str__(self) -> str:
        return f"Run {self.version} for {self.document_id}"

    @override
    def save(
        self,
        *,
        force_insert: bool | tuple[ModelBase, ...] = False,
        force_update: bool = False,
        using: str | None = None,
        update_fields: Iterable[str] | None = None,
    ) -> None:
        if not self._state.adding:
            raise ValueError("Extraction runs are immutable.")
        super().save(force_insert=True, force_update=force_update, using=using, update_fields=update_fields)

    @override
    def delete(self, using: str | None = None, keep_parents: bool = False) -> Never:
        raise ValueError("Extraction runs are immutable.")


class Event(Record):
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="events")
    document = models.ForeignKey(Document, on_delete=models.PROTECT, null=True)
    actor = models.TextField()
    action = models.TextField()
    before = models.JSONField(null=True)
    after = models.JSONField(null=True)

    def __str__(self) -> str:
        return f"{self.action} by {self.actor}"
