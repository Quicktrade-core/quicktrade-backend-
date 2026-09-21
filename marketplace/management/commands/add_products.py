# marketplace/management/commands/add_products.py
"""
Create categories and seed ~250 products, uploading images to Cloudinary.

Usage:
    python manage.py add_products
    python manage.py add_products --count 250
    python manage.py add_products --seller uchimevictor797@gmail.com
    python manage.py add_products --wipe-first
    python manage.py add_products --skip-images      (fast, no Cloudinary)
"""

import io
import random
import time
import urllib.request

import cloudinary.uploader
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import User
from marketplace.models import Category, Listing
from user_profiles.models import Profile


DEFAULT_SELLER_EMAIL = "uchimevictor797@gmail.com"


# ---------------------------------------------------------------------------
# Categories to ensure exist
# ---------------------------------------------------------------------------

CATEGORY_META = {
    "watches":  {"name": "Watches",  "order": 10, "price": (15000,    850000)},
    "cars":     {"name": "Cars",     "order": 20, "price": (2500000,  45000000)},
    "shoes":    {"name": "Shoes",    "order": 30, "price": (12000,    250000)},
    "bags":     {"name": "Bags",     "order": 40, "price": (8000,     180000)},
    "phones":   {"name": "Phones",   "order": 50, "price": (45000,    950000)},
    "glasses":  {"name": "Glasses",  "order": 60, "price": (5000,     95000)},
    "cloths":   {"name": "Cloths",   "order": 70, "price": (5000,     85000)},
    "snacks":   {"name": "Snacks",   "order": 80, "price": (1000,     15000)},
}


# ---------------------------------------------------------------------------
# Product name pools per category
# ---------------------------------------------------------------------------

