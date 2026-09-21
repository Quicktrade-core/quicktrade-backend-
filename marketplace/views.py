# marketplace/views.py
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.db import models
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
import random
import math
import json
import cloudinary.uploader

from core.models import User
from .models import Category, Listing, VideoListing, Comment
from social.models import Notification
from core.utils import (
    emit_notification,
    is_content_safe,
    parse_and_clean_hashtags,
)


# ============================================================================
# CATEGORY VIEWS
# ============================================================================

@csrf_exempt
def category_list(request):
    """
    Return all active categories ordered for the frontend strip.
    GET /marketplace/categories/
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET request required'}, status=405)

    cats = Category.objects.filter(is_active=True).order_by('order', 'name')

    data = [
        {
            'slug': c.slug,
            'name': c.name,
            'order': c.order,
            'image_url': c.image_url,
        }
        for c in cats
    ]

    return JsonResponse({
        'success': True,
        'count': len(data),
        'categories': data,
    })


# ============================================================================
# LISTING VIEWS - API ENDPOINTS
# ============================================================================

@csrf_exempt
def listing_list(request):
    """
    Get all listings - API endpoint.
    GET /marketplace/listings/
    Optional query param: ?category=<slug>
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET request required'}, status=405)

    listings = Listing.objects.filter(available_now=True).select_related('seller', 'category')

    # Optional category filter
    category_slug = request.GET.get('category')
    if category_slug and category_slug != 'all':
        listings = listings.filter(category__slug=category_slug)

    listings = listings.order_by('-created_at')

    # User location for distance
    user_location = None
    if request.user.is_authenticated:
        try:
            from user_profiles.models import Profile
            profile, _ = Profile.objects.get_or_create(user=request.user)
            user_location = {
                'x': profile.default_latitude,
                'y': profile.default_longitude,
            }
        except Exception:
            pass

    listings_data = []
    for listing in listings:
        distance = None
        if user_location:
            dx = listing.x - user_location['x']
            dy = listing.y - user_location['y']
            distance = math.sqrt(dx ** 2 + dy ** 2) * 100

        listings_data.append({
            'id': listing.id,
            'title': listing.title,
            'description': listing.description,
            'price': str(listing.price),
            'image_url': listing.image_url,
            'image_public_id': listing.image_public_id,
            'category': {
                'slug': listing.category.slug if listing.category else None,
                'name': listing.category.name if listing.category else None,
            },
            'seller': {
                'id': listing.seller.id,
                'name': listing.seller.get_full_name() or listing.seller.username,
                'email': listing.seller.email,
                'rating': listing.seller_rating,
            },
            'seller_rating': listing.seller_rating,
            'seller_integrity': listing.seller_integrity,
            'is_premium': listing.is_premium,
            'available_now': listing.available_now,
            'hashtags': listing.hashtags,
            'likes_count': listing.likes.count(),
            'views': listing.views,
            'created_at': listing.created_at.isoformat(),
            'distance': round(distance, 2) if distance else None,
        })

    return JsonResponse({
        'success': True,
        'count': len(listings_data),
        'listings': listings_data,
    })


