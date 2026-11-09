# marketplace/urls.py
from django.urls import path
from . import views

app_name = 'marketplace'

urlpatterns = [
    # Categories
    path('categories/', views.category_list, name='category_list'),
     # Categories

    # Search suggestions (autocomplete) — ADD THIS LINE
    path('search/suggest/', views.search_suggest, name='search_suggest'),

    path('search/suggest/', views.search_suggest, name='search_suggest'),
    path('search/discovery/', views.search_discovery, name='search_discovery'),
    # ... rest of your routes
    # Listings
    path('listings/', views.listing_list, name='listing_list'),
    path('listings/<str:listing_id>/', views.listing_detail, name='listing_detail'),
    path('listings/create/', views.listing_create, name='listing_create'),
    path('listings/<str:listing_id>/edit/', views.listing_edit, name='listing_edit'),
    path('listings/<str:listing_id>/delete/', views.listing_delete, name='listing_delete'),
    path('listings/<str:listing_id>/like/', views.toggle_like, name='toggle_like'),

    # Ticket — scanner management + reschedule (DORMANT until seller app)
    path('tickets/<str:listing_id>/scanners/add/', views.add_scanner, name='add_scanner'),
    path('tickets/<str:listing_id>/scanners/remove/', views.remove_scanner, name='remove_scanner'),
    path('tickets/<str:listing_id>/reschedule/', views.reschedule_event, name='reschedule_event'),

    # Videos
    path('videos/', views.video_list, name='video_list'),
    path('videos/<str:video_id>/', views.video_detail, name='video_detail'),
    path('videos/create/', views.video_create, name='video_create'),
    path('videos/<str:video_id>/like/', views.toggle_video_like, name='toggle_video_like'),
    path('videos/<str:video_id>/comment/', views.add_video_comment, name='add_video_comment'),
]