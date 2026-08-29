from django.urls import path
from . import views

app_name = 'social'

urlpatterns = [
    # Follow
    path('follow/<str:user_id>/', views.toggle_follow, name='toggle_follow'),
    path('followers/<str:user_id>/', views.followers_list, name='followers'),
    path('following/<str:user_id>/', views.following_list, name='following'),
    
    # Notifications
    path('notifications/', views.notification_list, name='notification_list'),
    path('notifications/<int:notif_id>/read/', views.mark_notification_read, name='mark_read'),
    path('notifications/mark-all-read/', views.mark_all_read, name='mark_all_read'),
    path('notifications/clear/', views.clear_notifications, name='clear_notifications'),
    
    # Likes
    path('like/listing/<str:listing_id>/', views.toggle_listing_like, name='like_listing'),
    path('like/video/<str:video_id>/', views.toggle_video_like, name='like_video'),
    
    # Reports
    path('report/user/<str:user_id>/', views.report_user, name='report_user'),
    path('report/listing/<str:listing_id>/', views.report_listing, name='report_listing'),
    path('report/video/<str:video_id>/', views.report_video, name='report_video'),
    path('reports/', views.my_reports, name='my_reports'),
    path('reports/<str:ticket_id>/', views.report_detail, name='report_detail'),
    
    # Scam Report
    path('scam-report/', views.scam_report_engine, name='scam_report'),
    
    # Public Profiles
    path('public/<str:user_id>/', views.public_profile, name='public_profile'),
    path('public/<str:user_id>/posts/', views.public_posts, name='public_posts'),
    
    # Admin Chat
    path('admin-chat/', views.admin_chat_room, name='admin_chat'),
    path('admin-chat/send/', views.send_admin_message, name='send_admin_message'),
]