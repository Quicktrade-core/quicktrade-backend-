# marketplace/management/commands/attach_ticket_images.py
"""
Attach local image files to existing ticket listings.

Looks for images in a folder at the project root (default: "picture/").

Usage:
    python manage.py attach_ticket_images
    python manage.py attach_ticket_images --folder picture
    python manage.py attach_ticket_images --force
"""

import os
from pathlib import Path

import cloudinary.uploader
from django.conf import settings
from django.core.management.base import BaseCommand

from marketplace.models import Listing


# Maps filename (lowercased, no extension) -> ticket title in the DB.
# Edit if your ticket titles differ.
IMAGE_TO_TICKET = {
    "afronation 1": "Afro Nation Beach Party",
    "detty december": "Detty December Gala Night",
    "lagos music": "Lagos Music Fest 2026",
}


def upload_image_to_cloudinary(local_path: Path):
    """Upload a local image file to Cloudinary, return {success, url, public_id}."""
    try:
        with open(local_path, "rb") as f:
            result = cloudinary.uploader.upload(
                f,
                folder="quicktrade/tickets",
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
    help = "Attach images from a local folder to existing ticket listings."

    def add_arguments(self, parser):
        parser.add_argument(
            "--folder",
            type=str,
            default="pictures",
            help="Folder at project root containing images (default: picture).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Re-upload even if the ticket already has an image.",
        )

    def handle(self, *args, **options):
        folder_name = options["folder"]
        force = options["force"]

        base_dir = Path(settings.BASE_DIR)
        images_dir = base_dir / folder_name

        self.stdout.write(self.style.WARNING("=" * 60))
        self.stdout.write(self.style.WARNING("ATTACH TICKET IMAGES"))
        self.stdout.write(self.style.WARNING("=" * 60))
        self.stdout.write(f"Looking in: {images_dir}")
        self.stdout.write("")

        if not images_dir.exists() or not images_dir.is_dir():
            self.stdout.write(self.style.ERROR(
                f"Folder not found: {images_dir}\n"
                f"Create it at the project root and drop the images in."
            ))
            return

        # Find all images in the folder
        image_exts = {".jpg", ".jpeg", ".jfif", ".png", ".webp"}
        files = [p for p in images_dir.iterdir() if p.is_file() and p.suffix.lower() in image_exts]

        if not files:
            self.stdout.write(self.style.ERROR(f"No images found in {images_dir}"))
            return

        self.stdout.write(f"Found {len(files)} image(s):")
        for f in files:
            self.stdout.write(f"  - {f.name}")
        self.stdout.write("")

        updated = 0
        skipped = 0
        failed = 0
        unmatched = []

        for img_path in files:
            # Match on filename without extension, lowercased
            stem = img_path.stem.lower().strip()
            ticket_title = IMAGE_TO_TICKET.get(stem)

            if not ticket_title:
                self.stdout.write(self.style.WARNING(
                    f"  {img_path.name}: no mapping for '{stem}' — skipping"
                ))
                unmatched.append(img_path.name)
                skipped += 1
                continue

            # Find the ticket listing
            listing = Listing.objects.filter(
                type="ticket", title=ticket_title
            ).first()

            if not listing:
                self.stdout.write(self.style.WARNING(
                    f"  {img_path.name}: no ticket listing titled '{ticket_title}' — skipping"
                ))
                unmatched.append(img_path.name)
                skipped += 1
                continue

            if listing.image_public_id and not force:
                self.stdout.write(f"  {img_path.name}: '{ticket_title}' already has image — skipping")
                skipped += 1
                continue

            self.stdout.write(f"  {img_path.name}  ->  '{ticket_title}' ({listing.id})")
            self.stdout.write(f"    uploading…")

            result = upload_image_to_cloudinary(img_path)

            if not result["success"]:
                self.stdout.write(self.style.WARNING(f"    ! upload failed: {result['error']}"))
                failed += 1
                continue

            # Optionally delete the old Cloudinary asset
            if listing.image_public_id and force:
                try:
                    cloudinary.uploader.destroy(listing.image_public_id)
                except Exception:
                    pass

            listing.image_public_id = result["public_id"]
            listing.image = result["url"]
            listing.save(update_fields=["image_public_id", "image"])

            self.stdout.write(self.style.SUCCESS(f"    ✓ {result['url']}"))
            updated += 1

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(
            f"Done. Updated: {updated}  Skipped: {skipped}  Failed: {failed}"
        ))

        if unmatched:
            self.stdout.write("")
            self.stdout.write(self.style.WARNING("Unmatched files:"))
            for name in unmatched:
                self.stdout.write(f"  - {name}")
            self.stdout.write("")
            self.stdout.write(
                "Either rename the file to match IMAGE_TO_TICKET, "
                "or edit IMAGE_TO_TICKET in this command to match your DB titles."
            )