from django.db import models
from django.conf import settings


class Profile(models.Model):
    """
    Extended profile fields for users
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile_detail'
    )
    
    # Extended profile fields
    bio = models.TextField(blank=True, null=True)
    location = models.CharField(max_length=100, blank=True, null=True)
    website = models.URLField(blank=True, null=True)
    avatar = models.ImageField(upload_to='avatars/', blank=True, null=True)
    
    # Spatial preferences
    default_latitude = models.FloatField(default=6.5244)
    default_longitude = models.FloatField(default=3.3792)
    proximity_filter = models.FloatField(default=50.0)
    
    # Referral
    referral_code = models.CharField(max_length=20, blank=True, null=True)
    referred_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='referrals'
    )
    
    # Settings
    email_notifications = models.BooleanField(default=True)
    push_notifications = models.BooleanField(default=True)
    
    class Meta:
        db_table = 'user_profiles'
    
    def __str__(self):
        return f"{self.user.username}'s Profile"


class ReputationEpoch(models.Model):
    """Track user reputation epochs (180-day cycles)"""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reputation_epoch'
    )
    start_time = models.DateTimeField(auto_now_add=True)
    last_notified_month = models.IntegerField(default=0)
    starting_rating = models.FloatField(default=5.0)
    starting_integrity = models.FloatField(default=100.0)
    
    class Meta:
        db_table = 'reputation_epochs'
    
    def __str__(self):
        return f"{self.user.username} - Epoch"