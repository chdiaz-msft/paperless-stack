from django.conf import settings
from django.db import models


class RepeatDecision(models.Model):
    class Outcome(models.TextChoices):
        DUPLICATE = "duplicate", "Duplicate"
        CORRECTION = "correction", "Correction"
        DISTINCT = "not_duplicate", "Not duplicate"

    first = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="+")
    second = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="+")
    first_revision = models.PositiveIntegerField()
    second_revision = models.PositiveIntegerField()
    outcome = models.CharField(max_length=16, choices=Outcome)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reviewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = (
            models.CheckConstraint(condition=models.Q(first__lt=models.F("second")), name="repeat_canonical_order"),
            models.UniqueConstraint(
                fields=("first", "second", "first_revision", "second_revision"), name="repeat_pair_revision"
            ),
        )

    def __str__(self) -> str:
        return f"{self.first_id} / {self.second_id}: {self.get_outcome_display()}"
