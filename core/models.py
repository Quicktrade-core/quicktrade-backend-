from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone
import uuid


class User(AbstractUser):
    """
    Extended User Model - replaces MASTER_DATABASE
    """
    uid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    phone = models.CharField(max_length=15, blank=True, null=True)
    
    # QuickTrade specific fields
    current_mode = models.CharField(
        max_length=10,
        choices=[('Buyer', 'Buyer'), ('Seller', 'Seller'), ('Hybrid', 'Hybrid')],
        default='Buyer'
    )
    gender = models.CharField(max_length=10, blank=True, null=True)
    primary_verified = models.BooleanField(default=False)
    
    # Financial fields
    profile_balance = models.DecimalField(max_digits=15, decimal_places=2, default=500000.00)
    cart_balance = models.DecimalField(max_digits=15, decimal_places=2, default=100000.00)
    
    # Reputation fields
    trust_rating = models.FloatField(default=95.0)
    percentage_successful = models.FloatField(default=98.0)
    successful_trades = models.IntegerField(default=0)
    penalty_points = models.IntegerField(default=0)
    
    # Security fields
    pin = models.CharField(max_length=6, default='123456')
    face_id_failed_attempts = models.IntegerField(default=0)
    face_id_ban_until = models.DateTimeField(null=True, blank=True)
    cart_balance_locked = models.BooleanField(default=False)
    cart_lock_until = models.DateTimeField(null=True, blank=True)
    
    # KYC fields
    kyc_verified = models.BooleanField(default=False)
    kyc_status = models.CharField(
        max_length=20,
        choices=[
            ('trial', 'Trial'),
            ('PENDING REVIEW', 'Pending Review'),
            ('VERIFIED', 'Verified'),
            ('QUARANTINED', 'Quarantined')
        ],
        default='trial'
    )
    kyc_attempts = models.IntegerField(default=0)
    kyc_denial_reason = models.TextField(blank=True, null=True)
    last_kyc_reminder_time = models.DateTimeField(null=True, blank=True)
    
    # Social
    mvp_rank = models.IntegerField(default=0)
    
    # System
    last_activity = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)
    terminal_theme = models.CharField(max_length=10, default='DARK')
    welcomed = models.BooleanField(default=False)
    
    # Reputation tracking
    strikes = models.IntegerField(default=0)
    restricted = models.BooleanField(default=False)
    banned = models.BooleanField(default=False)
    
    # OTP and lockout
    otp_failed_attempts = models.IntegerField(default=0)
    otp_error_lock_until = models.DateTimeField(null=True, blank=True)
    pin_change_cooldown = models.DateTimeField(null=True, blank=True)
    withdraw_lock_until = models.DateTimeField(null=True, blank=True)
    withdraw_failed_strikes = models.IntegerField(default=0)
    
    # Epoch tracking
    reputation_epoch_start = models.DateTimeField(null=True, blank=True)
    reputation_epoch_last_notified = models.IntegerField(default=0)
    
    class Meta:
        db_table = 'core_users'
        
    def __str__(self):
        return f"{self.username} ({self.email})"
    
    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()