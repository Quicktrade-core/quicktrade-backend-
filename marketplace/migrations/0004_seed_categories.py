# marketplace/migrations/0004_seed_categories.py
from django.db import migrations


CATEGORIES = [
    # (slug, name, order)
    ('bags',    'Bags',    1),
    ('cars',    'Cars',    2),
    ('cloths',  'Cloths',  3),
    ('glasses', 'Glasses', 4),
    ('phones',  'Phones',  5),
    ('shoes',   'Shoes',   6),
    ('snacks',  'Snacks',  7),
    ('watches', 'Watches', 8),
    ('other',   'Other',   99),
]


def seed_categories(apps, schema_editor):
    Category = apps.get_model('marketplace', 'Category')
    Listing = apps.get_model('marketplace', 'Listing')

    created = {}
    for slug, name, order in CATEGORIES:
        cat, _ = Category.objects.get_or_create(
            slug=slug,
            defaults={'name': name, 'order': order, 'is_active': True},
        )
        created[slug] = cat

    # Backfill existing listings into 'other'
    other = created['other']
    Listing.objects.filter(category__isnull=True).update(category=other)


def unseed_categories(apps, schema_editor):
    Category = apps.get_model('marketplace', 'Category')
    Listing = apps.get_model('marketplace', 'Listing')
    Listing.objects.update(category=None)
    Category.objects.filter(slug__in=[c[0] for c in CATEGORIES]).delete()


class Migration(migrations.Migration):
    dependencies = [
            ('marketplace', '0003_category_listing_marketplace_categor_6ce1fd_idx_and_more'),
        ]

    operations = [
        migrations.RunPython(seed_categories, unseed_categories),
    ]




















