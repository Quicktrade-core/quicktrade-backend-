# accounts/urls.py
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from . import views

app_name = 'accounts'

urlpatterns = [
    # Registration
    path('register/', csrf_exempt(views.register_view), name='register'),
    path('verify-otp/', csrf_exempt(views.verify_otp_view), name='verify_otp'),
    path('resend-otp/', csrf_exempt(views.resend_otp_view), name='resend_otp'),

    # Login/Logout
    path('sign-in/', csrf_exempt(views.sign_in_view), name='sign_in'),
    path('logout/', views.logout_view, name='logout'),

    # Mode selection
    path('select-mode/', csrf_exempt(views.select_mode_view), name='select_mode'),

    # Password management (JSON)
    path('forgot-password/', csrf_exempt(views.forgotten_password_gate), name='forgotten_password'),
    path('reset-password-otp/', csrf_exempt(views.reset_password_with_otp), name='reset_password_with_otp'),
    path('change-password/', csrf_exempt(views.change_password_view), name='change_password'),

    # Transaction PIN
    path('set-pin/', csrf_exempt(views.set_pin_view), name='set_pin'),
    path('verify-pin/', csrf_exempt(views.verify_pin_view), name='verify_pin'),
    path('pin-status/', views.pin_status_view, name='pin_status'),
]