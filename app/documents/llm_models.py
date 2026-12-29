from decimal import Decimal

from django.db import models
from django.utils import timezone

from .models import Document, Record


class ModelJob(Record):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="model_jobs")
    grouping = models.CharField(max_length=64)
    revision = models.PositiveIntegerField()
    prompt = models.CharField(max_length=64)
    kind = models.CharField(max_length=64, blank=True)
    state = models.CharField(max_length=16, default="Pending", db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    available = models.DateTimeField(default=timezone.now)
    lease = models.DateTimeField(null=True)
    error = models.CharField(max_length=32, blank=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=["document", "grouping", "revision", "prompt"], name="one_model_job"),
            models.UniqueConstraint(fields=["state"], condition=models.Q(state="Running"), name="one_model_call"),
        )

    def __str__(self) -> str:
        return f"Model job {self.pk}: {self.state}"


class ModelAttempt(Record):
    job = models.ForeignKey(ModelJob, on_delete=models.PROTECT, related_name="usage")
    input_tokens = models.PositiveIntegerField(null=True)
    cached_tokens = models.PositiveIntegerField(null=True)
    output_tokens = models.PositiveIntegerField(null=True)
    reasoning_tokens = models.PositiveIntegerField(null=True)
    estimated_usd = models.DecimalField(max_digits=18, decimal_places=10, null=True)

    def __str__(self) -> str:
        return f"Model attempt {self.pk}"

    def meter(self, prompt: int, cached: int, completion: int, reasoning: int) -> None:
        if (
            any(type(n) is not int or n < 0 for n in (prompt, cached, completion, reasoning))
            or cached > prompt
            or reasoning > completion
        ):
            raise ValueError
        self.input_tokens, self.cached_tokens = prompt, cached
        self.output_tokens, self.reasoning_tokens = completion, reasoning
        # Planning estimate: Mini US Data Zone USD per million. Reasoning is already in completion.
        self.estimated_usd = (
            (prompt - cached) * Decimal("0.825") + cached * Decimal("0.0825") + completion * Decimal("4.95")
        ) / 1_000_000
        self.save(update_fields=["input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens", "estimated_usd"])