PRODUCT_POOLS = {
    "watches": [
        "Rolex Submariner", "Rolex Datejust", "Omega Seamaster", "Omega Speedmaster",
        "Seiko 5 Sports", "Seiko Presage", "Casio G-Shock", "Casio Edifice",
        "Tissot PRX", "Tissot Le Locle", "Fossil Chronograph", "Michael Kors Runway",
        "Apple Watch Series 9", "Apple Watch SE", "Samsung Galaxy Watch 6",
        "Huawei Watch GT 4", "Garmin Forerunner 265", "Fitbit Versa 4",
        "Longines HydroConquest", "Tag Heuer Carrera", "Citizen Eco-Drive",
        "Bulova Precisionist", "Hamilton Khaki Field", "Orient Bambino",
        "Invicta Pro Diver", "Movado Museum", "Guess Analog", "DW Classic",
        "Skagen Grenen", "Timex Weekender", "Timex Expedition", "Nixon Sentry",
        "MVMT Chrono", "Diesel Mega Chief", "Armani Exchange",
        "Hublot Big Bang Replica", "AP Royal Oak Replica", "Patek Nautilus Replica",
        "Breitling Navitimer Replica", "Panerai Luminor Replica",
    ],
    "cars": [
        "Toyota Corolla", "Toyota Camry", "Toyota RAV4", "Toyota Hilux",
        "Toyota Land Cruiser", "Toyota Sienna", "Toyota Highlander",
        "Honda Civic", "Honda Accord", "Honda CR-V", "Honda Pilot",
        "Lexus RX 350", "Lexus ES 350", "Lexus GX 460", "Lexus LX 570",
        "Mercedes C300", "Mercedes E350", "Mercedes GLE", "Mercedes G-Wagon",
        "BMW 3 Series", "BMW 5 Series", "BMW X3", "BMW X5",
        "Audi A4", "Audi Q5", "Audi Q7",
        "Kia Sportage", "Kia Sorento", "Kia Rio",
        "Hyundai Elantra", "Hyundai Tucson", "Hyundai Santa Fe",
        "Nissan Altima", "Nissan Rogue", "Nissan Pathfinder",
        "Ford Explorer", "Ford Edge", "Ford F-150", "Ford Ranger",
        "Mazda CX-5", "Mazda CX-9", "Subaru Outback", "Subaru Forester",
        "Volkswagen Tiguan", "Volkswagen Golf", "Volvo XC90",
    ],
    "shoes": [
        "Nike Air Force 1", "Nike Air Max 270", "Nike Air Max 90",
        "Nike Dunk Low", "Nike Jordan 1", "Nike Jordan 4", "Nike React Infinity",
        "Nike Pegasus 40", "Nike Blazer Mid",
        "Adidas Ultraboost", "Adidas NMD R1", "Adidas Stan Smith",
        "Adidas Superstar", "Adidas Samba", "Adidas Gazelle",
        "New Balance 550", "New Balance 990", "New Balance 574", "New Balance 1080",
        "Puma Suede Classic", "Puma RS-X", "Puma Clyde",
        "Vans Old Skool", "Vans Sk8-Hi", "Vans Slip-On",
        "Converse Chuck 70", "Converse All Star",
        "Reebok Classic Leather", "Reebok Club C 85",
        "Asics Gel-Kayano", "Asics Gel-Nimbus",
        "Hoka Clifton", "Hoka Bondi", "Brooks Ghost", "Brooks Adrenaline GTS",
        "Salomon Speedcross", "Salomon XT-6", "Merrell Moab",
        "Timberland 6-inch", "Dr. Martens 1460", "Clarks Desert Boot",
        "Clarks Wallabee", "Birkenstock Arizona", "Crocs Classic",
        "Balenciaga Triple S Replica", "Gucci Ace Replica", "LV Trainer Replica",
    ],
    "bags": [
        "Leather Tote Bag", "Canvas Backpack", "Mini Crossbody Purse",
        "Travel Duffel Bag", "Laptop Briefcase", "Gucci Marmont Replica",
        "Balenciaga City Bag", "MK Jet Set Tote", "School Backpack Kids",
        "Gym Duffel Bag", "Waist Bag", "Drawstring Bag", "Laptop Sleeve 15in",
        "Herschel Little America", "Fjallraven Kanken", "North Face Borealis",
        "Patagonia Black Hole", "Samsonite Spinner", "Rimowa Replica",
        "Longchamp Le Pliage", "Chanel Classic Flap Replica", "Hermes Birkin Replica",
        "LV Neverfull Replica", "Prada Nylon Backpack", "Saint Laurent Loulou Replica",
        "Dior Saddle Replica", "Fendi Baguette Replica", "Celine Luggage Tote Replica",
        "Bottega Veneta Pouch", "Givenchy Antigona Replica",
        "Kate Spade Tote", "Coach Tabby Shoulder Bag", "Ted Baker Backpack",
        "Tumi Alpha Briefcase", "Briggs & Riley Cabin", "Away Bigger Carry-On",
        "MCM Stark Backpack", "Supreme Shoulder Bag", "Nike Brasilia Backpack",
        "Adidas Classic Backpack", "Under Armour Hustle", "Puma Phase Backpack",
        "Jansport Superbreak", "Eastpak Padded Pak'r", "Kipling Seoul Backpack",
    ],
    "phones": [
        "iPhone 15 Pro Max", "iPhone 15", "iPhone 14 Pro", "iPhone 14",
        "iPhone 13", "iPhone 12", "iPhone 11",
        "Samsung Galaxy S24 Ultra", "Samsung Galaxy S24", "Samsung Galaxy S23",
        "Samsung Galaxy S22", "Samsung Galaxy A54", "Samsung Galaxy Z Fold 5",
        "Samsung Galaxy Note 20",
        "Google Pixel 8 Pro", "Google Pixel 8", "Google Pixel 7",
        "Tecno Camon 20", "Tecno Spark 10", "Tecno Phantom X",
        "Infinix Hot 30", "Infinix Note 30", "Infinix Zero 30",
        "Xiaomi Redmi Note 12", "Xiaomi Redmi 13C", "Xiaomi 13 Pro",
        "Oppo Reno 8", "Oppo A78", "Oppo Find X6",
        "Huawei Nova 11", "Huawei P60", "Huawei Mate 50",
        "OnePlus 11", "OnePlus Nord 3", "OnePlus 10 Pro",
        "Vivo V27", "Vivo Y36", "Vivo X90",
        "Realme GT 5", "Realme 11 Pro", "Realme C55",
    ],
    "glasses": [
        "Aviator Sunglasses", "Blue-Light Glasses", "Round Frame Eyeglasses",
        "Sports Wraparound Shades", "Ray-Ban Clubmaster", "Cat-Eye Sunglasses",
        "Reading Glasses +1.5", "Photochromic Lens",
        "Ray-Ban Wayfarer", "Ray-Ban Aviator", "Oakley Holbrook",
        "Oakley Frogskins", "Gucci Oversized Sunglasses", "Prada Cat-Eye",
        "Tom Ford Square Frame", "Dior So Real", "Fendi Roma",
        "Persol PO0714", "Carrera Aviator", "Police SPL",
        "Dolce & Gabbana DG", "Versace Medusa", "Burberry Check",
        "Coach HC Round", "Michael Kors Cat-Eye",
        "Zara Round Metal", "H&M Tortoise Shell", "ASOS Chunky Frame",
        "Warby Parker Percey", "Warby Parker Haskell",
        "Gentle Monster Absente", "Gentle Monster Dreamer",
        "Dior Homme Black Tie", "Cartier Santos Sunglasses",
        "Chanel Round Frame", "Hermes Metal Frame",
        "Bvlgari Serpenti", "Montblanc Square",
        "Ferragamo Retro", "Givenchy GV",
    ],
    "cloths": [
        "Mens Slim-Fit Shirt", "Womens Ankara Gown", "Denim Jacket",
        "Chino Trousers", "Hoodie Sweatshirt", "Polo Shirt",
        "Kaftan Men", "Agbada Set", "Wrap Dress", "Bodycon Dress",
        "Joggers", "Cargo Pants", "Blazer Men", "Pencil Skirt",
        "Tank Top Pack", "Graphic Tee", "V-Neck Tee", "Long Sleeve Tee",
        "Flannel Shirt", "Oxford Shirt", "Linen Shirt", "Henley Shirt",
        "Bomber Jacket", "Leather Jacket", "Puffer Jacket",
        "Cardigan", "Pullover Sweater", "Turtleneck",
        "Chinos Khaki", "Jeans Slim", "Jeans Straight", "Jeans Skinny",
        "Shorts Casual", "Shorts Sports", "Leggings",
        "Midi Skirt", "Maxi Skirt", "Pleated Skirt",
        "Sundress", "Shift Dress", "Wrap Skirt Dress",
        "Crop Top", "Blouse Silk", "Blouse Cotton",
        "Tracksuit Set", "Yoga Set", "Swim Trunks",
        "Kimono Robe", "Bathrobe",
    ],
    "snacks": [
        "Roasted Cashew Nuts 500g", "Chocolate Chip Cookies", "Plantain Chips 200g",
        "Mixed Fruit Granola", "Chin Chin 400g",
        "Groundnut Pack 500g", "Popcorn Pack", "Kuli Kuli 200g",
        "Peanuts Honey Roasted", "Chocolate Bar", "Gummy Bears 300g",
        "Biscuit Family Pack", "Pringles Original", "Pringles Sour Cream",
        "Lays Classic", "Lays BBQ", "Doritos Nacho",
        "Snickers Bar", "Mars Bar", "KitKat", "Twix",
        "Cadbury Dairy Milk", "Lindt Dark", "Ferrero Rocher",
        "Oreo Pack", "Bourbon Biscuits", "Digestive Biscuits",
        "Nutella Jar 400g", "Peanut Butter Jar", "Honey Jar",
        "Granola Bar", "Protein Bar", "Energy Bar",
        "Tiger Nuts", "Sunflower Seeds", "Pumpkin Seeds",
        "Dried Mango", "Dried Apricots", "Raisins Pack",
        "Beef Jerky", "Turkey Jerky", "Sausage Roll",
        "Meat Pie", "Puff Puff", "Buns",
        "Ice Cream Tub", "Frozen Yogurt", "Chocolate Ice Cream",
        "Ketchup Pack", "Mayonnaise Pack",
    ],
}