@csrf_exempt
def listing_detail(request, listing_id):
    """
    Get a single listing - API endpoint.
    GET /marketplace/listings/{id}/
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET request required'}, status=405)

    listing = get_object_or_404(
        Listing.objects.select_related('seller', 'category'),
        id=listing_id,
    )

    # Increment view count
    listing.views = (listing.views or 0) + 1
    listing.save(update_fields=['views'])

    # Distance if authenticated
    distance = None
    if request.user.is_authenticated:
        try:
            from user_profiles.models import Profile
            profile, _ = Profile.objects.get_or_create(user=request.user)
            dx = listing.x - profile.default_latitude
            dy = listing.y - profile.default_longitude
            distance = math.sqrt(dx ** 2 + dy ** 2) * 100
        except Exception:
            pass

    # Recent comments
    comments = listing.comments.all().order_by('-created_at')[:10]
    comments_data = [
        {
            'id': c.id,
            'user': {
                'id': c.user.id,
                'name': c.user.get_full_name() or c.user.username,
            },
            'content': c.content,
            'created_at': c.created_at.isoformat(),
        }
        for c in comments
    ]

    return JsonResponse({
        'success': True,
        'listing': {
            'id': listing.id,
            'title': listing.title,
            'description': listing.description,
            'price': str(listing.price),
            'image_url': listing.image_url,
            'image_public_id': listing.image_public_id,
            'category': {
                'slug': listing.category.slug if listing.category else None,
                'name': listing.category.name if listing.category else None,
            },
            'seller': {
                'id': listing.seller.id,
                'name': listing.seller.get_full_name() or listing.seller.username,
                'email': listing.seller.email,
                'rating': listing.seller_rating,
                'integrity': listing.seller_integrity,
            },
            'seller_rating': listing.seller_rating,
            'seller_integrity': listing.seller_integrity,
            'is_premium': listing.is_premium,
            'available_now': listing.available_now,
            'hashtags': listing.hashtags,
            'likes_count': listing.likes.count(),
            'views': listing.views,
            'created_at': listing.created_at.isoformat(),
            'distance': round(distance, 2) if distance else None,
            'comments': comments_data,
        }
    })


@csrf_exempt
@login_required
def listing_create(request):
    """
    Create a new listing - API endpoint.
    POST /marketplace/listings/create/
    Body includes: category (slug)
    """
    # Check if user is a seller
    if request.user.current_mode == 'Buyer':
        return JsonResponse({
            'success': False,
            'error': 'Buyers cannot create listings. Switch to Seller mode.'
        }, status=403)

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    # Parse JSON data
    try:
        if request.content_type and 'application/json' in request.content_type:
            data = json.loads(request.body)
        else:
            data = request.POST
    except Exception:
        return JsonResponse({'success': False, 'error': 'Invalid JSON data'}, status=400)

    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    price = data.get('price')
    category_slug = (data.get('category') or '').strip()
    image_url = data.get('image_url', '')
    image_public_id = data.get('image_public_id', '')
    hashtags = data.get('hashtags', '')
    is_premium = data.get('is_premium', False)

    # Validate required fields
    if not title:
        return JsonResponse({'success': False, 'error': 'Title is required'}, status=400)
    if not price:
        return JsonResponse({'success': False, 'error': 'Price is required'}, status=400)
    if not category_slug:
        return JsonResponse({'success': False, 'error': 'Category is required'}, status=400)

    try:
        price = float(price)
    except ValueError:
        return JsonResponse({'success': False, 'error': 'Invalid price format'}, status=400)

    # Look up the category (must exist and be active)
    try:
        category = Category.objects.get(slug=category_slug, is_active=True)
    except Category.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': f'Unknown category "{category_slug}". Pick a valid category.'
        }, status=400)

    # Content safety check
    if not is_content_safe(description):
        return JsonResponse({
            'success': False,
            'error': 'Content contains prohibited terms'
        }, status=400)

    # Get user coordinates
    try:
        from user_profiles.models import Profile
        profile, _ = Profile.objects.get_or_create(user=request.user)
        x = profile.default_latitude
        y = profile.default_longitude
    except Exception:
        x = 6.5244
        y = 3.3792

    # Create listing
    listing = Listing.objects.create(
        seller=request.user,
        title=title,
        description=description,
        price=price,
        category=category,
        x=x,
        y=y,
        is_premium=is_premium,
        image_public_id=image_public_id or None,
        seller_rating=(request.user.trust_rating or 95.0) / 20,
        seller_integrity=request.user.trust_rating or 95.0,
    )

    # Optionally set the image URL (Cloudinary full URL if provided)
    if image_url:
        listing.image = image_url
        listing.save(update_fields=['image'])

    # Hashtags
    if hashtags:
        if isinstance(hashtags, str):
            listing.hashtags = parse_and_clean_hashtags(hashtags)
        else:
            listing.hashtags = hashtags
        listing.save(update_fields=['hashtags'])

    # Send notification
    emit_notification(
        request.user,
        f'Your listing "{title}" has been published under {category.name}!',
        'SYSTEM'
    )

    return JsonResponse({
        'success': True,
        'message': 'Listing created successfully!',
        'data': {
            'id': listing.id,
            'title': listing.title,
            'price': str(listing.price),
            'image_url': listing.image_url,
            'category': {
                'slug': category.slug,
                'name': category.name,
            },
        }
    })


@csrf_exempt
@login_required
def listing_edit(request, listing_id):
    """
    Edit a listing - API endpoint.
    PUT /marketplace/listings/{id}/edit/
    """
    listing = get_object_or_404(Listing, id=listing_id)

    # Check ownership
    if listing.seller != request.user:
        return JsonResponse({
            'success': False,
            'error': 'You do not have permission to edit this listing.'
        }, status=403)

    if request.method not in ('PUT', 'POST'):
        return JsonResponse({'success': False, 'error': 'PUT or POST request required'}, status=405)

    # Parse JSON data
    try:
        if request.content_type and 'application/json' in request.content_type:
            data = json.loads(request.body)
        else:
            data = request.POST
    except Exception:
        return JsonResponse({'success': False, 'error': 'Invalid JSON data'}, status=400)

    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    price = data.get('price')
    category_slug = (data.get('category') or '').strip()
    hashtags = data.get('hashtags', '')
    is_premium = data.get('is_premium', False)
    available_now = data.get('available_now', True)

    # Validate + assign
    if title:
        listing.title = title
    if description:
        listing.description = description
    if price:
        try:
            listing.price = float(price)
        except ValueError:
            return JsonResponse({'success': False, 'error': 'Invalid price format'}, status=400)

    # Category reassignment (optional but validated if provided)
    if category_slug:
        try:
            listing.category = Category.objects.get(slug=category_slug, is_active=True)
        except Category.DoesNotExist:
            return JsonResponse({
                'success': False,
                'error': f'Unknown category "{category_slug}".'
            }, status=400)

    listing.is_premium = is_premium
    listing.available_now = available_now

    if hashtags:
        if isinstance(hashtags, str):
            listing.hashtags = parse_and_clean_hashtags(hashtags)
        else:
            listing.hashtags = hashtags

    listing.save()

    emit_notification(
        request.user,
        f'Your listing "{listing.title}" has been updated!',
        'SYSTEM'
    )

    return JsonResponse({
        'success': True,
        'message': 'Listing updated successfully!',
        'data': {
            'id': listing.id,
            'title': listing.title,
            'category': {
                'slug': listing.category.slug if listing.category else None,
                'name': listing.category.name if listing.category else None,
            },
        }
    })


@csrf_exempt
@login_required
def listing_delete(request, listing_id):
    """
    Delete a listing - API endpoint.
    DELETE /marketplace/listings/{id}/delete/
    """
    listing = get_object_or_404(Listing, id=listing_id)

    # Check ownership
    if listing.seller != request.user:
        return JsonResponse({
            'success': False,
            'error': 'You do not have permission to delete this listing.'
        }, status=403)

    if request.method != 'DELETE':
        return JsonResponse({'success': False, 'error': 'DELETE request required'}, status=405)

    title = listing.title

    # Delete image from Cloudinary
    if listing.image_public_id:
        try:
            cloudinary.uploader.destroy(listing.image_public_id)
        except Exception:
            pass

    listing.delete()

    emit_notification(
        request.user,
        f'Your listing "{title}" has been deleted.',
        'SYSTEM'
    )

    return JsonResponse({
        'success': True,
        'message': 'Listing deleted successfully!'
    })


@csrf_exempt
@login_required
def toggle_like(request, listing_id):
    """
    Toggle like on a listing - API endpoint.
    POST /marketplace/listings/{id}/like/
    """
    listing = get_object_or_404(Listing, id=listing_id)
    user = request.user

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    if user in listing.likes.all():
        listing.likes.remove(user)
        liked = False
    else:
        listing.likes.add(user)
        liked = True

        # Notify seller
        if listing.seller != user:
            emit_notification(
                listing.seller,
                f'{user.get_full_name() or user.username} liked your listing "{listing.title}"',
                'LIKE',
                source_user=user,
                listing=listing,
            )

    return JsonResponse({
        'success': True,
        'liked': liked,
        'likes_count': listing.likes.count(),
    })


# ============================================================================
# VIDEO VIEWS
# ============================================================================

@csrf_exempt
def video_list(request):
    """
    Get all videos - API endpoint.
    GET /marketplace/videos/
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET request required'}, status=405)

    videos = VideoListing.objects.all().order_by('-created_at')

    videos_data = []
    for video in videos:
        videos_data.append({
            'id': video.id,
            'title': video.title,
            'caption': video.caption,
            'video_url': video.video_file.url if video.video_file else None,
            'creator': {
                'id': video.creator.id,
                'name': video.creator.get_full_name() or video.creator.username,
            },
            'views': video.views,
            'likes_count': video.likes.count(),
            'hashtags': video.hashtags,
            'created_at': video.created_at.isoformat(),
        })

    return JsonResponse({
        'success': True,
        'count': len(videos_data),
        'videos': videos_data,
    })


