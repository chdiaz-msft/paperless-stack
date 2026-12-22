from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("documents", "0005_search_indexes")]

    operations = [
        migrations.AddField(
            model_name="source",
            name="progress",
            field=models.JSONField(default=dict, db_default={}),
        ),
    ]
