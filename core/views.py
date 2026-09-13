# core/views.py
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.http import JsonResponse
from django.db import models
import datetime
import random
import math

# Import User from core.models
from core.models import User

# Import models from other apps
from marketplace.models import Listing, VideoListing, Comment
from transactions.models import CartItem, Deal
from social.models import Notification

# Profile lives in user_profiles
from user_profiles.models import Profile

# Import from core.utils
from core.utils import (
    emit_notification,
    get_scrolling_mvp_ticker,
    is_content_safe,
    initialize_mode_epoch_timer,
    generate_otp,
    generate_otp_expiry,
    validate_password_strength,
    validate_email,
    check_trading_hours,
    get_calculated_hours_to_open,
    verify_secure_pin,
    check_lock_active,
    get_remaining_lock_time,
    format_lock_time,
    parse_and_clean_hashtags,
    update_reputation_ledger,
    get_penalty_key,
    run_secure_auth_challenge,
    ensure_secure_pin_configured,
    verify_face_id_biometric,
    is_account_locked,
    hash_password,
)


# ============================================================================
# DASHBOARD
# ============================================================================

@login_required
def dashboard(request):
    """Main dashboard view"""
    user = request.user
    profile, created = Profile.objects.get_or_create(user=user)

    # Cart items
    cart_items = CartItem.objects.filter(user=user)

    # Recent unread notifications
    notifications = Notification.objects.filter(user=user, read=False)[:5]

    # Nearby listings
    listings = Listing.objects.filter(available_now=True)[:20]

    for listing in listings:
        dx = listing.x - profile.default_latitude
        dy = listing.y - profile.default_longitude
        listing.calculated_distance = math.sqrt(dx ** 2 + dy ** 2) * 100

    videos = VideoListing.objects.all()[:10]

    current_hour = datetime.datetime.now().hour

    ticker = get_scrolling_mvp_ticker(user, profile.proximity_filter)

    context = {
        'user': user,
        'profile': profile,
        'cart_items': cart_items,
        'notifications': notifications,
        'listings': listings,
        'videos': videos,
        'current_hour': current_hour,
        'ticker': ticker,
        'is_night': current_hour >= 18 or current_hour < 8,
    }
    return render(request, 'core/dashboard.html', context)


# ============================================================================
# HOME FEED
# ============================================================================

@login_required
def home_feed(request):
    """Home feed with proximity filtering"""
    user = request.user
    profile, created = Profile.objects.get_or_create(user=user)

    proximity = request.session.get('proximity_filter', profile.proximity_filter)

    if request.method == 'POST':
        new_proximity = request.POST.get('proximity')
        if new_proximity:
            try:
                proximity = float(new_proximity)
                request.session['proximity_filter'] = proximity
                profile.proximity_filter = proximity
                profile.save()
                messages.success(request, f'Proximity filter updated to {proximity}km')
            except ValueError:
                messages.error(request, 'Invalid proximity value')

    listings = Listing.objects.filter(available_now=True)

    filtered_listings = []
    for listing in listings:
        dx = listing.x - profile.default_latitude
        dy = listing.y - profile.default_longitude
        distance = math.sqrt(dx ** 2 + dy ** 2) * 100
        listing.calculated_distance = distance
        if distance <= proximity:
            filtered_listings.append(listing)

    videos = VideoListing.objects.all()[:10]

    context = {
        'listings': filtered_listings,
        'videos': videos,
        'proximity': proximity,
        'user': user,
    }
    return render(request, 'core/home_feed.html', context)


# ============================================================================
# PANACHE TAB
# ============================================================================

@login_required
def panache_tab(request):
    """Panache lifestyle tab"""
    return render(request, 'core/panache.html')


# ============================================================================
# UPLOAD TAB
# ============================================================================

@login_required
def upload_tab(request):
    """Upload tab for sellers and hybrids"""
    if request.user.current_mode == 'Buyer':
        messages.error(request, 'Buyers do not have access to the Upload Tab')
        return redirect('core:dashboard')

    if request.method == 'POST':
        upload_type = request.POST.get('upload_type')

        if upload_type == 'product':
            return handle_product_upload(request)
        elif upload_type == 'video':
            return handle_video_upload(request)

    return render(request, 'core/upload.html')


def handle_product_upload(request):
    """Handle product listing upload"""
    title = request.POST.get('title')
    description = request.POST.get('description')
    price = request.POST.get('price')
    image = request.FILES.get('image')
    hashtags = request.POST.get('hashtags', '')

    if not title or not price:
        messages.error(request, 'Title and price are required')
        return render(request, 'core/upload.html')

    try:
        price = float(price)
    except ValueError:
        messages.error(request, 'Invalid price format')
        return render(request, 'core/upload.html')

    if not is_content_safe(description):
        messages.error(request, 'Content contains prohibited terms')
        return render(request, 'core/upload.html')

    profile, _ = Profile.objects.get_or_create(user=request.user)
    listing = Listing.objects.create(
        seller=request.user,
        title=title,
        description=description,
        price=price,
        image=image,
        x=profile.default_latitude,
        y=profile.default_longitude,
    )

    if hashtags:
        listing.hashtags = [tag.strip() for tag in hashtags.split(',') if tag.strip()]
        listing.save()

    emit_notification(
        request.user,
        f'Your listing "{title}" has been published!',
        'SYSTEM'
    )

    messages.success(request, 'Listing created successfully!')
    return redirect('core:home_feed')


