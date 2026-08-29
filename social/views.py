from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.http import JsonResponse

from django.db import models
import random

from core.models import User
from .models import Notification, Follow, Report
from marketplace.models import Listing, VideoListing
from core.utils import emit_notification, update_reputation_ledger, get_penalty_key


# ============================================================================
# FOLLOW VIEWS
# ============================================================================

@login_required
def toggle_follow(request, user_id):
    """Toggle follow/unfollow a user"""
    target_user = get_object_or_404(User, id=user_id)
    current_user = request.user
    
    # Cannot follow yourself
    if target_user == current_user:
        messages.error(request, 'You cannot follow yourself.')
        return redirect('social:public_profile', user_id=user_id)
    
    # Check if already following
    follow_obj = Follow.objects.filter(follower=current_user, following=target_user).first()
    
    if follow_obj:
        # Unfollow
        follow_obj.delete()
        following = False
        messages.success(request, f'You unfollowed {target_user.get_full_name() or target_user.username}.')
    else:
        # Follow
        Follow.objects.create(follower=current_user, following=target_user)
        following = True
        
        # Send notification
        emit_notification(
            target_user,
            f'{current_user.get_full_name() or current_user.username} started following you!',
            'FOLLOW',
            source_user=current_user
        )
        
        messages.success(request, f'You are now following {target_user.get_full_name() or target_user.username}.')
    
    # Return JSON if AJAX
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'following': following,
            'followers_count': Follow.objects.filter(following=target_user).count()
        })
    
    return redirect('social:public_profile', user_id=user_id)


@login_required
def followers_list(request, user_id):
    """List all followers of a user"""
    user = get_object_or_404(User, id=user_id)
    followers = Follow.objects.filter(following=user).select_related('follower')
    
    context = {
        'user': user,
        'followers': followers,
        'count': followers.count(),
    }
    return render(request, 'social/followers.html', context)


@login_required
def following_list(request, user_id):
    """List all users a user is following"""
    user = get_object_or_404(User, id=user_id)
    following = Follow.objects.filter(follower=user).select_related('following')
    
    context = {
        'user': user,
        'following': following,
        'count': following.count(),
    }
    return render(request, 'social/following.html', context)


# ============================================================================
# NOTIFICATION VIEWS
# ============================================================================

@login_required
def notification_list(request):
    """List all notifications for the current user"""
    notifications = Notification.objects.filter(user=request.user).order_by('-created_at')
    
    # Mark as read if viewing
    if request.GET.get('mark_read') == 'true':
        notifications.filter(read=False).update(read=True)
    
    context = {
        'notifications': notifications,
        'unread_count': notifications.filter(read=False).count(),
    }
    return render(request, 'social/notifications.html', context)


@login_required
def mark_notification_read(request, notif_id):
    """Mark a single notification as read"""
    notification = get_object_or_404(Notification, id=notif_id, user=request.user)
    notification.read = True
    notification.save()
    
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': True})
    
    return redirect('social:notification_list')


@login_required
def mark_all_read(request):
    """Mark all notifications as read"""
    Notification.objects.filter(user=request.user, read=False).update(read=True)
    messages.success(request, 'All notifications marked as read.')
    return redirect('social:notification_list')


@login_required
def clear_notifications(request):
    """Clear all notifications"""
    if request.method == 'POST':
        Notification.objects.filter(user=request.user).delete()
        messages.success(request, 'All notifications cleared.')
    return redirect('social:notification_list')


# ============================================================================
# LIKE VIEWS
# ============================================================================

@login_required
def toggle_listing_like(request, listing_id):
    """Toggle like on a listing"""
    listing = get_object_or_404(Listing, id=listing_id)
    user = request.user
    
    if user in listing.likes.all():
        listing.likes.remove(user)
        liked = False
    else:
        listing.likes.add(user)
        liked = True
        
        if listing.seller != user:
            emit_notification(
                listing.seller,
                f'{user.get_full_name() or user.username} liked your listing "{listing.title}"',
                'LIKE',
                source_user=user,
                listing=listing
            )
    
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'liked': liked,
            'likes_count': listing.likes.count()
        })
    
    return redirect('marketplace:listing_detail', listing_id=listing.id)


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
# REPORT VIEWS
# ============================================================================

