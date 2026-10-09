# transactions/models.py
from django.db import models
from django.conf import settings
from django.utils import timezone
import uuid


class Deal(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('ACTIVE_NEGOTIATION', 'Active Negotiation'),
        ('ESCROW_LOCKED', 'Escrow Locked'),
        ('CONCLUDED', 'Concluded'),
        ('DECLINED_BY_SELLER', 'Declined by Seller'),
        ('DECLINED_BY_BUYER', 'Declined by Buyer'),
        ('REPORTED', 'Reported'),
        ('ESCALATED', 'Escalated'),
        ('REFUNDED', 'Refunded'),
    ]

    id = models.CharField(max_length=20, primary_key=True, editable=False)
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buying_deals')
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='selling_deals')
    listing = models.ForeignKey('marketplace.Listing', on_delete=models.CASCADE, null=True, blank=True)
    video = models.ForeignKey('marketplace.VideoListing', on_delete=models.CASCADE, null=True, blank=True)

    # Snapshot of fees at deal creation
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    buyer_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    seller_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    platform_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    buyer_paid = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    seller_received = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    quantity = models.PositiveIntegerField(default=1)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    escrow_locked = models.BooleanField(default=False)
    escrow_released = models.BooleanField(default=False)
    seller_credited = models.BooleanField(default=False)
    seller_audited_buyer = models.BooleanField(default=False)
    seller_reported_not_received = models.BooleanField(default=False)
    payment_made = models.BooleanField(default=False)

    chat_history = models.JSONField(default=list)
    remaining_hours = models.FloatField(default=4.0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'transactions_deals'
        indexes = [
            models.Index(fields=['buyer', 'status']),
            models.Index(fields=['seller', 'status']),
        ]

    def save(self, *args, **kwargs):
        if not self.id:
            import time
            self.id = f"TX-{int(time.time()) % 1000000:06d}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.id} - {self.buyer.username} -> {self.seller.username}"

    @property
    def is_ticket_deal(self):
        return self.listing and self.listing.type == 'ticket'


class CartItem(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='cart_items')
    listing = models.ForeignKey('marketplace.Listing', on_delete=models.CASCADE, null=True, blank=True)
    video = models.ForeignKey('marketplace.VideoListing', on_delete=models.CASCADE, null=True, blank=True)
    quantity = models.PositiveIntegerField(default=1)
    added_at = models.DateTimeField(auto_now_add=True)
    deal = models.OneToOneField(Deal, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        db_table = 'transactions_cart_items'
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'listing'],
                name='unique_user_listing_cart',
                condition=models.Q(listing__isnull=False),
            ),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.listing or self.video}"

    @property
    def line_subtotal(self):
        if self.listing:
            return self.listing.price * self.quantity
        return 0

    @property
    def line_buyer_total(self):
        if self.listing:
            return self.listing.buyer_price * self.quantity
        return 0


class TransactionLog(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    deal = models.ForeignKey(Deal, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=50)
    amount = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'transactions_logs'
        indexes = [
            models.Index(fields=['user', 'created_at']),
        ]


class Payment(models.Model):
    PAYMENT_STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('INITIATED', 'Initiated'),
        ('SUCCESS', 'Success'),
        ('FAILED', 'Failed'),
        ('REFUNDED', 'Refunded'),
        ('PARTIALLY_REFUNDED', 'Partially Refunded'),
    ]

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name='payments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payments')

    reference = models.CharField(max_length=100, unique=True)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='PENDING')

    paystack_response = models.JSONField(default=dict, blank=True)
    gateway_response = models.TextField(blank=True, null=True)

    buyer_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    seller_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    fee_percentage = models.FloatField(default=0)
    fee_tier = models.CharField(max_length=50, blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    refunded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'transactions_payments'
        indexes = [
            models.Index(fields=['reference']),
            models.Index(fields=['status']),
            models.Index(fields=['user']),
            models.Index(fields=['deal']),
        ]

    def __str__(self):
        return f"Payment {self.reference} - {self.status}"

    def mark_success(self, response_data):
        self.status = 'SUCCESS'
        self.paystack_response = response_data
        self.paid_at = timezone.now()
        self.save()

    def mark_failed(self, response_data):
        self.status = 'FAILED'
        self.paystack_response = response_data
        self.save()

    def mark_refunded(self):
        self.status = 'REFUNDED'
        self.refunded_at = timezone.now()
        self.save()


# ============================================================================
# BANK ACCOUNT
# ============================================================================

class BankAccount(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='bank_accounts')
    bank_name = models.CharField(max_length=100)
    bank_code = models.CharField(max_length=20)
    account_number = models.CharField(max_length=20)
    account_name = models.CharField(max_length=150)
    recipient_code = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'transactions_bank_accounts'
        indexes = [
            models.Index(fields=['user', 'is_active']),
        ]

    def __str__(self):
        return f"{self.bank_name} - {self.account_number}"


# ============================================================================
# TICKET — digital asset
# ============================================================================

class Ticket(models.Model):
    """
    A unique digital ticket owned by a buyer.

    State machine:
      ACTIVE  → just issued, holds signed payload, scannable
      USED    → scanned by an authorized usher. Locked forever.
      EXPIRED → event ended before scan.

    Each Ticket row is one QR code. A purchase of 5 tickets = 5 rows.
    """

    STATUS_CHOICES = [
        ('ACTIVE', 'Active'),
        ('USED', 'Used'),
        ('EXPIRED', 'Expired'),
    ]

    # UUID primary key — this is the ticket's true identity, embedded in the
    # signed payload as `ticket_id`.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    listing = models.ForeignKey(
        'marketplace.Listing',
        on_delete=models.CASCADE,
        related_name='tickets',
    )
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tickets',
    )
    order_deal = models.ForeignKey(
        Deal,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='tickets',
    )

    # Snapshot of tier at purchase time (so a future listing edit can't change history)
    tier_badge = models.CharField(max_length=50, blank=True, default='')

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ACTIVE', db_index=True)

    # Signed payload string — what the frontend renders as a QR code
    payload = models.TextField(blank=True, default='')

    # Redemption tracking
    scanned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='tickets_scanned',
    )
    scanned_at = models.DateTimeField(null=True, blank=True)
    redeemed_location = models.CharField(max_length=255, blank=True, default='')

    # Transfer tracking
    transferred_from = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='tickets_transferred_away',
    )
    transferred_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'transactions_tickets'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['buyer', 'status']),
            models.Index(fields=['listing', 'status']),
            models.Index(fields=['status']),
        ]

    def __str__(self):
        return f"Ticket {self.id} [{self.status}] {self.listing.title}"

    @property
    def is_scannable(self):
        return self.status == 'ACTIVE'

    @property
    def short_id(self):
        return str(self.id).split('-')[0].upper()