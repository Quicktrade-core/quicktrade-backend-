from django.db import models

# Create your models here.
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
        ('REPORTED', 'Reported'),
        ('ESCALATED', 'Escalated'),
    ]
    
    id = models.CharField(max_length=20, primary_key=True, editable=False)
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buying_deals')
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='selling_deals')
    listing = models.ForeignKey('marketplace.Listing', on_delete=models.CASCADE, null=True, blank=True)
    video = models.ForeignKey('marketplace.VideoListing', on_delete=models.CASCADE, null=True, blank=True)
    
    amount = models.DecimalField(max_digits=15, decimal_places=2)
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

class CartItem(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='cart_items')
    listing = models.ForeignKey('marketplace.Listing', on_delete=models.CASCADE, null=True, blank=True)
    video = models.ForeignKey('marketplace.VideoListing', on_delete=models.CASCADE, null=True, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)
    deal = models.OneToOneField(Deal, on_delete=models.SET_NULL, null=True, blank=True)
    
    class Meta:
        db_table = 'transactions_cart_items'
    
    def __str__(self):
        return f"{self.user.username} - {self.listing or self.video}"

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
    """
    Payment model for tracking Paystack transactions
    """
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
    
    # Paystack response data
    paystack_response = models.JSONField(default=dict, blank=True)
    gateway_response = models.TextField(blank=True, null=True)
    
    # Fee breakdown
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
        """Mark payment as successful"""
        self.status = 'SUCCESS'
        self.paystack_response = response_data
        self.paid_at = timezone.now()
        self.save()
    
    def mark_failed(self, response_data):
        """Mark payment as failed"""
        self.status = 'FAILED'
        self.paystack_response = response_data
        self.save()
    
    def mark_refunded(self):
        """Mark payment as refunded"""
        self.status = 'REFUNDED'
        self.refunded_at = timezone.now()
        self.save()