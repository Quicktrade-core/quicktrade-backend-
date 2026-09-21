# social/models.py
from django.db import models
from django.conf import settings
from django.utils import timezone


class Notification(models.Model):
    TYPES = [
        ('LIKE', 'Like'),
        ('COMMENT', 'Comment'),
        ('FOLLOW', 'Follow'),
        ('DEAL', 'Deal'),
        ('SYSTEM', 'System'),
        ('SECURITY', 'Security'),
        ('FINANCE', 'Finance'),
        ('SOCIAL', 'Social'),
        ('PROMO', 'Promo'),
        ('PENALTY', 'Penalty'),
        ('WELCOME', 'Welcome'),
        ('INFO', 'Info'),
        ('ALERT', 'Alert'),
        ('OTP_TOKEN', 'OTP Token'),
        ('KYC_REMINDER', 'KYC Reminder'),
        ('REPUTATION_REWARD', 'Reputation Reward'),
        ('REPUTATION_PENALTY', 'Reputation Penalty'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    type = models.CharField(max_length=20, choices=TYPES, default='INFO')
    message = models.TextField()
    read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    source_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='sent_notifications',
    )
    listing = models.ForeignKey(
        'marketplace.Listing',
        on_delete=models.SET_NULL,
        null=True, blank=True,
    )
    deal = models.ForeignKey(
        'transactions.Deal',
        on_delete=models.SET_NULL,
        null=True, blank=True,
    )

    class Meta:
        db_table = 'social_notifications'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'read']),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.type}: {self.message[:40]}"


class Follow(models.Model):
    follower = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='following_relations',
    )
    following = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='follower_relations',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'social_follows'
        unique_together = ['follower', 'following']
        indexes = [
            models.Index(fields=['follower']),
            models.Index(fields=['following']),
        ]

    def __str__(self):
        return f"{self.follower.username} -> {self.following.username}"


class Report(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('REVIEWED', 'Reviewed'),
        ('RESOLVED', 'Resolved'),
        ('DISMISSED', 'Dismissed'),
    ]

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reports_filed',
    )
    target = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reports_received',
    )
    reason = models.TextField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    ticket_id = models.CharField(max_length=20, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'social_reports'
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.ticket_id:
            import random
            self.ticket_id = f"REP-{random.randint(100000, 999999)}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.ticket_id} - {self.reporter.username} -> {self.target.username}"