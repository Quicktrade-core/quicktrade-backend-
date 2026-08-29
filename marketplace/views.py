from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.db import models
from django.utils import timezone
import random
import math

from core.models import User
from .models import Listing, VideoListing, Comment
from social.models import Notification
from transactions.models import CartItem, Deal
from core.utils import (
    emit_notification, 
    is_content_safe, 
    parse_and_clean_hashtags,
    get_scrolling_mvp_ticker
)


# ============================================================================
# LISTING VIEWS
# ============================================================================

@login_required
def listing_list(request):
    """Display all listings"""
    listings = Listing.objects.filter(available_now=True).order_by('-created_at')
    
    # Get user profile for distance calculation
    try:
        from user_profiles.models import Profile
        profile, _ = Profile.objects.get_or_create(user=request.user)
        ux = profile.default_latitude
        uy = profile.default_longitude
        
        for listing in listings:
            dx = listing.x - ux
            dy = listing.y - uy
            listing.calculated_distance = math.sqrt(dx**2 + dy**2) * 100
    except:
        pass
    
    context = {
        'listings': listings,
        'user': request.user,
    }
    return render(request, 'marketplace/listing_list.html', context)


@login_required
def listing_detail(request, listing_id):
    """Display a single listing"""
    listing = get_object_or_404(Listing, id=listing_id)
    
    # Increment view count
    listing.views = (listing.views or 0) + 1
    listing.save()
    
    # Get comments
    comments = listing.comments.all().order_by('-created_at')
    
    context = {
        'listing': listing,
        'comments': comments,
        'user': request.user,
    }
    return render(request, 'marketplace/listing_detail.html', context)


@login_required
def listing_create(request):
    """Create a new listing"""
    if request.user.current_mode == 'Buyer':
        messages.error(request, 'Buyers cannot create listings. Switch to Seller or Hybrid mode.')
        return redirect('core:dashboard')
    
    if request.method == 'POST':
        title = request.POST.get('title')
        description = request.POST.get('description')
        price = request.POST.get('price')
        image = request.FILES.get('image')
        hashtags = request.POST.get('hashtags', '')
        is_premium = request.POST.get('is_premium') == 'on'
        
        # Validate
        if not title or not price:
            messages.error(request, 'Title and price are required')
            return render(request, 'marketplace/listing_create.html')
        
        try:
            price = float(price)
        except ValueError:
            messages.error(request, 'Invalid price format')
            return render(request, 'marketplace/listing_create.html')
        
        # Content safety check
        if not is_content_safe(description):
            messages.error(request, 'Content contains prohibited terms')
            return render(request, 'marketplace/listing_create.html')
        
        # Get user coordinates
        try:
            from user_profiles.models import Profile
            profile, _ = Profile.objects.get_or_create(user=request.user)
            x = profile.default_latitude
            y = profile.default_longitude
        except:
            x = 6.5244
            y = 3.3792
        
        # Create listing
        listing = Listing.objects.create(
            seller=request.user,
            title=title,
            description=description,
            price=price,
            image=image,
            x=x,
            y=y,
            is_premium=is_premium,
            seller_name=request.user.get_full_name() or request.user.username,
            seller_rating=request.user.trust_rating / 20 if request.user.trust_rating else 4.8,
            seller_integrity=request.user.trust_rating or 95.0,
        )
        
        # Add hashtags
        if hashtags:
            listing.hashtags = parse_and_clean_hashtags(hashtags)
            listing.save()
        
        emit_notification(
            request.user,
            f'Your listing "{title}" has been published!',
            'SYSTEM'
        )
        
        messages.success(request, 'Listing created successfully!')
        return redirect('marketplace:listing_detail', listing_id=listing.id)
    
    return render(request, 'marketplace/listing_create.html')


