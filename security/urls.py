from django.urls import path
from . import views

app_name = 'security'

urlpatterns = [
    path('', views.security_dashboard, name='dashboard'),
    
    # KYC
    path('kyc/', views.kyc_verification, name='kyc_verification'),
    path('kyc/submit/', views.kyc_verification, name='submit_kyc'),
    path('kyc/status/', views.kyc_status, name='kyc_status'),
    path('kyc/check/', views.check_kyc_callback, name='kyc_check'),
    
    # Face ID
    path('face-id/setup/', views.setup_face_id, name='setup_face_id'),
    path('face-id/verify/', views.verify_face_id, name='verify_face_id'),
    path('face-id/status/', views.face_id_status, name='face_id_status'),
    
    # PIN
    path('pin/change/', views.change_pin, name='change_pin'),
    path('pin/verify/', views.verify_pin, name='verify_pin'),
    path('pin/reset/', views.reset_pin, name='reset_pin'),
    
    # Settings
    path('settings/', views.security_settings, name='settings'),
    path('settings/update/', views.update_security_settings, name='update_settings'),
    
    # Lockout
    path('lockout/status/', views.lockout_status, name='lockout_status'),
    path('lockout/unlock/', views.unlock_account, name='unlock_account'),
    
    # Sessions
    path('sessions/', views.active_sessions, name='sessions'),
    path('sessions/<int:session_id>/revoke/', views.revoke_session, name='revoke_session'),
    
    # 2FA
    path('2fa/setup/', views.setup_2fa, name='setup_2fa'),
    path('2fa/verify/', views.verify_2fa, name='verify_2fa'),
    path('2fa/disable/', views.disable_2fa, name='disable_2fa'),
]