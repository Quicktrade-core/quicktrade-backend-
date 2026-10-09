# scripts/check_category_images.py
"""
Diagnose why category images aren't showing.

Usage:
    python manage.py shell < scripts/check_category_images.py
"""

import os
import sys
import urllib.request
from pathlib import Path

# Allow this to work when piped into shell
sys.path.insert(0, os.getcwd())


def run():
    print("=" * 70)
    print("CATEGORY IMAGE DIAGNOSTIC")
    print("=" * 70)

    # ----------------------------------------------------------------
    # 1. Check environment variables
    # ----------------------------------------------------------------
    print("\n[1] Environment variables")
    print("-" * 70)

    required = [
        "CLOUDINARY_CLOUD_NAME",
        "CLOUDINARY_API_KEY",
        "CLOUDINARY_API_SECRET",
    ]

    missing = []
    for key in required:
        val = os.getenv(key)
        if val:
            masked = val[:4] + "..." + val[-4:] if len(val) > 8 else val
            print(f"  ✅ {key} = {masked}")
        else:
            print(f"  ❌ {key} is NOT SET")
            missing.append(key)

    if missing:
        print(f"\n  ⚠️  Missing: {', '.join(missing)}")
        print("     Add these to .env or Render environment.")
        print("     Script cannot continue without them.")
        return

    # ----------------------------------------------------------------
    # 2. Check Django settings picked them up
    # ----------------------------------------------------------------
    print("\n[2] Django settings")
    print("-" * 70)

    from django.conf import settings
    print(f"  CLOUDINARY_CLOUD_NAME = {getattr(settings, 'CLOUDINARY_CLOUD_NAME', 'NOT SET')}")
    print(f"  CLOUDINARY_API_KEY    = {'SET' if getattr(settings, 'CLOUDINARY_API_KEY', None) else 'NOT SET'}")
    print(f"  DEFAULT_FILE_STORAGE  = {getattr(settings, 'DEFAULT_FILE_STORAGE', 'NOT SET')}")

    # ----------------------------------------------------------------
    # 3. Check Cloudinary config is active
    # ----------------------------------------------------------------
    print("\n[3] Cloudinary client config")
    print("-" * 70)

    try:
        import cloudinary
        cfg = cloudinary.config()
        print(f"  cloud_name: {cfg.cloud_name or 'NOT SET'}")
        print(f"  api_key:    {'SET' if cfg.api_key else 'NOT SET'}")
        print(f"  api_secret: {'SET' if cfg.api_secret else 'NOT SET'}")
    except Exception as e:
        print(f"  ❌ Failed: {e}")
        return

    # ----------------------------------------------------------------
    # 4. Check categories in DB
    # ----------------------------------------------------------------
    print("\n[4] Categories in database")
    print("-" * 70)

    from marketplace.models import Category

    cats = Category.objects.all().order_by("order")
    if not cats.exists():
        print("  ❌ No categories in database at all.")
        return

    for cat in cats:
        print(f"\n  [{cat.slug}] {cat.name}")
        print(f"    image_public_id: {cat.image_public_id or '(empty)'}")
        print(f"    image (field):   {str(cat.image)[:80] if cat.image else '(empty)'}")
        try:
            url = cat.image_url
            print(f"    image_url prop:  {url or '(None)'}")
        except Exception as e:
            print(f"    image_url prop:  ❌ ERROR: {e}")
            url = None

        # ----------------------------------------------------------------
        # 5. Try to fetch the URL
        # ----------------------------------------------------------------
        if url:
            print(f"    fetching… ", end="")
            try:
                req = urllib.request.Request(url, method="HEAD")
                with urllib.request.urlopen(req, timeout=10) as resp:
                    print(f"HTTP {resp.status}")
                    print(f"    content-type:    {resp.headers.get('Content-Type')}")
                    print(f"    content-length:  {resp.headers.get('Content-Length')}")
            except Exception as e:
                print(f"❌ FAILED: {e}")
        else:
            print(f"    ⚠️  No URL to fetch — image never uploaded.")

    # ----------------------------------------------------------------
    # Summary
    # ----------------------------------------------------------------
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)

    with_image = sum(1 for c in cats if c.image_public_id)
    total = cats.count()

    print(f"  Categories with image_public_id: {with_image}/{total}")

    if with_image == 0:
        print("\n  ➜ No images uploaded yet. Run:")
        print("      python manage.py add_category_images")
    elif with_image < total:
        print(f"\n  ➜ {total - with_image} categories still missing images. Run:")
        print("      python manage.py add_category_images")
    else:
        print("\n  ➜ All categories have image_public_id set. If they still")
        print("    don't show in the frontend, the issue is on the frontend side.")
        print("    Open DevTools → Network tab and look for failed")
        print("    res.cloudinary.com requests.")


run()