@csrf_exempt
def video_detail(request, video_id):
    """
    Get a single video - API endpoint.
    GET /marketplace/videos/{id}/
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET request required'}, status=405)

    video = get_object_or_404(VideoListing, id=video_id)

    # Increment view count
    video.views = (video.views or 0) + 1
    video.save(update_fields=['views'])

    # Recent comments
    comments = video.comments.all().order_by('-created_at')[:10]
    comments_data = [
        {
            'id': c.id,
            'user': {
                'id': c.user.id,
                'name': c.user.get_full_name() or c.user.username,
            },
            'content': c.content,
            'created_at': c.created_at.isoformat(),
        }
        for c in comments
    ]

    return JsonResponse({
        'success': True,
        'video': {
            'id': video.id,
            'title': video.title,
            'caption': video.caption,
            'video_url': video.video_file.url if video.video_file else None,
            'creator': {
                'id': video.creator.id,
                'name': video.creator.get_full_name() or video.creator.username,
            },
            'views': video.views,
            'likes_count': video.likes.count(),
            'hashtags': video.hashtags,
            'created_at': video.created_at.isoformat(),
            'comments': comments_data,
        }
    })


@csrf_exempt
@login_required
def video_create(request):
    """
    Create a new video - API endpoint.
    POST /marketplace/videos/create/
    """
    if request.user.current_mode == 'Buyer':
        return JsonResponse({
            'success': False,
            'error': 'Buyers cannot create videos. Switch to Seller mode.'
        }, status=403)

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    try:
        if request.content_type and 'application/json' in request.content_type:
            data = json.loads(request.body)
        else:
            data = request.POST
    except Exception:
        return JsonResponse({'success': False, 'error': 'Invalid JSON data'}, status=400)

    title = (data.get('title') or '').strip()
    caption = (data.get('caption') or '').strip()
    hashtags = data.get('hashtags', '')
    video_url = data.get('video_url', '')

    if not title:
        return JsonResponse({'success': False, 'error': 'Title is required'}, status=400)

    try:
        from user_profiles.models import Profile
        profile, _ = Profile.objects.get_or_create(user=request.user)
        x = profile.default_latitude
        y = profile.default_longitude
    except Exception:
        x = 6.5244
        y = 3.3792

    video = VideoListing.objects.create(
        creator=request.user,
        title=title,
        caption=caption,
        x=x,
        y=y,
    )

    if hashtags:
        if isinstance(hashtags, str):
            video.hashtags = parse_and_clean_hashtags(hashtags)
        else:
            video.hashtags = hashtags
        video.save(update_fields=['hashtags'])

    emit_notification(
        request.user,
        f'Your video "{title}" has been uploaded!',
        'SYSTEM'
    )

    return JsonResponse({
        'success': True,
        'message': 'Video created successfully!',
        'data': {
            'id': video.id,
            'title': video.title,
        }
    })


@csrf_exempt
@login_required
def toggle_video_like(request, video_id):
    """
    Toggle like on a video - API endpoint.
    POST /marketplace/videos/{id}/like/
    """
    video = get_object_or_404(VideoListing, id=video_id)
    user = request.user

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    if user in video.likes.all():
        video.likes.remove(user)
        liked = False
    else:
        video.likes.add(user)
        liked = True

        if video.creator != user:
            emit_notification(
                video.creator,
                f'{user.get_full_name() or user.username} liked your video "{video.title}"',
                'LIKE',
                source_user=user,
            )

    return JsonResponse({
        'success': True,
        'liked': liked,
        'likes_count': video.likes.count(),
    })


@csrf_exempt
@login_required
def add_video_comment(request, video_id):
    """
    Add a comment to a video - API endpoint.
    POST /marketplace/videos/{id}/comment/
    """
    video = get_object_or_404(VideoListing, id=video_id)

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    try:
        if request.content_type and 'application/json' in request.content_type:
            data = json.loads(request.body)
        else:
            data = request.POST
    except Exception:
        return JsonResponse({'success': False, 'error': 'Invalid JSON data'}, status=400)

    content = (data.get('content') or '').strip()

    if not content:
        return JsonResponse({'success': False, 'error': 'Comment is required'}, status=400)

    if not is_content_safe(content):
        return JsonResponse({
            'success': False,
            'error': 'Content contains prohibited terms'
        }, status=400)

    comment = Comment.objects.create(
        user=request.user,
        content=content,
        video=video,
    )

    if video.creator != request.user:
        emit_notification(
            video.creator,
            f'{request.user.get_full_name() or request.user.username} commented on your video',
            'COMMENT',
            source_user=request.user,
        )

    return JsonResponse({
        'success': True,
        'message': 'Comment added successfully!',
        'data': {
            'id': comment.id,
            'content': comment.content,
            'created_at': comment.created_at.isoformat(),
        }
    })