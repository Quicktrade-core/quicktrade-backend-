from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.http import JsonResponse
import random

from core.models import User
from .models import Profile, ReputationEpoch
from core.utils import emit_notification, run_secure_auth_challenge, check_lock_active, format_lock_time


# ============================================================================
# PROFILE VIEWS
# ============================================================================

@login_required
def profile_view(request):
    """View user profile"""
    user = request.user
    profile, created = Profile.objects.get_or_create(user=user)
    
    # Get followers count
    followers_count = user.followers.count() if hasattr(user, 'followers') else 0
    
    context = {
        'user': user,
        'profile': profile,
        'followers_count': followers_count,
    }
    return render(request, 'user_profiles/profile.html', context)


@login_required
def edit_profile(request):
    """Edit user profile"""
    user = request.user
    profile, created = Profile.objects.get_or_create(user=user)
    
    if request.method == 'POST':
        # Update profile fields
        bio = request.POST.get('bio')
        location = request.POST.get('location')
        website = request.POST.get('website')
        proximity_filter = request.POST.get('proximity_filter')
        email_notifications = request.POST.get('email_notifications') == 'on'
        push_notifications = request.POST.get('push_notifications') == 'on'
        
        if bio is not None:
            profile.bio = bio
        if location is not None:
            profile.location = location
        if website is not None:
            profile.website = website
        if proximity_filter:
            try:
                profile.proximity_filter = float(proximity_filter)
            except ValueError:
                pass
        
        profile.email_notifications = email_notifications
        profile.push_notifications = push_notifications
        
        # Handle avatar upload
        if request.FILES.get('avatar'):
            profile.avatar = request.FILES.get('avatar')
        
        profile.save()
        
        emit_notification(
            user,
            'Profile updated successfully!',
            'SYSTEM'
        )
        
        messages.success(request, 'Profile updated successfully!')
        return redirect('user_profiles:view')
    
    context = {
        'user': user,
        'profile': profile,
    }
    return render(request, 'user_profiles/edit_profile.html', context)


@login_required
def profile_settings(request):
    """Profile settings view"""
    user = request.user
    profile, created = Profile.objects.get_or_create(user=user)
    
    if request.method == 'POST':
        email_notifications = request.POST.get('email_notifications') == 'on'
        push_notifications = request.POST.get('push_notifications') == 'on'
        
        profile.email_notifications = email_notifications
        profile.push_notifications = push_notifications
        profile.save()
        
        messages.success(request, 'Settings updated successfully!')
        return redirect('user_profiles:settings')
    
    context = {
        'user': user,
        'profile': profile,
    }
    return render(request, 'user_profiles/settings.html', context)


# ============================================================================
# REFERRAL VIEWS
# ============================================================================

@login_required
def referral_view(request):
    """Referral system view"""
    user = request.user
    profile, created = Profile.objects.get_or_create(user=user)
    
    # Generate referral code if not exists
    if not profile.referral_code:
        profile.referral_code = f"QT-{user.first_name[:3].upper() if user.first_name else 'USER'}-{random.randint(100, 999)}"
        profile.save()
    
    # Get referrals
    referrals = Profile.objects.filter(referred_by=user)
    
    context = {
        'user': user,
        'profile': profile,
        'referrals': referrals,
        'referral_count': referrals.count(),
    }
    return render(request, 'user_profiles/referral.html', context)


@login_required
def referral_landing(request, code):
    """Referral landing page"""
    try:
        profile = Profile.objects.get(referral_code=code)
        referrer = profile.user
    except Profile.DoesNotExist:
        messages.error(request, 'Invalid referral code.')
        return redirect('core:dashboard')
    
    if request.user.is_authenticated and request.user != referrer:
        # User is logged in and not the referrer
        user_profile, _ = Profile.objects.get_or_create(user=request.user)
        if not user_profile.referred_by:
            user_profile.referred_by = referrer
            user_profile.save()
            
            emit_notification(
                referrer,
                f'{request.user.get_full_name() or request.user.username} joined using your referral link!',
                'SOCIAL'
            )
            
            messages.success(request, f'You joined using {referrer.get_full_name() or referrer.username}\'s referral link!')
            return redirect('core:dashboard')
    
    context = {
        'referrer': referrer,
        'code': code,
    }
    return render(request, 'user_profiles/referral_landing.html', context)


# ============================================================================
# HISTORICAL AUDITS
# ============================================================================

@login_required
def historical_audits_view(request):
    """View historical performance audits"""
    user = request.user
    import random
    
    # Generate historical data
    months = ["May 2026", "April 2026", "March 2026", "Feb 2026", "Jan 2026", "Dec 2025"]
    base_rating = user.trust_rating or 95.0
    base_completion = user.percentage_successful or 100.0
    
    historical_data = []
    for i, month in enumerate(months):
        rating_offset = random.uniform(-2.0, 1.0) * (i + 1)
        completion_offset = random.uniform(-2.0, 1.0) * (i + 1)
        
        historical_data.append({
            'month': month,
            'rating': max(50.0, min(100.0, base_rating + rating_offset)),
            'completion': max(50.0, min(100.0, base_completion + completion_offset)),
        })
    
    context = {
        'user': user,
        'historical_data': historical_data,
    }
    return render(request, 'user_profiles/historical_audits.html', context)


