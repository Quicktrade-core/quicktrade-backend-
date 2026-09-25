"""
seed_prod.py
------------
Seeds 8 categories + 250 products into the database pointed to by DATABASE_URL
in .env. Tags every product to a single seller. Uploads images to Cloudinary.

SAFE / IDEMPOTENT:
  - Never deletes anything unless --cleanup-imageless is passed
  - Skips categories that already exist
  - Skips products that already exist (by seller + title)
  - Commits per-product so a crash doesn't lose progress

RUN:
    python seed_prod.py --dry-run                 # show plan, no writes
    python seed_prod.py --cleanup-imageless       # delete existing imageless rows (target seller only)
    python seed_prod.py --count 5 --skip-images   # smoke test, no images
    python seed_prod.py --count 250               # full run
"""

import argparse
import io
import json
import os
import random
import sys
import time
import urllib.parse
import urllib.request
from decimal import Decimal

import cloudinary
import cloudinary.uploader
import psycopg2
from psycopg2.extras import RealDictCursor, register_default_jsonb
from dotenv import load_dotenv

load_dotenv()


# ============================================================================
# ENV VALIDATION
# ============================================================================

def require_env():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        print("❌ DATABASE_URL is missing from .env")
        sys.exit(1)

    for key in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"):
        if not os.getenv(key):
            print(f"⚠️  {key} missing — images will be skipped.")

    return database_url


# ============================================================================
# CATEGORY / PRODUCT CONFIG
# ============================================================================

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
    ],
    "bags": [
        "Leather Tote Bag", "Canvas Backpack", "Mini Crossbody Purse",
        "Travel Duffel Bag", "Laptop Briefcase", "MK Jet Set Tote",
        "School Backpack Kids", "Gym Duffel Bag", "Waist Bag",
        "Drawstring Bag", "Laptop Sleeve 15in",
        "Herschel Little America", "Fjallraven Kanken", "North Face Borealis",
        "Patagonia Black Hole", "Samsonite Spinner",
        "Longchamp Le Pliage", "Prada Nylon Backpack",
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
    ],
}

BRAND_SUFFIXES = [
    "Classic", "Pro", "Elite", "Premium", "Limited", "Signature",
    "Deluxe", "Standard", "Sport", "Urban", "Vintage", "Modern",
]


# ============================================================================
# DB CONNECTION (uses DATABASE_URL)
# ============================================================================

def get_db(database_url):
    parsed = urllib.parse.urlparse(database_url)
    qs = dict(urllib.parse.parse_qsl(parsed.query))

    if "sslmode" not in qs:
        qs["sslmode"] = "require"

    print(f"  → DB host={parsed.hostname} db={parsed.path.lstrip('/')} "
          f"user={parsed.username} port={parsed.port or 5432} sslmode={qs['sslmode']}")

    conn = psycopg2.connect(
        dbname=parsed.path.lstrip("/"),
        user=parsed.username,
        password=urllib.parse.unquote(parsed.password or ""),
        host=parsed.hostname,
        port=parsed.port or 5432,
        sslmode=qs["sslmode"],
        connect_timeout=15,
    )

    register_default_jsonb(conn)
    return conn


# ============================================================================
# IMAGE HELPERS
# ============================================================================

# Force a plain HTTPS opener that follows redirects and sets a UA.
_OPENER = urllib.request.build_opener(
    urllib.request.HTTPRedirectHandler(),
    urllib.request.HTTPSHandler(),
)
_OPENER.addheaders = [("User-Agent", "Mozilla/5.0 (QuickTradeSeeder)")]


def init_cloudinary():
    cloudinary.config(
        cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
        api_key=os.getenv("CLOUDINARY_API_KEY"),
        api_secret=os.getenv("CLOUDINARY_API_SECRET"),
        secure=True,
    )


def fetch_image_bytes(url, timeout=30):
    try:
        with _OPENER.open(url, timeout=timeout) as resp:
            return resp.read()
    except Exception as e:
        print(f"    ! fetch failed ({url}): {e}")
        return None


def upload_to_cloudinary(image_bytes, folder):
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


def picsum_url(seed):
    """
    Picsum: deterministic per seed. Returns a 600x600 image.
    Note: picsum redirects to fastly.picsum.photos, so our opener handles 302.
    """
    # Use a stable seed derived from slug+title so re-runs give the same image.
    return f"https://picsum.photos/seed/{seed}/600/600"


# ============================================================================
# ESCROW FEE (mirrors core.paystack_utils.calculate_escrow_fees)
# ============================================================================

FEE_CAP = Decimal("250000.00")


