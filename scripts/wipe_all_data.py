# scripts/wipe_all_data.py
"""
Wipe all data from the database, keeping schema/migrations intact.

Usage:
    python manage.py shell < scripts/wipe_all_data.py

WARNING: This deletes ALL users, listings, categories, deals, payments,
notifications, cart items, KYC docs, reports, follows — everything.
"""

from django.apps import apps
from django.db import connection


# Order matters: children before parents, to satisfy FKs.
# We use TRUNCATE ... CASCADE which ignores order, so this is just for display.
def run():
    print("=" * 60)
    print("WIPING ALL DATA")
    print("=" * 60)

    # 1. Confirm (safety)
    answer = input("This will DELETE ALL DATA. Type 'yes' to continue: ").strip().lower()
    if answer != "yes":
        print("Aborted.")
        return

    tables = []

    # Collect all concrete model tables EXCEPT migrations and contenttypes
    skip_apps = {"migrations"}
    skip_tables = {
        "django_migrations",
        "django_content_type",
        "auth_permission",
        "django_admin_log",
        "django_session",
    }

    for model in apps.get_models():
        app_label = model._meta.app_label
        table = model._meta.db_table

        if app_label in skip_apps:
            continue
        if table in skip_tables:
            continue
        tables.append(table)

    if not tables:
        print("No tables to wipe.")
        return

    print(f"\nFound {len(tables)} tables to truncate:")
    for t in sorted(tables):
        print(f"  - {t}")

    print("\nTruncating...")

    with connection.cursor() as cursor:
        # PostgreSQL: TRUNCATE with CASCADE handles FK order automatically
        quoted = ", ".join(f'"{t}"' for t in tables)
        cursor.execute(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE;")

    print("\n✅ All tables wiped. Sequences reset.")


run()