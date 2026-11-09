# marketplace/views.py
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.db import models
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.db import transaction as db_transaction
import random
import math
import json
import cloudinary.uploader

from core.models import User
from core.decorators import api_login_required
from .models import Category, Listing, VideoListing, Comment
from social.models import Notification
from core.utils import (
    emit_notification,
    is_content_safe,
    parse_and_clean_hashtags,
)


# ============================================================================
# CATEGORY ENDPOINT
# ============================================================================

@csrf_exempt
def category_list(request):
    """GET /marketplace/categories/"""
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
    return JsonResponse({'success': True, 'count': len(data), 'categories': data})


# ============================================================================
# LISTING LIST / DETAIL
# ============================================================================
@csrf_exempt
def listing_list(request):
    """
    GET /marketplace/listings/

    Query params:
      ?category=<slug>       filter by category
      ?type=ticket|product   filter by listing type
      ?q=<term>              advanced search (relevance-ranked + synonyms + suggestions)
      ?page=1
      ?page_size=30
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET request required'}, status=405)

    from django.core.paginator import Paginator, EmptyPage
    from django.db.models import Count
    from core.search_utils import (
        build_search_query,
        build_suggestions,
        extract_related_terms,
        highlight_matches,
    )

    qs = (
        Listing.objects
        .filter(available_now=True)
        .select_related('seller', 'category')
        .annotate(likes_count=Count('likes', distinct=True))
        .order_by('-created_at')
    )

    category_slug = request.GET.get('category')
    if category_slug and category_slug != 'all':
        qs = qs.filter(category__slug=category_slug)

    listing_type = request.GET.get('type')
    if listing_type in ('ticket', 'product'):
        qs = qs.filter(type=listing_type)

    q = (request.GET.get('q') or '').strip()

    # ---- Advanced search ----
    suggestions = []
    if q:
        qs = build_search_query(qs, q)

    # ---- pagination ----
    try:
        page_num = max(1, int(request.GET.get('page', 1)))
    except (ValueError, TypeError):
        page_num = 1

    try:
        page_size = int(request.GET.get('page_size', 30))
    except (ValueError, TypeError):
        page_size = 30
    page_size = max(1, min(page_size, 60))

    paginator = Paginator(qs, page_size)

    try:
        page = paginator.page(page_num)
    except EmptyPage:
        page = None

    # ---- user location ----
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

    data = []
    if page:
        for listing in page.object_list:
            distance = None
            if user_location:
                dx = listing.x - user_location['x']
                dy = listing.y - user_location['y']
                distance = math.sqrt(dx ** 2 + dy ** 2) * 100

            item = _listing_summary(listing, distance, likes_count=listing.likes_count)

            # Add match highlighting when a query is present
            if q:
                item['highlighted_title'] = highlight_matches(listing.title, q)
                item['highlighted_description'] = highlight_matches(listing.description, q)
            data.append(item)

    # ---- "Did you mean?" ----
    if q and len(data) < 3:
        # Only bother when the results are thin
        candidate_titles = (
            Listing.objects
            .filter(available_now=True)
            .values_list('title', flat=True)[:500]
        )
        suggestions = build_suggestions(q, list(candidate_titles))

    # ---- Related keywords ----
    related_terms = extract_related_terms(data) if data else []

    total = paginator.count

    return JsonResponse({
        'success': True,
        'count': len(data),
        'total': total,
        'page': page_num,
        'page_size': page_size,
        'has_more': bool(page and page.has_next()),
        'query': q,
        'suggestions': suggestions,
        'related_terms': related_terms,
        'listings': data,
    })

@csrf_exempt
def listing_detail(request, listing_id):
    """GET /marketplace/listings/{id}/"""
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET request required'}, status=405)

    listing = get_object_or_404(
        Listing.objects.select_related('seller', 'category'),
        id=listing_id,
    )

    listing.views = (listing.views or 0) + 1
    listing.save(update_fields=['views'])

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

    comments = listing.comments.all().order_by('-created_at')[:10]
    comments_data = [
        {
            'id': c.id,
            'user': {'id': c.user.id, 'name': c.user.get_full_name() or c.user.username},
            'content': c.content,
            'created_at': c.created_at.isoformat(),
        }
        for c in comments
    ]

    payload = _listing_summary(listing, distance)
    payload['comments'] = comments_data

    return JsonResponse({'success': True, 'listing': payload})

def _listing_summary(listing, distance=None, likes_count=None):
    """Shared listing payload shape for list + detail."""
    data = {
        'id': listing.id,
        'title': listing.title,
        'description': listing.description,
        'type': listing.type,
        'price': str(listing.price),
        'buyer_price': str(listing.buyer_price),
        'seller_payout': str(listing.seller_payout),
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
        # use annotation if provided; else fall back to a query (detail path only)
        'likes_count': likes_count if likes_count is not None else listing.likes.count(),
        'views': listing.views,
        'created_at': listing.created_at.isoformat(),
        'distance': round(distance, 2) if distance else None,
    }

    if listing.type == 'ticket':
        data['ticket'] = {
            'event_name': listing.event_name,
            'event_date': listing.event_date.isoformat() if listing.event_date else None,
            'event_end_time': listing.event_end_time.isoformat() if listing.event_end_time else None,
            'event_venue': listing.event_venue,
            'tier_badge': listing.tier_badge,
            'ticket_capacity': listing.ticket_capacity,
            'tickets_sold': listing.tickets_sold,
            'remaining_capacity': listing.remaining_capacity,
            'is_sold_out': listing.is_sold_out,
            'authorized_scanners_count': len(listing.authorized_scanners or []),
        }

    return data

# ============================================================================
# LISTING CREATE / EDIT / DELETE
# ============================================================================

@csrf_exempt
@api_login_required
def listing_create(request):
    """
    POST /marketplace/listings/create/
    Body includes type='product'|'ticket'. Ticket adds event fields.
    """
    if request.user.current_mode == 'Buyer':
        return JsonResponse({
            'success': False,
            'error': 'Buyers cannot create listings. Switch to Seller mode.'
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

    listing_type = (data.get('type') or 'product').strip().lower()
    if listing_type not in ('product', 'ticket'):
        return JsonResponse({'success': False, 'error': 'Invalid listing type.'}, status=400)

    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    price = data.get('price')
    category_slug = (data.get('category') or '').strip()
    image_url = data.get('image_url', '')
    image_public_id = data.get('image_public_id', '')
    hashtags = data.get('hashtags', '')
    is_premium = data.get('is_premium', False)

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

    try:
        category = Category.objects.get(slug=category_slug, is_active=True)
    except Category.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': f'Unknown category "{category_slug}".'
        }, status=400)

    if not is_content_safe(description):
        return JsonResponse({
            'success': False,
            'error': 'Content contains prohibited terms'
        }, status=400)

    # Ticket-specific validation
    ticket_fields = {}
    if listing_type == 'ticket':
        event_name = (data.get('event_name') or title).strip()
        event_venue = (data.get('event_venue') or '').strip()
        event_date_str = data.get('event_date')
        event_end_str = data.get('event_end_time')
        tier_badge = (data.get('tier_badge') or '').strip()
        ticket_capacity = data.get('ticket_capacity')

        if not event_date_str:
            return JsonResponse({'success': False, 'error': 'event_date is required for tickets'}, status=400)
        if not event_end_str:
            return JsonResponse({'success': False, 'error': 'event_end_time is required for tickets'}, status=400)

        try:
            from django.utils.dateparse import parse_datetime
            event_date = parse_datetime(event_date_str)
            event_end_time = parse_datetime(event_end_str)
            if not event_date or not event_end_time:
                raise ValueError()
        except Exception:
            return JsonResponse({
                'success': False,
                'error': 'Invalid event date format. Use ISO 8601.'
            }, status=400)

        if event_end_time <= event_date:
            return JsonResponse({
                'success': False,
                'error': 'event_end_time must be after event_date.'
            }, status=400)

        if ticket_capacity is not None and ticket_capacity != '':
            try:
                ticket_capacity = int(ticket_capacity)
                if ticket_capacity <= 0:
                    raise ValueError()
            except (ValueError, TypeError):
                return JsonResponse({
                    'success': False,
                    'error': 'ticket_capacity must be a positive integer.'
                }, status=400)
        else:
            ticket_capacity = None

        ticket_fields = {
            'event_name': event_name,
            'event_date': event_date,
            'event_end_time': event_end_time,
            'event_venue': event_venue,
            'tier_badge': tier_badge,
            'ticket_capacity': ticket_capacity,
            'tickets_sold': 0,
            'is_sold_out': False,
            'authorized_scanners': [],
            'reschedule_history': [],
        }

    # Coordinates
    try:
        from user_profiles.models import Profile
        profile, _ = Profile.objects.get_or_create(user=request.user)
        x = profile.default_latitude
        y = profile.default_longitude
    except Exception:
        x = 6.5244
        y = 3.3792

    listing = Listing.objects.create(
        seller=request.user,
        title=title,
        description=description,
        type=listing_type,
        price=price,
        category=category,
        x=x, y=y,
        is_premium=is_premium,
        image_public_id=image_public_id or None,
        seller_rating=(request.user.trust_rating or 95.0) / 20,
        seller_integrity=request.user.trust_rating or 95.0,
        **ticket_fields,
    )

    if image_url:
        listing.image = image_url
        listing.save(update_fields=['image'])

    if hashtags:
        if isinstance(hashtags, str):
            listing.hashtags = parse_and_clean_hashtags(hashtags)
        else:
            listing.hashtags = hashtags
        listing.save(update_fields=['hashtags'])

    emit_notification(
        request.user,
        f'Your {listing_type} "{title}" has been published under {category.name}!',
        'SYSTEM'
    )

    return JsonResponse({
        'success': True,
        'message': f'{listing_type.title()} created successfully!',
        'data': {
            'id': listing.id,
            'title': listing.title,
            'type': listing.type,
            'price': str(listing.price),
            'image_url': listing.image_url,
            'category': {'slug': category.slug, 'name': category.name},
        }
    })


@csrf_exempt
@api_login_required
def listing_edit(request, listing_id):
    """PUT/POST /marketplace/listings/{id}/edit/"""
    listing = get_object_or_404(Listing, id=listing_id)

    if listing.seller != request.user:
        return JsonResponse({'success': False, 'error': 'Not your listing.'}, status=403)

    if request.method not in ('PUT', 'POST'):
        return JsonResponse({'success': False, 'error': 'PUT or POST required'}, status=405)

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

    if title:
        listing.title = title
    if description:
        listing.description = description
    if price:
        try:
            listing.price = float(price)
        except ValueError:
            return JsonResponse({'success': False, 'error': 'Invalid price format'}, status=400)

    if category_slug:
        try:
            listing.category = Category.objects.get(slug=category_slug, is_active=True)
        except Category.DoesNotExist:
            return JsonResponse({'success': False, 'error': f'Unknown category "{category_slug}".'}, status=400)

    listing.is_premium = is_premium
    listing.available_now = available_now

    if hashtags:
        if isinstance(hashtags, str):
            listing.hashtags = parse_and_clean_hashtags(hashtags)
        else:
            listing.hashtags = hashtags

    listing.save()

    return JsonResponse({
        'success': True,
        'message': 'Listing updated.',
        'data': {'id': listing.id, 'title': listing.title},
    })


@csrf_exempt
@api_login_required
def listing_delete(request, listing_id):
    """DELETE /marketplace/listings/{id}/delete/"""
    listing = get_object_or_404(Listing, id=listing_id)
    if listing.seller != request.user:
        return JsonResponse({'success': False, 'error': 'Not your listing.'}, status=403)
    if request.method != 'DELETE':
        return JsonResponse({'success': False, 'error': 'DELETE required'}, status=405)

    title = listing.title
    if listing.image_public_id:
        try:
            cloudinary.uploader.destroy(listing.image_public_id)
        except Exception:
            pass
    listing.delete()
    emit_notification(request.user, f'Listing "{title}" deleted.', 'SYSTEM')
    return JsonResponse({'success': True, 'message': 'Deleted.'})


@csrf_exempt
@api_login_required
def toggle_like(request, listing_id):
    """POST /marketplace/listings/{id}/like/"""
    listing = get_object_or_404(Listing, id=listing_id)
    user = request.user
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    if user in listing.likes.all():
        listing.likes.remove(user); liked = False
    else:
        listing.likes.add(user); liked = True
        if listing.seller != user:
            emit_notification(
                listing.seller,
                f'{user.get_full_name() or user.username} liked your listing "{listing.title}"',
                'LIKE', source_user=user, listing=listing,
            )
    return JsonResponse({'success': True, 'liked': liked, 'likes_count': listing.likes.count()})


# ============================================================================
# TICKET — SCANNER MANAGEMENT  (DORMANT — seller app will call these)
# ============================================================================

@csrf_exempt
@api_login_required
def add_scanner(request, listing_id):
    """
    DORMANT — sellers app will call this to grant an usher access.
    POST /marketplace/tickets/{id}/scanners/add/
    Body: { "user_id": 123 }
    """
    listing = get_object_or_404(Listing, id=listing_id)

    if listing.type != 'ticket':
        return JsonResponse({'success': False, 'error': 'Not a ticket listing.'}, status=400)
    if listing.seller != request.user:
        return JsonResponse({'success': False, 'error': 'Only the event host can manage scanners.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    data = json.loads(request.body or '{}')
    user_id = data.get('user_id')
    if not user_id:
        return JsonResponse({'success': False, 'error': 'user_id is required.'}, status=400)

    try:
        scanner = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'User not found.'}, status=404)

    scanners = listing.authorized_scanners or []
    if scanner.id in scanners:
        return JsonResponse({'success': False, 'error': 'Already an authorized scanner.'}, status=400)
    if len(scanners) >= 50:
        return JsonResponse({'success': False, 'error': 'Maximum 50 scanners reached.'}, status=400)

    scanners.append(scanner.id)
    listing.authorized_scanners = scanners
    listing.save(update_fields=['authorized_scanners'])

    emit_notification(scanner, f'You have been authorized to scan tickets for "{listing.event_name}".', 'SYSTEM')
    return JsonResponse({'success': True, 'scanners': scanners})


@csrf_exempt
@api_login_required
def remove_scanner(request, listing_id):
    """
    DORMANT — sellers app will call this to revoke an usher.
    POST /marketplace/tickets/{id}/scanners/remove/
    Body: { "user_id": 123 }
    """
    listing = get_object_or_404(Listing, id=listing_id)

    if listing.type != 'ticket':
        return JsonResponse({'success': False, 'error': 'Not a ticket listing.'}, status=400)
    if listing.seller != request.user:
        return JsonResponse({'success': False, 'error': 'Only the event host can manage scanners.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    data = json.loads(request.body or '{}')
    user_id = data.get('user_id')
    if not user_id:
        return JsonResponse({'success': False, 'error': 'user_id is required.'}, status=400)

    scanners = [s for s in (listing.authorized_scanners or []) if s != user_id]
    listing.authorized_scanners = scanners
    listing.save(update_fields=['authorized_scanners'])
    return JsonResponse({'success': True, 'scanners': scanners})


@csrf_exempt
@api_login_required
def reschedule_event(request, listing_id):
    """
    DORMANT — sellers app will call this to reschedule an event.
    POST /marketplace/tickets/{id}/reschedule/
    Body: { "event_date": "ISO", "event_end_time": "ISO" }

    On success, notifies every buyer with an ACTIVE ticket.
    """
    from django.utils.dateparse import parse_datetime
    from transactions.models import Ticket

    listing = get_object_or_404(Listing, id=listing_id)

    if listing.type != 'ticket':
        return JsonResponse({'success': False, 'error': 'Not a ticket listing.'}, status=400)
    if listing.seller != request.user:
        return JsonResponse({'success': False, 'error': 'Only the host can reschedule.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    data = json.loads(request.body or '{}')
    new_start = parse_datetime(data.get('event_date') or '')
    new_end = parse_datetime(data.get('event_end_time') or '')

    if not new_start or not new_end or new_end <= new_start:
        return JsonResponse({'success': False, 'error': 'Invalid new dates.'}, status=400)

    old_start = listing.event_date
    old_end = listing.event_end_time

    history = listing.reschedule_history or []
    history.append({
        'from_start': old_start.isoformat() if old_start else None,
        'from_end': old_end.isoformat() if old_end else None,
        'to_start': new_start.isoformat(),
        'to_end': new_end.isoformat(),
        'changed_at': timezone.now().isoformat(),
        'changed_by': request.user.id,
    })

    listing.event_date = new_start
    listing.event_end_time = new_end
    listing.reschedule_history = history
    listing.save(update_fields=['event_date', 'event_end_time', 'reschedule_history'])

    # Notify every buyer with an ACTIVE ticket
    active_tickets = Ticket.objects.filter(listing=listing, status='ACTIVE').select_related('buyer')
    for ticket in active_tickets:
        emit_notification(
            ticket.buyer,
            f'Event "{listing.event_name}" has been rescheduled to {new_start.strftime("%b %d, %Y %I:%M %p")}.',
            'ALERT',
            listing=listing,
        )

    return JsonResponse({
        'success': True,
        'message': f'Event rescheduled. {active_tickets.count()} buyers notified.',
        'history': history,
    })


# ============================================================================
# VIDEO — unchanged
# ============================================================================

@csrf_exempt
def video_list(request):
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)

    videos = VideoListing.objects.all().order_by('-created_at')
    data = [{
        'id': v.id, 'title': v.title, 'caption': v.caption,
        'video_url': v.video_file.url if v.video_file else None,
        'creator': {'id': v.creator.id, 'name': v.creator.get_full_name() or v.creator.username},
        'views': v.views, 'likes_count': v.likes.count(),
        'hashtags': v.hashtags, 'created_at': v.created_at.isoformat(),
    } for v in videos]
    return JsonResponse({'success': True, 'count': len(data), 'videos': data})


@csrf_exempt
def video_detail(request, video_id):
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)
    video = get_object_or_404(VideoListing, id=video_id)
    video.views = (video.views or 0) + 1
    video.save(update_fields=['views'])
    return JsonResponse({
        'success': True,
        'video': {
            'id': video.id, 'title': video.title, 'caption': video.caption,
            'video_url': video.video_file.url if video.video_file else None,
            'creator': {'id': video.creator.id, 'name': video.creator.get_full_name() or video.creator.username},
            'views': video.views, 'likes_count': video.likes.count(),
            'hashtags': video.hashtags, 'created_at': video.created_at.isoformat(),
        }
    })



@csrf_exempt
@api_login_required
def video_create(request):
    if request.user.current_mode == 'Buyer':
        return JsonResponse({'success': False, 'error': 'Buyers cannot create videos.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    data = json.loads(request.body or '{}')
    title = (data.get('title') or '').strip()
    caption = (data.get('caption') or '').strip()
    hashtags = data.get('hashtags', '')

    if not title:
        return JsonResponse({'success': False, 'error': 'Title is required'}, status=400)

    try:
        from user_profiles.models import Profile
        profile, _ = Profile.objects.get_or_create(user=request.user)
        x, y = profile.default_latitude, profile.default_longitude
    except Exception:
        x, y = 6.5244, 3.3792

    video = VideoListing.objects.create(creator=request.user, title=title, caption=caption, x=x, y=y)
    if hashtags:
        video.hashtags = parse_and_clean_hashtags(hashtags) if isinstance(hashtags, str) else hashtags
        video.save(update_fields=['hashtags'])

    return JsonResponse({'success': True, 'data': {'id': video.id, 'title': video.title}})


@csrf_exempt
@api_login_required
def toggle_video_like(request, video_id):
    video = get_object_or_404(VideoListing, id=video_id)
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)
    user = request.user
    if user in video.likes.all():
        video.likes.remove(user); liked = False
    else:
        video.likes.add(user); liked = True
        if video.creator != user:
            emit_notification(video.creator, f'{user.username} liked your video.', 'LIKE', source_user=user)
    return JsonResponse({'success': True, 'liked': liked, 'likes_count': video.likes.count()})


@csrf_exempt
@api_login_required
def add_video_comment(request, video_id):
    video = get_object_or_404(VideoListing, id=video_id)
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)
    data = json.loads(request.body or '{}')
    content = (data.get('content') or '').strip()
    if not content:
        return JsonResponse({'success': False, 'error': 'Comment is required'}, status=400)
    if not is_content_safe(content):
        return JsonResponse({'success': False, 'error': 'Prohibited content.'}, status=400)

    comment = Comment.objects.create(user=request.user, content=content, video=video)
    if video.creator != request.user:
        emit_notification(video.creator, f'{request.user.username} commented on your video.', 'COMMENT', source_user=request.user)
    return JsonResponse({'success': True, 'data': {'id': comment.id, 'content': comment.content}})


@csrf_exempt
def search_suggest(request):
    """
    GET /marketplace/search/suggest/?q=<term>

    Lightweight autocomplete endpoint. Returns:
      - up to 5 matching listing titles
      - up to 3 category suggestions
      - up to 3 hashtag suggestions

    Fast — only scans the first ~200 rows of titles. No pagination needed.
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)

    from django.db.models import Q
    from marketplace.models import Category

    q = (request.GET.get('q') or '').strip()
    if not q:
        return JsonResponse({'success': True, 'titles': [], 'categories': [], 'hashtags': []})

    # Titles
    titles = list(
        Listing.objects
        .filter(available_now=True)
        .filter(Q(title__icontains=q) | Q(hashtags__icontains=q))
        .values_list('title', flat=True)
        .distinct()[:5]
    )

    # Categories
    categories = list(
        Category.objects
        .filter(is_active=True)
        .filter(name__icontains=q)
        .values_list('name', flat=True)[:3]
    )

    # Hashtags — pull from listings that match
    hashtag_set = set()
    for tags in (
        Listing.objects
        .filter(available_now=True)
        .filter(Q(title__icontains=q) | Q(hashtags__icontains=q))
        .values_list('hashtags', flat=True)[:20]
    ):
        for tag in (tags or []):
            clean = str(tag).lstrip("#").strip().lower()
            if q.lower() in clean:
                hashtag_set.add(f"#{clean}")
        if len(hashtag_set) >= 3:
            break

    return JsonResponse({
        'success': True,
        'titles': titles,
        'categories': categories,
        'hashtags': list(hashtag_set)[:3],
    })

@csrf_exempt
def search_discovery(request):
    """
    GET /marketplace/search/discovery/

    Returns the "search page landing" content:
      - 15 recent products (for the initial grid)
      - 5 top categories (for the suggestions strip)

    Used when the user opens /search with no ?q= param.
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)

    from django.db.models import Count
    from marketplace.models import Category

    # 15 most recent available products
    recent = (
        Listing.objects
        .filter(available_now=True)
        .select_related('seller', 'category')
        .annotate(likes_count=Count('likes', distinct=True))
        .order_by('-created_at')[:15]
    )

    products = [
        _listing_summary(item, None, likes_count=item.likes_count)
        for item in recent
    ]

    # 5 top categories by listing count
    top_categories = (
        Category.objects
        .filter(is_active=True)
        .exclude(slug='other')
        .annotate(num_listings=Count('listings', filter=models.Q(listings__available_now=True)))
        .order_by('-num_listings', 'order')[:5]
    )

    suggestions = [c.name for c in top_categories]

    return JsonResponse({
        'success': True,
        'products': products,
        'suggestions': suggestions,
    })