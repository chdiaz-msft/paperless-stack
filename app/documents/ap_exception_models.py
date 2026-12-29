import uuid

from django.core.validators import MinValueValidator
from django.db import models


class APException(models.Model):
    class Reason(models.TextChoices):
        PRICE = "price", "Price difference"
        SHORTAGE = "shortage", "Quantity or shortage"
        CREDIT = "credit", "Outstanding credit"
        MISSING_PO = "missing_po", "Missing purchase order"
        OTHER = "other", "Other"

    class Outcome(models.TextChoices):
        ADDRESSED = "addressed", "Issue addressed"
        EXPECTED = "expected", "Expected difference"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="ap_exceptions")
    reason = models.CharField(max_length=24, choices=Reason)
    details = models.TextField(max_length=4000)
    owner = models.CharField(max_length=150)
    follow_up = models.DateField(db_index=True)
    disputed_amount = models.DecimalField(
        max_digits=24, decimal_places=8, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    currency = models.CharField(max_length=3, blank=True)
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    opened_by = models.CharField(max_length=150)
    resolved_at = models.DateTimeField(null=True, blank=True, db_index=True)
    outcome = models.CharField(max_length=16, choices=Outcome, blank=True)

    def __str__(self) -> str:
        return f"{self.get_reason_display()} on invoice {self.invoice_id}"

    @property
    def amount_display(self) -> str:
        if self.disputed_amount is None:
            return "Not specified"
        whole, _, fraction = format(self.disputed_amount, "f").partition(".")
        return f"{self.currency} {whole}.{fraction.rstrip('0').ljust(2, '0')}"


class APExceptionNote(models.Model):
    exception = models.ForeignKey(APException, on_delete=models.CASCADE, related_name="notes")
    revision = models.PositiveIntegerField()
    actor = models.CharField(max_length=150)
    created_at = models.DateTimeField(auto_now_add=True)
    text = models.TextField(max_length=4000)

    class Meta:
        ordering = ("-revision",)
        constraints = (
            models.UniqueConstraint(fields=["exception", "revision"], name="one_ap_exception_note_revision"),
        )

    def __str__(self) -> str:
        return f"Note by {self.actor} on exception {self.exception_id}"
