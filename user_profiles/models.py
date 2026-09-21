# user_profiles/models.py
from django.db import models
from django.conf import settings
from cloudinary.models import CloudinaryField


class Profile(models.Model):
    """Extended profile fields for users."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile_detail',
    )

    bio = models.TextField(blank=True, null=True)
    location = models.CharField(max_length=100, blank=True, null=True)
    website = models.URLField(blank=True, null=True)

    # Cloudinary avatar
    avatar = CloudinaryField('image', blank=True, null=True)
    avatar_public_id = models.CharField(max_length=255, blank=True, null=True)

    # Spatial preferences
    default_latitude = models.FloatField(default=6.5244)
    default_longitude = models.FloatField(default=3.3792)
    proximity_filter = models.FloatField(default=50.0)

    # Referral
    referral_code = models.CharField(max_length=20, blank=True, null=True)
    referred_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='referrals',
    )

    # Notification prefs
    email_notifications = models.BooleanField(default=True)
    push_notifications = models.BooleanField(default=True)

    class Meta:
        db_table = 'user_profiles'

    def __str__(self):
        return f"{self.user.username}'s Profile"

    @property
    def avatar_url(self):
        if self.avatar_public_id:
            import cloudinary
            return cloudinary.CloudinaryImage(self.avatar_public_id).build_url(
                transformation=[
                    {'width': 300, 'height': 300, 'crop': 'fill', 'gravity': 'face'},
                    {'quality': 'auto'},
                    {'fetch_format': 'auto'},
                ]
            )
        if self.avatar:
            try:
                return self.avatar.url
            except Exception:
                return str(self.avatar)
        return None


class ReputationEpoch(models.Model):
    """Track user reputation epochs (180-day cycles)."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reputation_epoch',
    )
    start_time = models.DateTimeField(auto_now_add=True)
    last_notified_month = models.IntegerField(default=0)
    starting_rating = models.FloatField(default=5.0)
    starting_integrity = models.FloatField(default=100.0)

    class Meta:
        db_table = 'reputation_epochs'

    def __str__(self):
        return f"{self.user.username} - Epoch"