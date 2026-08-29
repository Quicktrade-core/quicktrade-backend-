from django.urls import path
from . import views

app_name = 'marketplace'

urlpatterns = [
    # Listings
    path('listings/', views.listing_list, name='listing_list'),
    path('listings/<str:listing_id>/', views.listing_detail, name='listing_detail'),
    path('listings/create/', views.listing_create, name='listing_create'),
    path('listings/<str:listing_id>/edit/', views.listing_edit, name='listing_edit'),
    path('listings/<str:listing_id>/delete/', views.listing_delete, name='listing_delete'),
    path('listings/<str:listing_id>/like/', views.toggle_like, name='toggle_like'),
    
    # Videos
    path('videos/', views.video_list, name='video_list'),
    path('videos/<str:video_id>/', views.video_detail, name='video_detail'),
    path('videos/create/', views.video_create, name='video_create'),
    path('videos/<str:video_id>/like/', views.toggle_video_like, name='toggle_video_like'),
    
    # Comments
    path('listings/<str:listing_id>/comment/', views.add_comment, name='add_comment'),
    path('videos/<str:video_id>/comment/', views.add_video_comment, name='add_video_comment'),
    path('comment/<str:comment_id>/edit/', views.edit_comment, name='edit_comment'),
    path('comment/<str:comment_id>/delete/', views.delete_comment, name='delete_comment'),
    path('comment/<str:comment_id>/report/', views.report_comment, name='report_comment'),
    
    # FYP Comments
    path('fyp/<str:video_id>/comment/', views.fyp_comment_section, name='fyp_comment'),
    
    # Search
    path('search/', views.search_listings, name='search'),
    
    # Hashtags
    path('hashtag/<str:tag>/', views.hashtag_listings, name='hashtag_listings'),
]