@login_required
def listing_edit(request, listing_id):
    """Edit a listing"""
    listing = get_object_or_404(Listing, id=listing_id)
    
    # Check ownership
    if listing.seller != request.user:
        messages.error(request, 'You do not have permission to edit this listing.')
        return redirect('marketplace:listing_detail', listing_id=listing.id)
    
    if request.method == 'POST':
        title = request.POST.get('title')
        description = request.POST.get('description')
        price = request.POST.get('price')
        image = request.FILES.get('image')
        hashtags = request.POST.get('hashtags', '')
        is_premium = request.POST.get('is_premium') == 'on'
        
        # Validate
        if not title or not price:
            messages.error(request, 'Title and price are required')
            return render(request, 'marketplace/listing_edit.html', {'listing': listing})
        
        try:
            price = float(price)
        except ValueError:
            messages.error(request, 'Invalid price format')
            return render(request, 'marketplace/listing_edit.html', {'listing': listing})
        
        # Update listing
        listing.title = title
        listing.description = description
        listing.price = price
        listing.is_premium = is_premium
        
        if image:
            listing.image = image
        
        if hashtags:
            listing.hashtags = parse_and_clean_hashtags(hashtags)
        
        listing.save()
        
        emit_notification(
            request.user,
            f'Your listing "{title}" has been updated!',
            'SYSTEM'
        )
        
        messages.success(request, 'Listing updated successfully!')
        return redirect('marketplace:listing_detail', listing_id=listing.id)
    
    context = {
        'listing': listing,
        'user': request.user,
    }
    return render(request, 'marketplace/listing_edit.html', context)


@login_required
def listing_delete(request, listing_id):
    """Delete a listing"""
    listing = get_object_or_404(Listing, id=listing_id)
    
    # Check ownership
    if listing.seller != request.user:
        messages.error(request, 'You do not have permission to delete this listing.')
        return redirect('marketplace:listing_detail', listing_id=listing.id)
    
    if request.method == 'POST':
        title = listing.title
        listing.delete()
        
        emit_notification(
            request.user,
            f'Your listing "{title}" has been deleted.',
            'SYSTEM'
        )
        
        messages.success(request, 'Listing deleted successfully!')
        return redirect('marketplace:listing_list')
    
    context = {
        'listing': listing,
        'user': request.user,
    }
    return render(request, 'marketplace/listing_delete.html', context)


@login_required
def toggle_like(request, listing_id):
    """Toggle like on a listing"""
    listing = get_object_or_404(Listing, id=listing_id)
    user = request.user
    
    if user in listing.likes.all():
        listing.likes.remove(user)
        liked = False
    else:
        listing.likes.add(user)
        liked = True
        
        # Send notification to seller
        if listing.seller != user:
            emit_notification(
                listing.seller,
                f'{user.get_full_name() or user.username} liked your listing "{listing.title}"',
                'LIKE',
                source_user=user,
                listing=listing
            )
    
    # Return JSON response if AJAX request
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'liked': liked,
            'likes_count': listing.likes.count()
        })
    
    return redirect('marketplace:listing_detail', listing_id=listing.id)


# ============================================================================
# VIDEO VIEWS
# ============================================================================

@login_required
def video_list(request):
    """Display all videos"""
    videos = VideoListing.objects.all().order_by('-created_at')
    
    context = {
        'videos': videos,
        'user': request.user,
    }
    return render(request, 'marketplace/video_list.html', context)


@login_required
def video_detail(request, video_id):
    """Display a single video"""
    video = get_object_or_404(VideoListing, id=video_id)
    
    # Increment view count
    video.views = (video.views or 0) + 1
    video.save()
    
    # Get comments
    comments = video.comments.all().order_by('-created_at')
    
    context = {
        'video': video,
        'comments': comments,
        'user': request.user,
    }
    return render(request, 'marketplace/video_detail.html', context)


@login_required
def video_create(request):
    """Create a new video"""
    if request.user.current_mode == 'Buyer':
        messages.error(request, 'Buyers cannot create videos. Switch to Seller or Hybrid mode.')
        return redirect('core:dashboard')
    
    if request.method == 'POST':
        title = request.POST.get('title')
        caption = request.POST.get('caption')
        video_file = request.FILES.get('video_file')
        hashtags = request.POST.get('hashtags', '')
        
        # Validate
        if not title or not video_file:
            messages.error(request, 'Title and video file are required')
            return render(request, 'marketplace/video_create.html')
        
        # Content safety check
        if not is_content_safe(caption):
            messages.error(request, 'Content contains prohibited terms')
            return render(request, 'marketplace/video_create.html')
        
        # Get user coordinates
        try:
            from user_profiles.models import Profile
            profile, _ = Profile.objects.get_or_create(user=request.user)
            x = profile.default_latitude
            y = profile.default_longitude
        except:
            x = 6.5244
            y = 3.3792
        
        # Create video
        video = VideoListing.objects.create(
            creator=request.user,
            title=title,
            caption=caption,
            video_file=video_file,
            x=x,
            y=y,
        )
        
        # Add hashtags
        if hashtags:
            video.hashtags = parse_and_clean_hashtags(hashtags)
            video.save()
        
        emit_notification(
            request.user,
            f'Your video "{title}" has been uploaded to FYP!',
            'SYSTEM'
        )
        
        messages.success(request, 'Video uploaded successfully!')
        return redirect('marketplace:video_detail', video_id=video.id)
    
    return render(request, 'marketplace/video_create.html')


