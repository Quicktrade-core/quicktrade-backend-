from django.urls import path
from . import views

app_name = 'core'

urlpatterns = [
    # Dashboard
    path('', views.dashboard, name='dashboard'),
    
    # Home Feed
    path('home/', views.home_feed, name='home_feed'),
    
    # Panache Tab
    path('panache/', views.panache_tab, name='panache_tab'),
    
    # Upload Tab
    path('upload/', views.upload_tab, name='upload_tab'),
    
    # Search
    path('search/', views.unified_search, name='search'),
    
    # My Spatial Grid Posts
    path('my-posts/', views.my_spatial_grid_posts, name='my_posts'),
    
    # Notifications Inbox
    path('notifications/', views.notifications_inbox, name='notifications'),
    
    # For You Page (FYP)
    path('fyp/', views.for_you_page, name='fyp'),
    
    # Scrolling MVP Ticker (AJAX endpoint)
    path('ticker/', views.get_mvp_ticker, name='ticker'),
]