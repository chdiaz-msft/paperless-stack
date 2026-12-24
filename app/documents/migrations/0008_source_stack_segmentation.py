from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("documents", "0007_merge_0006_line_ordering_tuple_0006_source_progress")]

    operations = [
        migrations.AddField(
            model_name="source",
            name="expected_documents",
            field=models.PositiveIntegerField(null=True),
        ),
        migrations.AddField(
            model_name="source",
            name="segmented_by",
            field=models.CharField(blank=True, max_length=16, db_default=""),
        ),
    ]