BRAND_SUFFIXES = [
    "Classic", "Pro", "Elite", "Premium", "Limited", "Signature",
    "Deluxe", "Standard", "Sport", "Urban", "Vintage", "Modern",
]


# Generic Cloudinary source images per category.
# Replace with better ones later; these are just for a working demo.
# We use loremflickr (keyword-aware), so a "watch" query returns a watch photo.
CATEGORY_IMAGE_KEYWORDS = {
    "watches":  "watch",
    "cars":     "car",
    "shoes":    "shoes",
    "bags":     "bag",
    "phones":   "smartphone",
    "glasses":  "sunglasses",
    "cloths":   "clothing",
    "snacks":   "snack",
}


# ---------------------------------------------------------------------------
# Image helpers
# ---------------------------------------------------------------------------

def fetch_remote_image(url: str, timeout: int = 30) -> bytes | None:
    """Download an image and return raw bytes, or None on failure."""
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


def upload_to_cloudinary(image_bytes: bytes, folder: str = "quicktrade/products") -> dict:
    """
    Upload bytes to Cloudinary. Returns:
      { "success": True, "url": "...", "public_id": "..." }
      or { "success": False, "error": "..." }
    """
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


def source_image_url(category_slug: str, seed: int) -> str:
    """
    Return a remote image URL for a given category + seed.
    Using LoremFlickr so the images roughly match the category.
    """
    kw = CATEGORY_IMAGE_KEYWORDS.get(category_slug, "product")
    # lock= keeps the same image per seed, so re-runs are stable
    return f"https://loremflickr.com/600/600/{kw}?lock={seed}"


# ---------------------------------------------------------------------------
# Command
# ---------------------------------------------------------------------------