def calculate_escrow_fees(base_price):
    base_price = Decimal(str(base_price))
    if base_price <= 0:
        base_price = Decimal("0.00")

    if base_price < Decimal("2000"):
        total_fee = Decimal("40.00")
        pct = 0.0
    elif base_price < Decimal("5000"):
        total_fee = base_price * Decimal("0.05")
        pct = 5.0
    elif base_price < Decimal("10000"):
        total_fee = base_price * Decimal("0.04")
        pct = 4.0
    elif base_price < Decimal("50000"):
        total_fee = base_price * Decimal("0.03")
        pct = 3.0
    elif base_price < Decimal("500000"):
        total_fee = base_price * Decimal("0.02")
        pct = 2.0
    elif base_price < Decimal("10000000"):
        total_fee = base_price * Decimal("0.01")
        pct = 1.0
    else:
        total_fee = base_price * Decimal("0.005")
        pct = 0.5

    if total_fee > FEE_CAP:
        total_fee = FEE_CAP

    total_fee = total_fee.quantize(Decimal("0.01"))
    buyer_fee = (total_fee / 2).quantize(Decimal("0.01"))
    seller_fee = total_fee - buyer_fee

    return {
        "buyer_pays": (base_price + buyer_fee).quantize(Decimal("0.01")),
        "seller_receives": (base_price - seller_fee).quantize(Decimal("0.01")),
        "total_fee": total_fee,
        "buyer_fee": buyer_fee,
        "seller_fee": seller_fee,
        "fee_percentage": pct,
        "tier": f"{pct}%",
    }


# ============================================================================
# DB HELPERS
# ============================================================================

def get_seller(cur, email):
    cur.execute(
        "SELECT id, trust_rating, percentage_successful FROM core_users WHERE email = %s",
        (email,),
    )
    return cur.fetchone()


def cleanup_imageless(cur, seller_id, dry_run=False):
    """Delete listings for this seller that have no image (partial run residue)."""
    cur.execute(
        "SELECT COUNT(*) AS n FROM marketplace_listings WHERE seller_id = %s AND image IS NULL",
        (seller_id,),
    )
    n = cur.fetchone()["n"]
    if n == 0:
        print("  no imageless rows to clean")
        return 0
    if dry_run:
        print(f"  [dry] would delete {n} imageless rows for seller {seller_id}")
        return n
    cur.execute(
        "DELETE FROM marketplace_listings WHERE seller_id = %s AND image IS NULL",
        (seller_id,),
    )
    return cur.rowcount


def ensure_categories(cur, dry_run=False):
    result = {}
    for slug, meta in CATEGORY_META.items():
        cur.execute(
            "SELECT id, name FROM marketplace_categories WHERE slug = %s",
            (slug,),
        )
        row = cur.fetchone()
        if row:
            result[slug] = {"id": row["id"], "name": row["name"], "created": False}
            print(f"  category exists: {meta['name']}")
            continue

        if dry_run:
            print(f"  [dry] would create category: {meta['name']}")
            result[slug] = {"id": None, "name": meta["name"], "created": True}
            continue

        cur.execute(
            """
            INSERT INTO marketplace_categories
                (slug, name, "order", is_active, created_at, updated_at)
            VALUES (%s, %s, %s, TRUE, NOW(), NOW())
            RETURNING id
            """,
            (slug, meta["name"], meta["order"]),
        )
        new_id = cur.fetchone()["id"]
        result[slug] = {"id": new_id, "name": meta["name"], "created": True}
        print(f"  + created category: {meta['name']} (id={new_id})")

    return result


def plan_products(count):
    cat_slugs = list(CATEGORY_META.keys())
    per_cat = count // len(cat_slugs)
    remainder = count - per_cat * len(cat_slugs)

    planned = []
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

            rnd = random.Random(f"{slug}-{title}")
            price = rnd.randint(low, high)
            description = f"{base_title}. Brand new, ready to ship."
            planned.append((slug, title, description, price))

    return planned


def product_exists(cur, seller_id, title):
    cur.execute(
        "SELECT 1 FROM marketplace_listings WHERE seller_id = %s AND title = %s LIMIT 1",
        (seller_id, title),
    )
    return cur.fetchone() is not None


