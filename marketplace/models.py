# marketplace/models.py
from django.db import models
from django.conf import settings
from django.utils import timezone
from decimal import Decimal
import uuid
import cloudinary
from cloudinary.models import CloudinaryField

from core.paystack_utils import calculate_fees_for_listing


# ============================================================================
# CATEGORY
# ============================================================================

class Category(models.Model):
    slug = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=50)
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    image = CloudinaryField('image', blank=True, null=True)
    image_public_id = models.CharField(max_length=255, blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'marketplace_categories'
        ordering = ['order', 'name']
        verbose_name_plural = 'Categories'

    def __str__(self):
        return self.name

    @property
    def image_url(self):
        if self.image_public_id:
            return cloudinary.CloudinaryImage(self.image_public_id).build_url(
                transformation=[
                    {'width': 200, 'height': 200, 'crop': 'fill', 'gravity': 'auto'},
                    {'quality': 'auto'},
                    {'fetch_format': 'auto'},
                ]
            )
        if self.image:
            try:
                return self.image.url
            except Exception:
                return str(self.image)
        return None


# ============================================================================
# LISTING — products and tickets
# ============================================================================

class Listing(models.Model):
    LISTING_TYPE_CHOICES = [
        ('product', 'Product'),
        ('ticket', 'Ticket'),
    ]

    id = models.CharField(max_length=20, primary_key=True, editable=False)
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='listings')
    title = models.CharField(max_length=255)
    description = models.TextField(max_length=500)

    # Listing type — routes to different fee calculator and different flow
    type = models.CharField(
        max_length=10, choices=LISTING_TYPE_CHOICES, default='product', db_index=True,
    )

    # Base price seller typed. Derived fields below computed on save.
    price = models.DecimalField(max_digits=15, decimal_places=2)

    buyer_price = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    seller_payout = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    platform_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    buyer_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    seller_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    fee_percentage = models.FloatField(default=0)
    fee_tier = models.CharField(max_length=100, blank=True, default='')

    # Category
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name='listings',
        null=True, blank=True,
    )

    # ================================================================
    # TICKET-ONLY FIELDS (blank/null on regular products)
    # ================================================================
    event_name = models.CharField(max_length=255, blank=True, default='')
    event_date = models.DateTimeField(null=True, blank=True)
    event_end_time = models.DateTimeField(null=True, blank=True)
    event_venue = models.CharField(max_length=255, blank=True, default='')
    tier_badge = models.CharField(max_length=50, blank=True, default='')
    ticket_capacity = models.PositiveIntegerField(null=True, blank=True,
        help_text="Max number of tickets available. Null = unlimited.")
    tickets_sold = models.PositiveIntegerField(default=0)
    is_sold_out = models.BooleanField(default=False)

    # Authorized scanners — list of user IDs allowed to scan tickets for this event
    authorized_scanners = models.JSONField(default=list, blank=True)

    # Reschedule history — list of {from_date, to_date, changed_at, changed_by}
    reschedule_history = models.JSONField(default=list, blank=True)

    # ================================================================

    # Spatial coordinates
    x = models.FloatField(default=6.5244)
    y = models.FloatField(default=3.3792)

    is_premium = models.BooleanField(default=False)
    available_now = models.BooleanField(default=True)

    image = CloudinaryField('image', blank=True, null=True)
    image_public_id = models.CharField(max_length=255, blank=True, null=True)

    image_quality = models.CharField(max_length=20, default='JPG Standard')
    video_quality = models.CharField(max_length=20, default='N/A')
    video_caption = models.TextField(blank=True)

    likes = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name='liked_listings', blank=True)
    views = models.IntegerField(default=0)
    recommended = models.BooleanField(default=False)

    seller_rating = models.FloatField(default=4.8)
    seller_integrity = models.FloatField(default=95.0)
    mvp_rank = models.IntegerField(null=True, blank=True)

    hashtags = models.JSONField(default=list)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'marketplace_listings'
        indexes = [
            models.Index(fields=['x', 'y']),
            models.Index(fields=['seller']),
            models.Index(fields=['category']),
            models.Index(fields=['type']),
        ]

    def save(self, *args, **kwargs):
        if not self.id:
            import time
            self.id = f"list_{int(time.time() * 1000) % 100000000}"

        # Recompute fee breakdown based on type
        fees = calculate_fees_for_listing(self, quantity=1)
        self.buyer_price = fees['buyer_pays']
        self.seller_payout = fees['seller_receives']
        self.platform_fee = fees['total_fee']
        self.buyer_fee = fees['buyer_fee']
        self.seller_fee = fees['seller_fee']
        self.fee_percentage = fees['fee_percentage']
        self.fee_tier = fees['tier']

        # Auto-flip sold out if capacity reached
        if self.type == 'ticket' and self.ticket_capacity and self.tickets_sold >= self.ticket_capacity:
            self.is_sold_out = True
            self.available_now = False

        super().save(*args, **kwargs)

    def __str__(self):
        return f"[{self.type}] {self.title}"

    @property
    def is_ticket(self):
        return self.type == 'ticket'

    @property
    def remaining_capacity(self):
        if not self.ticket_capacity:
            return None  # unlimited
        return max(0, self.ticket_capacity - self.tickets_sold)

    @property
    def total_likes(self):
        return self.likes.count()

    @property
    def image_url(self):
        if self.image_public_id:
            return cloudinary.CloudinaryImage(self.image_public_id).build_url(
                transformation=[
                    {'width': 500, 'height': 500, 'crop': 'fill'},
                    {'quality': 'auto'},
                    {'fetch_format': 'auto'},
                ]
            )
        if self.image:
            try:
                return self.image.url
            except Exception:
                return str(self.image)
        return None


# ============================================================================
# VIDEO LISTING
# ============================================================================

class VideoListing(models.Model):
    id = models.CharField(max_length=20, primary_key=True, editable=False)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='videos')
    title = models.CharField(max_length=255)
    caption = models.TextField(blank=True)
    video_quality = models.CharField(max_length=20, default='1080p Ultra HD')
    video_file = models.FileField(upload_to='videos/', blank=True, null=True)

    x = models.FloatField(default=6.5244)
    y = models.FloatField(default=3.3792)

    views = models.IntegerField(default=0)
    likes = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name='liked_videos', blank=True)
    hashtags = models.JSONField(default=list)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'marketplace_videos'
        indexes = [
            models.Index(fields=['x', 'y']),
            models.Index(fields=['creator']),
        ]

    def save(self, *args, **kwargs):
        if not self.id:
            import time
            self.id = f"video_{int(time.time() * 1000) % 100000000}"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title

    @property
    def total_likes(self):
        return self.likes.count()


# ============================================================================
# COMMENT
# ============================================================================

class Comment(models.Model):
    id = models.CharField(max_length=10, primary_key=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content = models.TextField(max_length=500)
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name='comments', null=True, blank=True)
    video = models.ForeignKey(VideoListing, on_delete=models.CASCADE, related_name='comments', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'marketplace_comments'
        indexes = [
            models.Index(fields=['listing']),
            models.Index(fields=['video']),
            models.Index(fields=['user']),
        ]

    def save(self, *args, **kwargs):
        if not self.id:
            import random
            self.id = f"c{random.randint(1000, 9999)}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user.username}: {self.content[:30]}..."