@login_required
def report_user(request, user_id):
    """Report a user"""
    target_user = get_object_or_404(User, id=user_id)
    
    if target_user == request.user:
        messages.error(request, 'You cannot report yourself.')
        return redirect('core:dashboard')
    
    if request.method == 'POST':
        reason = request.POST.get('reason')
        
        if not reason:
            messages.error(request, 'Please provide a reason for reporting.')
            return render(request, 'social/report_user.html', {'target_user': target_user})
        
        # Create report
        report = Report.objects.create(
            reporter=request.user,
            target=target_user,
            reason=reason,
            ticket_id=f"REP-{random.randint(100000, 999999)}"
        )
        
        emit_notification(
            target_user,
            f'Your account has been reported. Ticket: {report.ticket_id}',
            'ALERT'
        )
        
        messages.success(request, f'User reported successfully. Ticket: {report.ticket_id}')
        return redirect('social:public_profile', user_id=user_id)
    
    context = {
        'target_user': target_user,
        'user': request.user,
    }
    return render(request, 'social/report_user.html', context)


@login_required
def report_listing(request, listing_id):
    """Report a listing"""
    listing = get_object_or_404(Listing, id=listing_id)
    
    if request.method == 'POST':
        reason = request.POST.get('reason')
        
        if not reason:
            messages.error(request, 'Please provide a reason for reporting.')
            return render(request, 'social/report_listing.html', {'listing': listing})
        
        # Create report
        report = Report.objects.create(
            reporter=request.user,
            target=listing.seller,
            reason=f"Listing {listing.title} reported: {reason}",
            ticket_id=f"REP-{random.randint(100000, 999999)}"
        )
        
        emit_notification(
            listing.seller,
            f'Your listing "{listing.title}" has been reported. Ticket: {report.ticket_id}',
            'ALERT'
        )
        
        messages.success(request, f'Listing reported successfully. Ticket: {report.ticket_id}')
        return redirect('marketplace:listing_detail', listing_id=listing.id)
    
    context = {
        'listing': listing,
        'user': request.user,
    }
    return render(request, 'social/report_listing.html', context)


@login_required
def report_video(request, video_id):
    """Report a video"""
    video = get_object_or_404(VideoListing, id=video_id)
    
    if request.method == 'POST':
        reason = request.POST.get('reason')
        
        if not reason:
            messages.error(request, 'Please provide a reason for reporting.')
            return render(request, 'social/report_video.html', {'video': video})
        
        # Create report
        report = Report.objects.create(
            reporter=request.user,
            target=video.creator,
            reason=f"Video {video.title} reported: {reason}",
            ticket_id=f"REP-{random.randint(100000, 999999)}"
        )
        
        emit_notification(
            video.creator,
            f'Your video "{video.title}" has been reported. Ticket: {report.ticket_id}',
            'ALERT'
        )
        
        messages.success(request, f'Video reported successfully. Ticket: {report.ticket_id}')
        return redirect('marketplace:video_detail', video_id=video.id)
    
    context = {
        'video': video,
        'user': request.user,
    }
    return render(request, 'social/report_video.html', context)


@login_required
def my_reports(request):
    """View all reports filed by the user"""
    reports = Report.objects.filter(reporter=request.user).order_by('-created_at')
    
    context = {
        'reports': reports,
        'user': request.user,
    }
    return render(request, 'social/my_reports.html', context)


@login_required
def report_detail(request, ticket_id):
    """View a single report"""
    report = get_object_or_404(Report, ticket_id=ticket_id, reporter=request.user)
    
    context = {
        'report': report,
        'user': request.user,
    }
    return render(request, 'social/report_detail.html', context)


# ============================================================================
# SCAM REPORT ENGINE
# ============================================================================