def insert_listing(cur, seller, category_id, slug, title, description, price,
                   image_public_id=None, image_url=None, dry_run=False):
    if dry_run:
        print(f"    [dry] would insert: {title} (NGN {price:,})")
        return None

    fees = calculate_escrow_fees(price)
    listing_id = f"list_{random.randint(10**10, 10**11 - 1)}"

    seller_rating = (seller["trust_rating"] or 95.0) / 20
    seller_integrity = seller["trust_rating"] or 95.0

    hashtags = [f"#{slug}", f"#{title.split()[0].lower()}"]

    cur.execute(
        """
        INSERT INTO marketplace_listings (
            id, seller_id, title, description, price,
            buyer_price, seller_payout, platform_fee, buyer_fee, seller_fee,
            fee_percentage, fee_tier,
            category_id, x, y,
            is_premium, available_now,
            image, image_public_id,
            image_quality, video_quality, video_caption,
            views, recommended, seller_rating, seller_integrity, mvp_rank,
            hashtags, created_at, updated_at
        ) VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s,
            %s, 6.5244, 3.3792,
            FALSE, TRUE,
            %s, %s,
            'JPG Standard', 'N/A', '',
            0, FALSE, %s, %s, NULL,
            %s, NOW(), NOW()
        )
        """,
        (
            listing_id, seller["id"], title, description, price,
            fees["buyer_pays"], fees["seller_receives"], fees["total_fee"],
            fees["buyer_fee"], fees["seller_fee"],
            fees["fee_percentage"], fees["tier"],
            category_id,
            image_url, image_public_id,
            seller_rating, seller_integrity,
            json.dumps(hashtags),
        ),
    )
    return listing_id


# ============================================================================
# MAIN
# ============================================================================

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=250)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-images", action="store_true")
    parser.add_argument("--cleanup-imageless", action="store_true",
                        help="Delete imageless listings for the target seller, then exit.")
    parser.add_argument("--seller", default=os.getenv("SELLER_EMAIL",
                                                       "uchimevictor797@gmail.com"))
    args = parser.parse_args()

    database_url = require_env()

    print("=" * 64)
    print("QUICKTRADE PRODUCTION SEEDER")
    print("=" * 64)
    print(f"Seller email : {args.seller}")
    print(f"Products     : {args.count}")
    print(f"Dry run      : {args.dry_run}")
    print(f"Skip images  : {args.skip_images}")
    print(f"Cleanup mode : {args.cleanup_imageless}")
    print()

    conn = get_db(database_url)
    cur = conn.cursor(cursor_factory=RealDictCursor)

    try:
        seller = get_seller(cur, args.seller)
        if not seller:
            print(f"❌ Seller '{args.seller}' not found in DB.")
            sys.exit(1)
        print(f"✓ Seller found: id={seller['id']}")

        # --- cleanup mode ---
        if args.cleanup_imageless:
            print("\nCLEANUP IMAGELESS")
            n = cleanup_imageless(cur, seller["id"], dry_run=args.dry_run)
            if not args.dry_run:
                conn.commit()
            print(f"  → deleted: {n}")
            return

        if not args.dry_run:
            print("⚠️  This writes to the DATABASE at the URL in .env.")
            print("    Type 'YES' to continue, anything else aborts.")
            if input("> ").strip() != "YES":
                print("Aborted.")
                sys.exit(0)
            print()

        if not args.skip_images and not args.dry_run:
            init_cloudinary()
            print("✓ Cloudinary configured")

        print("\nCATEGORIES")
        categories = ensure_categories(cur, dry_run=args.dry_run)

        print("\nPLANNING PRODUCTS")
        planned = plan_products(args.count)
        print(f"  planned: {len(planned)} products")

        print("\nINSERTING PRODUCTS")
        created = skipped = image_ok = image_fail = 0

        for idx, (slug, title, description, price) in enumerate(planned, 1):
            if not args.dry_run and product_exists(cur, seller["id"], title):
                skipped += 1
                print(f"[{idx:03d}/{len(planned)}] skip (exists): {title}")
                continue

            image_public_id = None
            image_url = None

            if not args.skip_images and not args.dry_run:
                # Deterministic seed so re-runs produce the same image per product
                seed = f"{slug}-{title}".replace(" ", "-").lower()
                src = picsum_url(seed)
                raw = fetch_image_bytes(src, timeout=30)
                if raw:
                    up = upload_to_cloudinary(raw, folder="quicktrade/products")
                    if up["success"]:
                        image_public_id = up["public_id"]
                        image_url = up["url"]
                        image_ok += 1
                    else:
                        image_fail += 1
                        print(f"    ! cloudinary: {up['error']}")
                else:
                    image_fail += 1
                time.sleep(0.15)

            insert_listing(
                cur, seller, categories[slug]["id"], slug, title, description, price,
                image_public_id=image_public_id, image_url=image_url,
                dry_run=args.dry_run,
            )

            if not args.dry_run:
                conn.commit()

            created += 1
            if idx % 10 == 0:
                print(f"[{idx:03d}/{len(planned)}] ...running ({created} created)")

        print("\n" + "=" * 64)
        print("SUMMARY")
        print("=" * 64)
        print(f"Categories processed : {len(categories)}")
        print(f"Products created     : {created}")
        print(f"Products skipped     : {skipped}")
        if not args.skip_images and not args.dry_run:
            print(f"Images uploaded      : {image_ok}")
            print(f"Images failed        : {image_fail}")
        print("Done.")

    except Exception as e:
        conn.rollback()
        print(f"\n❌ ERROR: {e}")
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()