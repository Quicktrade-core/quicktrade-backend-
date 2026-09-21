# user_profiles/views.py
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
import io
import json
import random
import urllib.request

import cloudinary.uploader

from core.models import User
from core.decorators import api_login_required
from .models import Profile, ReputationEpoch
from core.utils import (
    emit_notification,
    run_secure_auth_challenge,
    check_lock_active,
    format_lock_time,
    validate_email,
)


# ============================================================================
# HELPERS
# ============================================================================

def _parse_body(request):
    if request.content_type and 'application/json' in request.content_type:
        try:
            return json.loads(request.body or '{}')
        except json.JSONDecodeError:
            return {}
    return request.POST


def _user_payload(user, profile):
    """
    Combined user + profile payload.

    NOTE: reputation fields are only included for Sellers.
    Buyers don't have reputation — it's a seller-only concept.
    """
    base = {
        'id': user.id,
        'email': user.email,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'full_name': user.get_full_name() or user.username,
        'username': user.username,
        'phone': user.phone or '',
        'current_mode': user.current_mode,   # read-only on the profile now
        'primary_verified': user.primary_verified,
        'kyc_verified': user.kyc_verified,
        'profile_balance': str(user.profile_balance),
        'cart_balance': str(user.cart_balance),
        'profile': {
            'bio': profile.bio or '',
            'location': profile.location or '',
            'website': profile.website or '',
            'avatar_url': profile.avatar_url,
            'referral_code': profile.referral_code or '',
            'email_notifications': profile.email_notifications,
            'push_notifications': profile.push_notifications,
        },
    }

    # Sellers get reputation stats. Buyers do not.
    if user.current_mode == 'Seller':
        base['seller_stats'] = {
            'trust_rating': user.trust_rating,
            'percentage_successful': user.percentage_successful,
            'successful_trades': user.successful_trades,
        }

    return base


# ============================================================================
# PROFILE (JSON API)
# ============================================================================

@csrf_exempt
@api_login_required
def profile_view(request):
    """
    GET /profile/  -> return the current user's profile.
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)

    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)

    return JsonResponse({
        'success': True,
        'data': _user_payload(user, profile),
    })


@csrf_exempt
@api_login_required
def edit_profile(request):
    """
    POST /profile/edit/
    Body: { first_name, last_name, email, phone, bio?, location?, website? }

    Notes:
      - Email is editable. Must be unique and valid.
      - Only fields that are present in the body are updated.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    data = _parse_body(request)
    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)

    errors = []

    # ---- First name ----
    if 'first_name' in data:
        fn = (data.get('first_name') or '').strip()
        if len(fn) > 50:
            errors.append('First name is too long.')
        else:
            user.first_name = fn

    # ---- Last name ----
    if 'last_name' in data:
        ln = (data.get('last_name') or '').strip()
        if len(ln) > 50:
            errors.append('Last name is too long.')
        else:
            user.last_name = ln

    # ---- Email ----
    if 'email' in data:
        email = (data.get('email') or '').strip().lower()
        if not validate_email(email):
            errors.append('Please enter a valid email address.')
        elif User.objects.filter(email=email).exclude(id=user.id).exists():
            errors.append('That email is already in use by another account.')
        else:
            user.email = email
            # Keep username synced to email (since we register with username=email)
            user.username = email

    # ---- Phone ----
    if 'phone' in data:
        phone = (data.get('phone') or '').strip()
        if phone and (not phone.isdigit() or len(phone) < 10 or len(phone) > 15):
            errors.append('Phone must be 10–15 digits.')
        else:
            user.phone = phone

    if errors:
        return JsonResponse({'success': False, 'error': errors[0]}, status=400)

    user.save(update_fields=['first_name', 'last_name', 'email', 'username', 'phone'])

    # ---- Profile extras (optional) ----
    profile_fields = []
    if 'bio' in data:
        profile.bio = (data.get('bio') or '').strip()[:500]
        profile_fields.append('bio')
    if 'location' in data:
        profile.location = (data.get('location') or '').strip()[:100]
        profile_fields.append('location')
    if 'website' in data:
        profile.website = (data.get('website') or '').strip()[:200]
        profile_fields.append('website')

    if profile_fields:
        profile.save(update_fields=profile_fields)

    emit_notification(user, 'Your profile was updated.', 'SYSTEM')

    return JsonResponse({
        'success': True,
        'message': 'Profile updated successfully.',
        'data': _user_payload(user, profile),
    })


