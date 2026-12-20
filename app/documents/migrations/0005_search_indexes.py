from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("documents", "0004_structured_rows")]

    operations = [
        TrigramExtension(),
        migrations.RunSQL(
            """
            CREATE INDEX doc_active_page ON documents_document (created_at DESC, id) WHERE active;
            CREATE INDEX doc_active_amount ON documents_document (total_amount) WHERE active;
            CREATE INDEX doc_active_type ON documents_document (upper(doc_type)) WHERE active;
            CREATE INDEX doc_active_vendor ON documents_document USING gin (upper(vendor) gin_trgm_ops) WHERE active;
            CREATE INDEX doc_active_headers ON documents_document USING gin (headers jsonb_path_ops) WHERE active;
            CREATE INDEX doc_active_issues ON documents_document USING gin (issues jsonb_path_ops) WHERE active;
            CREATE INDEX line_product_lookup ON documents_line
                USING gin (upper(cells ->> 'INTERNAL_PRODUCT_NUMBER') gin_trgm_ops);
            CREATE INDEX line_vendor_item_lookup ON documents_line
                USING gin (upper(cells ->> 'VENDOR_ITEM_NUMBER') gin_trgm_ops);
            """,
            """
            DROP INDEX line_vendor_item_lookup, line_product_lookup, doc_active_issues, doc_active_headers,
                       doc_active_vendor, doc_active_type, doc_active_amount, doc_active_page;
            """,
        ),
    ]