@login_required
def toggle_video_like(request, video_id):
    """Toggle like on a video"""
    video = get_object_or_404(VideoListing, id=video_id)
    user = request.user
    
    if user in video.likes.all():
        video.likes.remove(user)
        liked = False
    else:
        video.likes.add(user)
        liked = True
        
        # Send notification to creator
        if video.creator != user:
            emit_notification(
                video.creator,
                f'{user.get_full_name() or user.username} liked your video "{video.title}"',
                'LIKE',
                source_user=user
            )
    
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'liked': liked,
            'likes_count': video.likes.count()
        })
    
    return redirect('marketplace:video_detail', video_id=video.id)


# ============================================================================
# COMMENT VIEWS
# ============================================================================

@login_required
def add_comment(request, listing_id):
    """Add a comment to a listing"""
    listing = get_object_or_404(Listing, id=listing_id)
    
    if request.method == 'POST':
        content = request.POST.get('content')
        
        if not content:
            messages.error(request, 'Comment cannot be empty')
            return redirect('marketplace:listing_detail', listing_id=listing.id)
        
        # Content safety check
        if not is_content_safe(content):
            messages.error(request, 'Comment contains prohibited terms')
            return redirect('marketplace:listing_detail', listing_id=listing.id)
        
        # Create comment
        comment = Comment.objects.create(
            user=request.user,
            content=content,
            listing=listing
        )
        
        # Send notification to seller
        if listing.seller != request.user:
            emit_notification(
                listing.seller,
                f'{request.user.get_full_name() or request.user.username} commented on your listing: "{content[:50]}..."',
                'COMMENT',
                source_user=request.user,
                listing=listing
            )
        
        messages.success(request, 'Comment added successfully!')
    
    return redirect('marketplace:listing_detail', listing_id=listing.id)


@login_required
def add_video_comment(request, video_id):
    """Add a comment to a video"""
    video = get_object_or_404(VideoListing, id=video_id)
    
    if request.method == 'POST':
        content = request.POST.get('content')
        
        if not content:
            messages.error(request, 'Comment cannot be empty')
            return redirect('marketplace:video_detail', video_id=video.id)
        
        # Content safety check
        if not is_content_safe(content):
            messages.error(request, 'Comment contains prohibited terms')
            return redirect('marketplace:video_detail', video_id=video.id)
        
        # Create comment
        comment = Comment.objects.create(
            user=request.user,
            content=content,
            video=video
        )
        
        # Send notification to creator
        if video.creator != request.user:
            emit_notification(
                video.creator,
                f'{request.user.get_full_name() or request.user.username} commented on your video: "{content[:50]}..."',
                'COMMENT',
                source_user=request.user
            )
        
        messages.success(request, 'Comment added successfully!')
    
    return redirect('marketplace:video_detail', video_id=video.id)


@login_required
def edit_comment(request, comment_id):
    """Edit a comment"""
    comment = get_object_or_404(Comment, id=comment_id)
    
    # Check ownership
    if comment.user != request.user:
        messages.error(request, 'You do not have permission to edit this comment.')
        return redirect('marketplace:listing_detail', listing_id=comment.listing.id if comment.listing else None)
    
    if request.method == 'POST':
        content = request.POST.get('content')
        
        if not content:
            messages.error(request, 'Comment cannot be empty')
            return render(request, 'marketplace/comment_edit.html', {'comment': comment})
        
        # Content safety check
        if not is_content_safe(content):
            messages.error(request, 'Comment contains prohibited terms')
            return render(request, 'marketplace/comment_edit.html', {'comment': comment})
        
        comment.content = content
        comment.save()
        
        messages.success(request, 'Comment updated successfully!')
        
        if comment.listing:
            return redirect('marketplace:listing_detail', listing_id=comment.listing.id)
        else:
            return redirect('marketplace:video_detail', video_id=comment.video.id)
    
    context = {
        'comment': comment,
        'user': request.user,
    }
    return render(request, 'marketplace/comment_edit.html', context)