class Command(BaseCommand):
    help = "Create categories + ~250 products, uploading images to Cloudinary."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=250,
                            help="Total products to create (default: 250).")
        parser.add_argument("--seller", type=str, default=DEFAULT_SELLER_EMAIL,
                            help="Email of the seller that will own the products.")
        parser.add_argument("--wipe-first", action="store_true",
                            help="Delete this seller's existing listings first.")
        parser.add_argument("--skip-images", action="store_true",
                            help="Skip Cloudinary uploads (fast, no images).")

    @transaction.atomic
    def handle(self, *args, **options):
        count = options["count"]
        seller_email = options["seller"]
        skip_images = options["skip_images"]

        self.stdout.write(self.style.WARNING("=" * 60))
        self.stdout.write(self.style.WARNING("SEEDING PRODUCTS + CATEGORIES"))
        self.stdout.write(self.style.WARNING("=" * 60))

        # ---- seller ----
        try:
            seller = User.objects.get(email=seller_email)
        except User.DoesNotExist:
            self.stdout.write(self.style.ERROR(
                f"Seller '{seller_email}' not found. Create it first."
            ))
            return
        Profile.objects.get_or_create(user=seller)
        self.stdout.write(f"Seller: {seller.email}")

        # ---- categories ----
        categories = {}
        for slug, meta in CATEGORY_META.items():
            cat, created = Category.objects.get_or_create(
                slug=slug,
                defaults={
                    "name": meta["name"],
                    "order": meta["order"],
                    "is_active": True,
                },
            )
            if not created and not cat.is_active:
                cat.is_active = True
                cat.save(update_fields=["is_active"])
            categories[slug] = cat
            self.stdout.write(f"Category: {cat.name} (slug={cat.slug}, order={cat.order})")

        # ---- optional wipe ----
        if options["wipe_first"]:
            deleted, _ = Listing.objects.filter(seller=seller).delete()
            self.stdout.write(self.style.WARNING(
                f"Deleted {deleted} existing listings for {seller.email}"
            ))

        # ---- plan the products ----
        cat_slugs = list(CATEGORY_META.keys())
        per_cat = count // len(cat_slugs)
        remainder = count - per_cat * len(cat_slugs)

        planned = []  # (slug, title, description, price)
        for i, slug in enumerate(cat_slugs):
            n = per_cat + (1 if i < remainder else 0)
            pool = PRODUCT_POOLS[slug]
            low, high = CATEGORY_META[slug]["price"]

            for j in range(n):
                base_title = pool[j % len(pool)]
                cycle = j // len(pool)
                if cycle == 0:
                    title = base_title
                else:
                    suffix = BRAND_SUFFIXES[(cycle - 1) % len(BRAND_SUFFIXES)]
                    title = f"{base_title} {suffix}"

                # Deterministic price so re-runs are stable
                rnd = random.Random(f"{slug}-{title}")
                price = rnd.randint(low, high)

                description = f"{base_title}. Brand new, ready to ship."
                planned.append((slug, title, description, price))

        # ---- create listings (image upload per item) ----
        created = 0
        skipped = 0
        image_ok = 0
        image_fail = 0

        for idx, (slug, title, description, price) in enumerate(planned, start=1):
            # skip if seller already has this title
            if Listing.objects.filter(seller=seller, title=title).exists():
                skipped += 1
                continue

            listing = Listing.objects.create(
                seller=seller,
                title=title,
                description=description,
                price=Decimal(str(price)),
                category=categories[slug],
                x=6.5244,
                y=3.3792,
                available_now=True,
                seller_rating=(seller.trust_rating or 95.0) / 20,
                seller_integrity=seller.trust_rating or 95.0,
                hashtags=["#" + slug, "#" + title.split()[0].lower()],
            )

            # ---- image handling ----
            if not skip_images:
                try:
                    src_url = source_image_url(slug, seed=idx)
                    self.stdout.write(f"[{idx:03d}/{len(planned)}] {title}  <-  {src_url}")

                    raw = fetch_remote_image(src_url, timeout=20)
                    if raw:
                        result = upload_to_cloudinary(raw, folder="quicktrade/products")
                        if result["success"]:
                            listing.image_public_id = result["public_id"]
                            listing.image = result["url"]
                            listing.save(update_fields=["image_public_id", "image"])
                            image_ok += 1
                        else:
                            image_fail += 1
                            self.stdout.write(self.style.WARNING(
                                f"    ! Cloudinary upload failed: {result['error']}"
                            ))
                    else:
                        image_fail += 1
                except Exception as e:
                    image_fail += 1
                    self.stdout.write(self.style.WARNING(f"    ! image error: {e}"))

                # small delay to be polite to the image host
                time.sleep(0.15)
            else:
                self.stdout.write(f"[{idx:03d}/{len(planned)}] {title}  (no image)")

            created += 1

        # ---- report ----
        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(
            f"Done. Created: {created}  Skipped: {skipped}"
        ))
        if not skip_images:
            self.stdout.write(f"Images uploaded: {image_ok}  Failed: {image_fail}")
        self.stdout.write(f"Total listings in DB: {Listing.objects.count()}")
        self.stdout.write("Per category:")
        for slug, cat in categories.items():
            self.stdout.write(f"  {cat.name:10s}: {cat.listings.count()}")