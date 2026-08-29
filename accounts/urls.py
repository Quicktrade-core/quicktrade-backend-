from django.urls import path
from . import views

app_name = 'accounts'

urlpatterns = [
    # Registration
    path('register/', views.register_view, name='register'),
    path('verify-otp/', views.verify_otp_view, name='verify_otp'),
    
    # Login/Logout
    path('sign-in/', views.sign_in_view, name='sign_in'),
    path('logout/', views.logout_view, name='logout'),
    
    # Mode Selection
    path('select-mode/', views.select_mode_view, name='select_mode'),
    
    # Password Management
    path('forgot-password/', views.forgotten_password_gate, name='forgotten_password'),
    path('reset-password-otp/', views.reset_password_with_otp, name='reset_password_with_otp'),
    path('change-password/', views.change_password_view, name='change_password'),
]