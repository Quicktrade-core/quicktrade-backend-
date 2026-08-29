from django.db import models
from django.conf import settings

class KYCDocument(models.Model):
    DOCUMENT_TYPES = [
        ('NIN', 'National Identification Number'),
        ('PVC', "Permanent Voter's Card"),
        ('PASSPORT', 'International Passport'),
        ('DRIVER', "Driver's License"),
    ]
    
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='kyc_documents')
    document_type = models.CharField(max_length=10, choices=DOCUMENT_TYPES)
    document_number = models.CharField(max_length=50)
    document_file = models.FileField(upload_to='kyc/', blank=True, null=True)
    verified = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        db_table = 'security_kyc_documents'
        unique_together = ['user', 'document_type']

class FaceIDAttempt(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    success = models.BooleanField(default=False)
    attempted_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'security_faceid_attempts'
        ordering = ['-attempted_at']