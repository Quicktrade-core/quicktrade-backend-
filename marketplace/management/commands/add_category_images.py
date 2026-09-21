# marketplace/management/commands/add_category_images.py
"""
Attach images to existing categories that don't have one.

Usage:
    python manage.py add_category_images
    python manage.py add_category_images --force     (re-fetch even if one exists)
    python manage.py add_category_images --slug watches  (one category only)
"""

import io
import time
import urllib.request

import cloudinary.uploader
from django.core.management.base import BaseCommand

from marketplace.models import Category


# Slug -> keyword for the image search.
# Add more slugs here as you add categories.
SLUG_KEYWORDS = {
    "watches":  "watch",
    "cars":     "car",
    "shoes":    "shoes",
    "bags":     "handbag",
    "phones":   "smartphone",
    "glasses":  "sunglasses",
    "cloths":   "clothing",
    "snacks":   "snack",
    "other":    "product",
}


def fetch_remote_image(url: str, timeout: int = 25):
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (QuickTradeSeeder)"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception as e:
        print(f"    ! fetch failed ({url}): {e}")
        return None


def upload_to_cloudinary(image_bytes: bytes, folder: str = "quicktrade/categories"):
    try:
        result = cloudinary.uploader.upload(
            io.BytesIO(image_bytes),
            folder=folder,
            resource_type="image",
            overwrite=False,
        )
        return {
            "success": True,
            "url": result.get("secure_url"),
            "public_id": result.get("public_id"),
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


class Command(BaseCommand):
    help = "Attach images to existing categories that don't have one."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true",
                            help="Re-fetch even if the category already has an image.")
        parser.add_argument("--slug", type=str, default=None,
                            help="Only process this category slug.")

    def handle(self, *args, **options):
        force = options["force"]
        only_slug = options["slug"]

        qs = Category.objects.all().order_by("order")
        if only_slug:
            qs = qs.filter(slug=only_slug)

        if not qs.exists():
            self.stdout.write(self.style.ERROR("No categories found."))
            return

        self.stdout.write(self.style.WARNING("=" * 60))
        self.stdout.write(self.style.WARNING("ADDING CATEGORY IMAGES"))
        self.stdout.write(self.style.WARNING("=" * 60))

        updated = 0
        skipped = 0
        failed = 0

        for cat in qs:
            # Skip if already has an image (unless --force)
            if cat.image_public_id and not force:
                self.stdout.write(f"  {cat.name}: already has image, skipping")
                skipped += 1
                continue

            keyword = SLUG_KEYWORDS.get(cat.slug, "product")
            # lock makes the same slug always get the same image on retries
            lock = abs(hash(cat.slug)) % 100000
            src = f"https://loremflickr.com/400/400/{keyword}?lock={lock}"

            self.stdout.write(f"  {cat.name}: fetching {src}")

            raw = fetch_remote_image(src, timeout=25)
            if not raw:
                self.stdout.write(self.style.WARNING(f"    ! no data for {cat.name}"))
                failed += 1
                continue

            result = upload_to_cloudinary(raw)
            if not result["success"]:
                self.stdout.write(self.style.WARNING(
                    f"    ! upload failed for {cat.name}: {result['error']}"
                ))
                failed += 1
                continue

            cat.image_public_id = result["public_id"]
            cat.image = result["url"]
            cat.save(update_fields=["image_public_id", "image"])

            self.stdout.write(self.style.SUCCESS(
                f"    ✓ {cat.name}: {result['url']}"
            ))
            updated += 1

            time.sleep(0.25)

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(
            f"Done. Updated: {updated}  Skipped: {skipped}  Failed: {failed}"
        ))