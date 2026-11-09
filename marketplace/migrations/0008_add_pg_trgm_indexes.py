# marketplace/migrations/000X_add_pg_trgm_indexes.py
from django.db import migrations


def enable_pg_trgm(apps, schema_editor):
    """Enable the pg_trgm extension and add GIN indexes for fuzzy search."""
    with schema_editor.connection.cursor() as cursor:
        # Enable the extension (no-op if already enabled)
        cursor.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")

        # GIN index on title for fast fuzzy search
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS marketplace_listings_title_trgm_idx "
            "ON marketplace_listings USING gin (title gin_trgm_ops);"
        )

        # GIN index on description
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS marketplace_listings_description_trgm_idx "
            "ON marketplace_listings USING gin (description gin_trgm_ops);"
        )


def disable_pg_trgm(apps, schema_editor):
    """Reverse: drop the indexes (leave the extension installed — it may be used elsewhere)."""
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("DROP INDEX IF EXISTS marketplace_listings_title_trgm_idx;")
        cursor.execute("DROP INDEX IF EXISTS marketplace_listings_description_trgm_idx;")


class Migration(migrations.Migration):

    dependencies = [
        # ⚠️ REPLACE with whatever Django just generated — likely
        # ('marketplace', '0007_add_tickets_category')
        ('marketplace', '0007_add_tickets_category'),
    ]

    operations = [
        migrations.RunPython(enable_pg_trgm, disable_pg_trgm),
    ]