@login_required
def scam_report_engine(request):
    """AI-powered scam reporting engine"""
    
    if request.method == 'POST':
        target_email = request.POST.get('target_email')
        reason = request.POST.get('reason')
        is_genuine = request.POST.get('is_genuine') == 'true'
        
        if not target_email or not reason:
            messages.error(request, 'Please provide target email and reason.')
            return render(request, 'social/scam_report.html')
        
        # Find target user
        try:
            target_user = User.objects.get(email=target_email)
        except User.DoesNotExist:
            messages.error(request, 'Target user not found.')
            return render(request, 'social/scam_report.html')
        
        if target_user == request.user:
            messages.error(request, 'You cannot report yourself.')
            return render(request, 'social/scam_report.html')
        
        # Create report
        report = Report.objects.create(
            reporter=request.user,
            target=target_user,
            reason=reason,
            ticket_id=f"REP-{random.randint(100000, 999999)}"
        )
        
        if is_genuine:
            # Reward reporter
            update_reputation_ledger(request.user, None, 'success')
            
            # Penalize target
            penalty_key = get_penalty_key(target_user)
            update_reputation_ledger(None, target_user, penalty_key)
            
            messages.success(request, f'Report filed successfully. {target_user.get_full_name() or target_user.username} has been penalized.')
        else:
            # Penalize reporter for false report
            penalty_key = get_penalty_key(request.user)
            update_reputation_ledger(None, request.user, penalty_key)
            
            messages.warning(request, 'Report flagged as potentially false. Your reputation has been adjusted.')
        
        emit_notification(
            target_user,
            f'You have been reported. Ticket: {report.ticket_id}',
            'ALERT'
        )
        
        return redirect('social:my_reports')
    
    return render(request, 'social/scam_report.html')


# ============================================================================
# PUBLIC PROFILE VIEWS
# ============================================================================

@login_required
def public_profile(request, user_id):
    """View public profile of a user"""
    target_user = get_object_or_404(User, id=user_id)
    current_user = request.user
    
    # Check if following
    is_following = Follow.objects.filter(follower=current_user, following=target_user).exists()
    
    # Get user's listings
    listings = Listing.objects.filter(seller=target_user, available_now=True)
    
    # Get user's videos
    videos = VideoListing.objects.filter(creator=target_user)
    
    # Get followers count
    followers_count = Follow.objects.filter(following=target_user).count()
    
    context = {
        'target_user': target_user,
        'is_following': is_following,
        'listings': listings,
        'videos': videos,
        'followers_count': followers_count,
        'user': current_user,
    }
    return render(request, 'social/public_profile.html', context)


@login_required
def public_posts(request, user_id):
    """View public posts of a user"""
    target_user = get_object_or_404(User, id=user_id)
    
    listings = Listing.objects.filter(seller=target_user, available_now=True)
    videos = VideoListing.objects.filter(creator=target_user)
    
    context = {
        'target_user': target_user,
        'listings': listings,
        'videos': videos,
        'user': request.user,
    }
    return render(request, 'social/public_posts.html', context)


# ============================================================================
# ADMIN CHAT VIEWS
# ============================================================================

@login_required
def admin_chat_room(request):
    """Admin chat room for support"""
    user = request.user
    
    # Get chat history from user profile
    chat_history = getattr(user, 'support_chat_history', [])
    
    if request.method == 'POST':
        message = request.POST.get('message')
        
        if message:
            chat_history.append({
                'sender': user.get_full_name() or user.username,
                'message': message,
                'timestamp': timezone.now().isoformat()
            })
            
            # Mock admin response
            admin_responses = [
                "Thank you for your message. A support agent will review your case shortly.",
                "We have received your inquiry. Our team will get back to you within 24 hours.",
                "Your issue has been logged. Please check back for updates.",
                "We appreciate your patience. A senior agent has been assigned to your case.",
                "This is an automated response. Your message has been received and will be addressed."
            ]
            
            import random
            admin_response = random.choice(admin_responses)
            
            chat_history.append({
                'sender': 'Admin Dispatcher',
                'message': admin_response,
                'timestamp': timezone.now().isoformat()
            })
            
            # Save to user
            user.support_chat_history = chat_history
            user.save()
            
            messages.success(request, 'Message sent. Admin will respond shortly.')
    
    context = {
        'chat_history': chat_history,
        'user': user,
    }
    return render(request, 'social/admin_chat.html', context)


@login_required
def send_admin_message(request):
    """Send a message in admin chat"""
    user = request.user
    
    if request.method == 'POST':
        message = request.POST.get('message')
        
        if message:
            chat_history = getattr(user, 'support_chat_history', [])
            chat_history.append({
                'sender': user.get_full_name() or user.username,
                'message': message,
                'timestamp': timezone.now().isoformat()
            })
            
            user.support_chat_history = chat_history
            user.save()
            
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'success': True})
    
    return JsonResponse({'error': 'Invalid request'}, status=400)