@csrf_exempt
@api_login_required
def upload_avatar(request):
    """
    POST /profile/avatar/  (multipart/form-data)
    Field: avatar  -> image file

    Uploads to Cloudinary, saves the public_id and URL on Profile.
    Replaces any existing avatar.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)

    avatar_file = request.FILES.get('avatar')
    if not avatar_file:
        return JsonResponse({'success': False, 'error': 'No image file provided.'}, status=400)

    # size cap 5 MB
    if avatar_file.size > 5 * 1024 * 1024:
        return JsonResponse({'success': False, 'error': 'Image must be under 5 MB.'}, status=400)

    # content type check
    if not (avatar_file.content_type or '').startswith('image/'):
        return JsonResponse({'success': False, 'error': 'Only image files are allowed.'}, status=400)

    # Delete previous Cloudinary asset (best effort)
    if profile.avatar_public_id:
        try:
            cloudinary.uploader.destroy(profile.avatar_public_id)
        except Exception:
            pass

    # Upload new
    try:
        result = cloudinary.uploader.upload(
            avatar_file,
            folder='quicktrade/avatars',
            resource_type='image',
            overwrite=False,
        )
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Upload failed: {e}'}, status=500)

    profile.avatar_public_id = result.get('public_id')
    profile.avatar = result.get('secure_url')
    profile.save(update_fields=['avatar_public_id', 'avatar'])

    emit_notification(user, 'Your profile picture was updated.', 'SYSTEM')

    return JsonResponse({
        'success': True,
        'message': 'Avatar updated.',
        'data': {
            'avatar_url': profile.avatar_url,
        },
    })


@csrf_exempt
@api_login_required
def remove_avatar(request):
    """
    POST /profile/avatar/remove/
    Deletes the current avatar from Cloudinary and clears the fields.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)

    if profile.avatar_public_id:
        try:
            cloudinary.uploader.destroy(profile.avatar_public_id)
        except Exception:
            pass

    profile.avatar = None
    profile.avatar_public_id = None
    profile.save(update_fields=['avatar', 'avatar_public_id'])

    return JsonResponse({
        'success': True,
        'message': 'Avatar removed.',
        'data': {'avatar_url': None},
    })


# ============================================================================
# LEGACY HTML PAGES (kept so URLs don't 404)
# ============================================================================

@login_required
def profile_settings(request):
    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)

    if request.method == 'POST':
        profile.email_notifications = request.POST.get('email_notifications') == 'on'
        profile.push_notifications = request.POST.get('push_notifications') == 'on'
        profile.save()
        messages.success(request, 'Settings updated successfully!')
        return redirect('user_profiles:settings')

    return render(request, 'user_profiles/settings.html', {'user': user, 'profile': profile})


@login_required
def referral_view(request):
    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)

    if not profile.referral_code:
        prefix = (user.first_name[:3].upper() if user.first_name else 'USER')
        profile.referral_code = f"QT-{prefix}-{random.randint(100, 999)}"
        profile.save()

    referrals = Profile.objects.filter(referred_by=user)

    return render(request, 'user_profiles/referral.html', {
        'user': user, 'profile': profile,
        'referrals': referrals, 'referral_count': referrals.count(),
    })


@login_required
def referral_landing(request, code):
    try:
        profile = Profile.objects.get(referral_code=code)
        referrer = profile.user
    except Profile.DoesNotExist:
        messages.error(request, 'Invalid referral code.')
        return redirect('core:dashboard')

    if request.user.is_authenticated and request.user != referrer:
        user_profile, _ = Profile.objects.get_or_create(user=request.user)
        if not user_profile.referred_by:
            user_profile.referred_by = referrer
            user_profile.save()
            emit_notification(
                referrer,
                f'{request.user.get_full_name() or request.user.username} joined using your referral link!',
                'SOCIAL',
            )
            messages.success(
                request,
                f'You joined using {referrer.get_full_name() or referrer.username}\'s referral link!',
            )
            return redirect('core:dashboard')

    return render(request, 'user_profiles/referral_landing.html', {
        'referrer': referrer, 'code': code,
    })