@login_required
def delete_comment(request, comment_id):
    """Delete a comment"""
    comment = get_object_or_404(Comment, id=comment_id)
    
    # Check ownership (comment author or post owner)
    is_author = comment.user == request.user
    is_post_owner = False
    
    if comment.listing:
        is_post_owner = comment.listing.seller == request.user
        redirect_url = 'marketplace:listing_detail'
        redirect_id = comment.listing.id
    else:
        is_post_owner = comment.video.creator == request.user
        redirect_url = 'marketplace:video_detail'
        redirect_id = comment.video.id
    
    if not is_author and not is_post_owner:
        messages.error(request, 'You do not have permission to delete this comment.')
        return redirect(redirect_url, **{f'{redirect_url.split(":")[1]}_id': redirect_id})
    
    if request.method == 'POST':
        comment.delete()
        messages.success(request, 'Comment deleted successfully!')
    
    return redirect(redirect_url, **{f'{redirect_url.split(":")[1]}_id': redirect_id})


@login_required
def report_comment(request, comment_id):
    """Report a comment"""
    comment = get_object_or_404(Comment, id=comment_id)
    
    if request.method == 'POST':
        reason = request.POST.get('reason')
        
        if not reason:
            messages.error(request, 'Please provide a reason for reporting')
            return render(request, 'marketplace/comment_report.html', {'comment': comment})
        
        # Create report (you may want to add a Report model)
        from social.models import Report
        Report.objects.create(
            reporter=request.user,
            target=comment.user,
            reason=f"Comment reported: {reason}",
            ticket_id=f"REP-{random.randint(100000, 999999)}"
        )
        
        messages.success(request, 'Comment reported successfully! SecOps team notified.')
        
        if comment.listing:
            return redirect('marketplace:listing_detail', listing_id=comment.listing.id)
        else:
            return redirect('marketplace:video_detail', video_id=comment.video.id)
    
    context = {
        'comment': comment,
        'user': request.user,
    }
    return render(request, 'marketplace/comment_report.html', context)


# ============================================================================
# FYP COMMENT SECTION
# ============================================================================

@login_required
def fyp_comment_section(request, video_id):
    """FYP comment section for video feed"""
    video = get_object_or_404(VideoListing, id=video_id)
    comments = video.comments.all().order_by('-created_at')
    
    if request.method == 'POST':
        content = request.POST.get('content')
        
        if content and is_content_safe(content):
            Comment.objects.create(
                user=request.user,
                content=content,
                video=video
            )
            
            if video.creator != request.user:
                emit_notification(
                    video.creator,
                    f'{request.user.get_full_name() or request.user.username} commented on your video',
                    'COMMENT',
                    source_user=request.user
                )
            
            messages.success(request, 'Comment added!')
        else:
            messages.error(request, 'Invalid comment content')
        
        return redirect('marketplace:fyp_comment', video_id=video.id)
    
    context = {
        'video': video,
        'comments': comments,
        'user': request.user,
    }
    return render(request, 'marketplace/fyp_comment.html', context)


# ============================================================================
# SEARCH VIEWS
# ============================================================================

@login_required
def search_listings(request):
    """Search listings by query"""
    query = request.GET.get('q', '')
    
    if not query:
        return render(request, 'marketplace/search.html')
    
    # Search listings
    listings = Listing.objects.filter(
        models.Q(title__icontains=query) |
        models.Q(description__icontains=query) |
        models.Q(hashtags__contains=[query.lower()])
    )
    
    # Search videos
    videos = VideoListing.objects.filter(
        models.Q(title__icontains=query) |
        models.Q(caption__icontains=query) |
        models.Q(hashtags__contains=[query.lower()])
    )
    
    context = {
        'query': query,
        'listings': listings,
        'videos': videos,
        'user': request.user,
    }
    return render(request, 'marketplace/search.html', context)


@login_required
def hashtag_listings(request, tag):
    """Listings by hashtag"""
    listings = Listing.objects.filter(hashtags__contains=[f'#{tag.lower()}'])
    videos = VideoListing.objects.filter(hashtags__contains=[f'#{tag.lower()}'])
    
    context = {
        'tag': tag,
        'listings': listings,
        'videos': videos,
        'user': request.user,
    }
    return render(request, 'marketplace/hashtag_listings.html', context)