# ============================================================================
# CAPITAL TRANSFERS
# ============================================================================

@login_required
def capital_transfer(request):
    """Capital transfer between profile and cart"""
    user = request.user
    
    if request.method == 'POST':
        amount_str = request.POST.get('amount')
        direction = request.POST.get('direction')
        
        try:
            amount = float(amount_str)
        except (ValueError, TypeError):
            messages.error(request, 'Invalid amount format.')
            return redirect('user_profiles:capital_transfer')
        
        if amount <= 0:
            messages.error(request, 'Amount must be greater than 0.')
            return redirect('user_profiles:capital_transfer')
        
        # Check lockout
        is_locked, _ = check_lock_active(user, 'cart_lock_until')
        if is_locked:
            remaining = getattr(user, 'cart_lock_until', None)
            if remaining:
                from core.utils import format_lock_time
                seconds = (remaining - timezone.now()).total_seconds()
                messages.error(request, f'Cart is locked. Try again in {format_lock_time(int(seconds))}.')
            else:
                messages.error(request, 'Cart is locked.')
            return redirect('user_profiles:capital_transfer')
        
        if direction == 'to_cart':
            if user.profile_balance < amount:
                messages.error(request, 'Insufficient profile balance.')
                return redirect('user_profiles:capital_transfer')
            
            if not run_secure_auth_challenge(user, f'Transfer ₦{amount:,.2f} to Cart'):
                messages.error(request, 'Authentication failed.')
                return redirect('user_profiles:capital_transfer')
            
            user.profile_balance -= amount
            user.cart_balance += amount
            user.save()
            
            emit_notification(
                user,
                f'Successfully transferred ₦{amount:,.2f} from Profile to Cart.',
                'FINANCE'
            )
            messages.success(request, f'Successfully transferred ₦{amount:,.2f} to Cart!')
            
        elif direction == 'to_profile':
            if user.cart_balance < amount:
                messages.error(request, 'Insufficient cart balance.')
                return redirect('user_profiles:capital_transfer')
            
            if not run_secure_auth_challenge(user, f'Transfer ₦{amount:,.2f} to Profile'):
                messages.error(request, 'Authentication failed.')
                return redirect('user_profiles:capital_transfer')
            
            user.cart_balance -= amount
            user.profile_balance += amount
            user.save()
            
            emit_notification(
                user,
                f'Successfully transferred ₦{amount:,.2f} from Cart to Profile.',
                'FINANCE'
            )
            messages.success(request, f'Successfully transferred ₦{amount:,.2f} to Profile!')
        
        return redirect('user_profiles:capital_transfer')
    
    context = {
        'user': user,
    }
    return render(request, 'user_profiles/capital_transfer.html', context)


@login_required
def transfer_to_cart(request):
    """Transfer funds from profile to cart"""
    return capital_transfer(request)


@login_required
def transfer_to_profile(request):
    """Transfer funds from cart to profile"""
    return capital_transfer(request)


# ============================================================================
# BANK WITHDRAWAL
# ============================================================================

@login_required
def bank_withdrawal(request):
    """Withdraw funds to bank account"""
    user = request.user
    
    # Sellers cannot withdraw directly
    if user.current_mode == 'Seller':
        messages.error(request, 'Sellers must transfer funds to Profile balance first.')
        return redirect('user_profiles:capital_transfer')
    
    if request.method == 'POST':
        amount_str = request.POST.get('amount')
        bank_name = request.POST.get('bank_name')
        account_number = request.POST.get('account_number')
        source = request.POST.get('source', 'profile')
        
        try:
            amount = float(amount_str)
        except (ValueError, TypeError):
            messages.error(request, 'Invalid amount format.')
            return render(request, 'user_profiles/bank_withdrawal.html', {'user': user})
        
        if amount <= 0:
            messages.error(request, 'Amount must be greater than 0.')
            return render(request, 'user_profiles/bank_withdrawal.html', {'user': user})
        
        if not bank_name or not account_number:
            messages.error(request, 'Please provide bank details.')
            return render(request, 'user_profiles/bank_withdrawal.html', {'user': user})
        
        if len(account_number) != 10 or not account_number.isdigit():
            messages.error(request, 'Invalid account number. Must be 10 digits.')
            return render(request, 'user_profiles/bank_withdrawal.html', {'user': user})
        
        # Check balance
        if source == 'profile':
            if user.profile_balance < amount:
                messages.error(request, 'Insufficient profile balance.')
                return render(request, 'user_profiles/bank_withdrawal.html', {'user': user})
            
            if not run_secure_auth_challenge(user, f'Withdraw ₦{amount:,.2f} to {bank_name}'):
                messages.error(request, 'Authentication failed.')
                return render(request, 'user_profiles/bank_withdrawal.html', {'user': user})
            
            user.profile_balance -= amount
            
        else:
            if user.cart_balance < amount:
                messages.error(request, 'Insufficient cart balance.')
                return render(request, 'user_profiles/bank_withdrawal.html', {'user': user})
            
            if not run_secure_auth_challenge(user, f'Withdraw ₦{amount:,.2f} to {bank_name}'):
                messages.error(request, 'Authentication failed.')
                return render(request, 'user_profiles/bank_withdrawal.html', {'user': user})
            
            user.cart_balance -= amount
        
        user.save()
        
        emit_notification(
            user,
            f'Withdrawal of ₦{amount:,.2f} to {bank_name} (Account: {account_number}) initiated.',
            'FINANCE'
        )
        
        messages.success(request, f'Withdrawal of ₦{amount:,.2f} to {bank_name} initiated successfully!')
        return redirect('user_profiles:view')
    
    context = {
        'user': user,
    }
    return render(request, 'user_profiles/bank_withdrawal.html', context)


