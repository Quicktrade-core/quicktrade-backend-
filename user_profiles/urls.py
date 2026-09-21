# user_profiles/urls.py
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from . import views

app_name = 'user_profiles'

urlpatterns = [
    # JSON API
    path('', csrf_exempt(views.profile_view), name='view'),
    path('edit/', csrf_exempt(views.edit_profile), name='edit'),
    path('avatar/', csrf_exempt(views.upload_avatar), name='upload_avatar'),
    path('avatar/remove/', csrf_exempt(views.remove_avatar), name='remove_avatar'),

    # Legacy HTML pages
    path('settings/', views.profile_settings, name='settings'),
    path('referral/', views.referral_view, name='referral'),
    path('referral/<str:code>/', views.referral_landing, name='referral_landing'),
    path('audits/', views.historical_audits_view, name='audits'),
    path('transfer/', views.capital_transfer, name='capital_transfer'),
    path('transfer/profile-to-cart/', views.transfer_to_cart, name='transfer_to_cart'),
    path('transfer/cart-to-profile/', views.transfer_to_profile, name='transfer_to_profile'),
    path('withdraw/', views.bank_withdrawal, name='bank_withdrawal'),
    path('add-capital/', views.add_capital, name='add_capital'),
    path('identity/', views.identity_calibration, name='identity'),
    path('theme/toggle/', views.toggle_theme, name='toggle_theme'),
    path('premium/', views.premium_tools, name='premium_tools'),
    path('premium/business-card/', views.business_card, name='business_card'),
    path('premium/ledger/', views.escrow_ledger, name='ledger'),
    path('about/', views.about_system, name='about'),
]