def handle_video_upload(request):
    """Handle video upload"""
    title = request.POST.get('video_title')
    caption = request.POST.get('caption')
    video_file = request.FILES.get('video_file')
    hashtags = request.POST.get('video_hashtags', '')

    if not title or not video_file:
        messages.error(request, 'Title and video file are required')
        return render(request, 'core/upload.html')

    if not is_content_safe(caption):
        messages.error(request, 'Content contains prohibited terms')
        return render(request, 'core/upload.html')

    profile, _ = Profile.objects.get_or_create(user=request.user)
    video = VideoListing.objects.create(
        creator=request.user,
        title=title,
        caption=caption,
        video_file=video_file,
        x=profile.default_latitude,
        y=profile.default_longitude,
    )

    if hashtags:
        video.hashtags = [tag.strip() for tag in hashtags.split(',') if tag.strip()]
        video.save()

    emit_notification(
        request.user,
        f'Your video "{title}" has been uploaded to FYP!',
        'SYSTEM'
    )

    messages.success(request, 'Video uploaded successfully!')
    return redirect('core:fyp')


# ============================================================================
# UNIFIED SEARCH
# ============================================================================

@login_required
def unified_search(request):
    """Unified search for users, listings, and hashtags"""
    query = request.GET.get('q', '')

    if not query:
        return render(request, 'core/search.html')

    results = {
        'users': [],
        'listings': [],
        'videos': [],
        'hashtags': [],
        'hashtag_listings': [],
        'hashtag_videos': [],
    }

    if not query.startswith('#'):
        users = User.objects.filter(
            models.Q(username__icontains=query) |
            models.Q(first_name__icontains=query) |
            models.Q(last_name__icontains=query)
        )[:10]
        results['users'] = users

    listings = Listing.objects.filter(
        models.Q(title__icontains=query) |
        models.Q(description__icontains=query)
    )[:10]
    results['listings'] = listings

    videos = VideoListing.objects.filter(
        models.Q(title__icontains=query) |
        models.Q(caption__icontains=query)
    )[:10]
    results['videos'] = videos

    if query.startswith('#'):
        hashtag = query.lower()
        results['hashtag_listings'] = Listing.objects.filter(hashtags__contains=[hashtag])
        results['hashtag_videos'] = VideoListing.objects.filter(hashtags__contains=[hashtag])

    return render(request, 'core/search_results.html', {
        'query': query,
        'results': results,
    })


# ============================================================================
# MY SPATIAL GRID POSTS
# ============================================================================

@login_required
def my_spatial_grid_posts(request):
    """View user's own listings and videos"""
    user = request.user

    my_listings = Listing.objects.filter(seller=user)
    my_videos = VideoListing.objects.filter(creator=user)

    context = {
        'listings': my_listings,
        'videos': my_videos,
        'user': user,
    }
    return render(request, 'core/my_posts.html', context)


# ============================================================================
# NOTIFICATIONS INBOX
# ============================================================================

@login_required
def notifications_inbox(request):
    """View all notifications"""
    user = request.user

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'clear':
            Notification.objects.filter(user=user).delete()
            messages.success(request, 'All notifications cleared')
            return redirect('core:notifications')
        elif action == 'mark_all_read':
            Notification.objects.filter(user=user, read=False).update(read=True)
            messages.success(request, 'All notifications marked as read')
            return redirect('core:notifications')

    notifications = Notification.objects.filter(user=user).order_by('-created_at')

    context = {
        'notifications': notifications,
        'unread_count': notifications.filter(read=False).count(),
    }
    return render(request, 'core/notifications.html', context)


# ============================================================================
# FOR YOU PAGE (FYP)
# ============================================================================

@login_required
def for_you_page(request):
    """For You Page with video feed"""
    videos = VideoListing.objects.all().order_by('-created_at')

    muted_keywords = request.session.get('muted_keywords', [])

    if muted_keywords:
        filtered_videos = []
        for video in videos:
            should_skip = False
            for kw in muted_keywords:
                if kw.lower() in video.title.lower() or kw.lower() in video.caption.lower():
                    should_skip = True
                    break
            if not should_skip:
                filtered_videos.append(video)
        videos = filtered_videos

    context = {
        'videos': videos,
        'user': request.user,
    }
    return render(request, 'core/fyp.html', context)


# ============================================================================
# MVP TICKER (AJAX)
# ============================================================================

@login_required
def get_mvp_ticker(request):
    """AJAX endpoint for MVP ticker"""
    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)
    ticker = get_scrolling_mvp_ticker(user, profile.proximity_filter)
    return JsonResponse({'ticker': ticker})