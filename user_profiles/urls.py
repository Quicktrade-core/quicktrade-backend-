from django.urls import path
from . import views

app_name = 'user_profiles'

urlpatterns = [
    # Profile
    path('', views.profile_view, name='view'),
    path('edit/', views.edit_profile, name='edit'),
    
    # Settings
    path('settings/', views.profile_settings, name='settings'),
    
    # Referral
    path('referral/', views.referral_view, name='referral'),
    path('referral/<str:code>/', views.referral_landing, name='referral_landing'),
    
    # Audits
    path('audits/', views.historical_audits_view, name='audits'),
    
    # Capital Transfers
    path('transfer/', views.capital_transfer, name='capital_transfer'),
    path('transfer/profile-to-cart/', views.transfer_to_cart, name='transfer_to_cart'),
    path('transfer/cart-to-profile/', views.transfer_to_profile, name='transfer_to_profile'),
    
    # Bank Withdrawal
    path('withdraw/', views.bank_withdrawal, name='bank_withdrawal'),
    
    # Add Capital
    path('add-capital/', views.add_capital, name='add_capital'),
    
    # Identity
    path('identity/', views.identity_calibration, name='identity'),
    
    # Theme
    path('theme/toggle/', views.toggle_theme, name='toggle_theme'),
    
    # Premium Tools
    path('premium/', views.premium_tools, name='premium_tools'),
    path('premium/business-card/', views.business_card, name='business_card'),
    path('premium/ledger/', views.escrow_ledger, name='ledger'),
    
    # About
    path('about/', views.about_system, name='about'),
]