# ============================================================================
# ADD CAPITAL
# ============================================================================

@login_required
def add_capital(request):
    """Add capital to profile balance"""
    user = request.user
    
    # Sellers cannot add capital
    if user.current_mode == 'Seller':
        messages.error(request, 'Sellers cannot add capital directly. Switch to Hybrid mode.')
        return redirect('user_profiles:view')
    
    if request.method == 'POST':
        amount_str = request.POST.get('amount')
        payment_method = request.POST.get('payment_method')
        
        try:
            amount = float(amount_str)
        except (ValueError, TypeError):
            messages.error(request, 'Invalid amount format.')
            return render(request, 'user_profiles/add_capital.html', {'user': user})
        
        if amount <= 0:
            messages.error(request, 'Amount must be greater than 0.')
            return render(request, 'user_profiles/add_capital.html', {'user': user})
        
        if not run_secure_auth_challenge(user, f'Add ₦{amount:,.2f} to Profile'):
            messages.error(request, 'Authentication failed.')
            return render(request, 'user_profiles/add_capital.html', {'user': user})
        
        user.profile_balance += amount
        user.save()
        
        emit_notification(
            user,
            f'Successfully added ₦{amount:,.2f} to Profile balance.',
            'FINANCE'
        )
        
        messages.success(request, f'Successfully added ₦{amount:,.2f} to Profile balance!')
        return redirect('user_profiles:view')
    
    context = {
        'user': user,
    }
    return render(request, 'user_profiles/add_capital.html', context)


# ============================================================================
# IDENTITY CALIBRATION
# ============================================================================

@login_required
def identity_calibration(request):
    """Update user identity (first name, last name)"""
    user = request.user
    
    if request.method == 'POST':
        first_name = request.POST.get('first_name')
        last_name = request.POST.get('last_name')
        
        if not first_name or not last_name:
            messages.error(request, 'Both first name and last name are required.')
            return render(request, 'user_profiles/identity_calibration.html', {'user': user})
        
        if not run_secure_auth_challenge(user, 'Update Identity'):
            messages.error(request, 'Authentication failed.')
            return render(request, 'user_profiles/identity_calibration.html', {'user': user})
        
        user.first_name = first_name.capitalize()
        user.last_name = last_name.capitalize()
        user.save()
        
        emit_notification(
            user,
            f'Identity updated to {user.get_full_name()}.',
            'SYSTEM'
        )
        
        messages.success(request, 'Identity updated successfully!')
        return redirect('user_profiles:view')
    
    context = {
        'user': user,
    }
    return render(request, 'user_profiles/identity_calibration.html', context)


# ============================================================================
# THEME TOGGLE
# ============================================================================

@login_required
def toggle_theme(request):
    """Toggle terminal theme"""
    user = request.user
    
    current_theme = user.terminal_theme or 'DARK'
    new_theme = 'LIGHT' if current_theme == 'DARK' else 'DARK'
    user.terminal_theme = new_theme
    user.save()
    
    emit_notification(
        user,
        f'Theme switched to {new_theme}.',
        'SYSTEM'
    )
    
    messages.success(request, f'Theme switched to {new_theme}!')
    return redirect('user_profiles:view')


# ============================================================================
# PREMIUM TOOLS
# ============================================================================

@login_required
def premium_tools(request):
    """Premium tools portal"""
    user = request.user
    
    context = {
        'user': user,
    }
    return render(request, 'user_profiles/premium_tools.html', context)


@login_required
def business_card(request):
    """Digital business card generator"""
    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)
    
    context = {
        'user': user,
        'profile': profile,
    }
    return render(request, 'user_profiles/business_card.html', context)


@login_required
def escrow_ledger(request):
    """Active escrow ledger explorer"""
    user = request.user
    
    context = {
        'user': user,
    }
    return render(request, 'user_profiles/escrow_ledger.html', context)


# ============================================================================
# ABOUT SYSTEM
# ============================================================================

@login_required
def about_system(request):
    """About system page"""
    return render(request, 'user_profiles/about_system.html')