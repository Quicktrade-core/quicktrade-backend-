from django.db import models
from django.conf import settings
from django.utils import timezone
import uuid


class OTPVerification(models.Model):
    """
    OTP verification model for email/phone verification
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='otp_verifications')
    code = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    verified = models.BooleanField(default=False)
    purpose = models.CharField(
        max_length=20,
        choices=[
            ('REGISTRATION', 'Registration'),
            ('PASSWORD_RESET', 'Password Reset'),
            ('PIN_CHANGE', 'PIN Change'),
            ('LOGIN', 'Login'),
        ],
        default='REGISTRATION'
    )
    
    class Meta:
        db_table = 'accounts_otp_verifications'
        ordering = ['-created_at']
    
    def is_valid(self):
        """Check if OTP is still valid (not expired and not verified)"""
        return not self.verified and timezone.now() < self.expires_at
    
    def __str__(self):
        return f"OTP for {self.user.email} - {self.code}"


class LoginAttempt(models.Model):
    """
    Track login attempts for security
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    email = models.EmailField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True, null=True)
    success = models.BooleanField(default=False)
    attempted_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'accounts_login_attempts'
        ordering = ['-attempted_at']