@login_required
def historical_audits_view(request):
    user = request.user
    months = ["May 2026", "April 2026", "March 2026", "Feb 2026", "Jan 2026", "Dec 2025"]
    base_rating = user.trust_rating or 95.0
    base_completion = user.percentage_successful or 100.0

    historical_data = []
    for i, month in enumerate(months):
        ro = random.uniform(-2.0, 1.0) * (i + 1)
        co = random.uniform(-2.0, 1.0) * (i + 1)
        historical_data.append({
            'month': month,
            'rating': max(50.0, min(100.0, base_rating + ro)),
            'completion': max(50.0, min(100.0, base_completion + co)),
        })

    return render(request, 'user_profiles/historical_audits.html', {
        'user': user, 'historical_data': historical_data,
    })


# ============================================================================
# CAPITAL TRANSFERS
# ============================================================================

@login_required
def capital_transfer(request):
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

        is_locked, _ = check_lock_active(user, 'cart_lock_until')
        if is_locked:
            remaining = getattr(user, 'cart_lock_until', None)
            if remaining:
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
            emit_notification(user, f'Transferred ₦{amount:,.2f} from Profile to Cart.', 'FINANCE')
            messages.success(request, f'Transferred ₦{amount:,.2f} to Cart!')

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
            emit_notification(user, f'Transferred ₦{amount:,.2f} from Cart to Profile.', 'FINANCE')
            messages.success(request, f'Transferred ₦{amount:,.2f} to Profile!')

        return redirect('user_profiles:capital_transfer')

    return render(request, 'user_profiles/capital_transfer.html', {'user': user})


@login_required
def transfer_to_cart(request):
    return capital_transfer(request)


@login_required
def transfer_to_profile(request):
    return capital_transfer(request)


@login_required
def bank_withdrawal(request):
    user = request.user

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
        emit_notification(user, f'Withdrawal of ₦{amount:,.2f} to {bank_name} initiated.', 'FINANCE')
        messages.success(request, f'Withdrawal of ₦{amount:,.2f} to {bank_name} initiated!')
        return redirect('user_profiles:view')

    return render(request, 'user_profiles/bank_withdrawal.html', {'user': user})


@login_required
def add_capital(request):
    user = request.user

    if user.current_mode == 'Seller':
        messages.error(request, 'Sellers cannot add capital directly.')
        return redirect('user_profiles:view')

    if request.method == 'POST':
        amount_str = request.POST.get('amount')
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
        emit_notification(user, f'Added ₦{amount:,.2f} to Profile balance.', 'FINANCE')
        messages.success(request, f'Added ₦{amount:,.2f} to Profile balance!')
        return redirect('user_profiles:view')

    return render(request, 'user_profiles/add_capital.html', {'user': user})


@login_required
def identity_calibration(request):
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
        emit_notification(user, f'Identity updated to {user.get_full_name()}.', 'SYSTEM')
        messages.success(request, 'Identity updated successfully!')
        return redirect('user_profiles:view')

    return render(request, 'user_profiles/identity_calibration.html', {'user': user})


@login_required
def toggle_theme(request):
    user = request.user
    current_theme = user.terminal_theme or 'DARK'
    new_theme = 'LIGHT' if current_theme == 'DARK' else 'DARK'
    user.terminal_theme = new_theme
    user.save()
    emit_notification(user, f'Theme switched to {new_theme}.', 'SYSTEM')
    messages.success(request, f'Theme switched to {new_theme}!')
    return redirect('user_profiles:view')


@login_required
def premium_tools(request):
    return render(request, 'user_profiles/premium_tools.html', {'user': request.user})


@login_required
def business_card(request):
    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)
    return render(request, 'user_profiles/business_card.html', {'user': user, 'profile': profile})


@login_required
def escrow_ledger(request):
    return render(request, 'user_profiles/escrow_ledger.html', {'user': request.user})


@login_required
def about_system(request):
    return render(request, 'user_profiles/about_system.html')