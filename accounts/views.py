# accounts/views.py
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, authenticate, logout
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.http import JsonResponse
from django.contrib.auth.hashers import check_password
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.conf import settings as django_settings
import datetime
import json

from core.models import User
from accounts.models import OTPVerification, LoginAttempt
from core.utils import (
    validate_password_strength,
    generate_otp,
    generate_otp_expiry,
    validate_email,
    is_account_locked,
    get_remaining_lock_time,
    format_lock_time,
    emit_notification,
    initialize_mode_epoch_timer,
    hash_pin,
)
from core.email_utils import send_otp_email, send_welcome_email
from rest_framework.authtoken.models import Token


# ============================================================================
# DEV TOGGLE
# ============================================================================
# Set OTP_BYPASS=True in .env (or on Render environment) to:
#   1. Skip the actual email send (so we don't hang on Render's SMTP block)
#   2. Accept any 6-digit code on verify-otp
# NEVER leave this on in production with real users.
# ============================================================================
OTP_BYPASS = getattr(django_settings, 'OTP_BYPASS', False)


# ============================================================================
# HELPERS
# ============================================================================

def _parse_body(request):
    """Return a dict from JSON or POST data."""
    if request.content_type and 'application/json' in request.content_type:
        try:
            return json.loads(request.body or '{}')
        except json.JSONDecodeError:
            return {}
    return request.POST


def _user_payload(user):
    return {
        'id': user.id,
        'email': user.email,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'current_mode': user.current_mode,
        'primary_verified': user.primary_verified,
        'profile_balance': str(user.profile_balance),
        'cart_balance': str(user.cart_balance),
    }


# ============================================================================
# REGISTRATION
# ============================================================================

@csrf_exempt
def register_view(request):
    """
    User registration with email validation and OTP verification.
    POST /accounts/register/
    """
    if request.user.is_authenticated:
        return JsonResponse({'success': False, 'error': 'You are already logged in.'}, status=400)

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required for registration'}, status=405)

    data = _parse_body(request)
    first_name = (data.get('first_name') or '').strip()
    last_name = (data.get('last_name') or '').strip()
    email = (data.get('email') or '').strip().lower()
    password1 = data.get('password', '')
    password2 = data.get('password2') or data.get('confirm_password') or password1
    phone = (data.get('phone') or '').strip()
    current_mode = data.get('current_mode', 'Buyer')

    # 1. Validate email
    if not validate_email(email):
        return JsonResponse({'success': False, 'error': 'Invalid email format. Please enter a valid email address.'}, status=400)

    # 2. Check duplicate
    if User.objects.filter(email=email).exists():
        return JsonResponse({'success': False, 'error': 'This email is already registered. Please sign in.'}, status=400)

    # 3. Passwords match
    if password1 != password2:
        return JsonResponse({'success': False, 'error': 'Passwords do not match. Please try again.'}, status=400)

    # 4. Password strength
    is_valid, errors = validate_password_strength(password1)
    if not is_valid:
        return JsonResponse({'success': False, 'error': errors[0] if errors else 'Password does not meet requirements.'}, status=400)

    # 5. Create user (inactive until OTP verified)
    user = User.objects.create_user(
        username=email,
        email=email,
        password=password1,
        first_name=first_name,
        last_name=last_name,
        current_mode=current_mode,
        primary_verified=False,
        is_active=False,
    )

    if phone:
        user.phone = phone
        user.save(update_fields=['phone'])

    # 6. OTP
    otp_code = generate_otp()
    OTPVerification.objects.create(
        user=user,
        code=otp_code,
        expires_at=generate_otp_expiry(),
        purpose='REGISTRATION'
    )

    # 7. Send (or skip when OTP_BYPASS is on)
    if OTP_BYPASS:
        # DEV MODE: skip the actual email so we don't hang on Render's SMTP block
        print(f"[OTP] DEV BYPASS — skipping email. Code would be: {otp_code}")
        return JsonResponse({
            'success': True,
            'data': {
                'user_id': user.id,
                'email': user.email,
                'message': 'OTP bypass active — enter any 6-digit code'
            }
        })

    # Normal mode: actually send
    otp_result = send_otp_email(email, otp_code, purpose="registration")

    if otp_result['success']:
        print(f"[OTP] Verification code for {email}: {otp_code}")
        return JsonResponse({
            'success': True,
            'data': {
                'user_id': user.id,
                'email': user.email,
                'message': 'OTP sent successfully'
            }
        })

    return JsonResponse({
        'success': False,
        'error': f'Failed to send verification email: {otp_result.get("error", "Unknown error")}'
    }, status=500)


@csrf_exempt
def verify_otp_view(request):
    """
    Verify OTP for registration.
    POST /accounts/verify-otp/

    If OTP_BYPASS is True (env var), any 6-digit code is accepted.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required for OTP verification'}, status=405)

    data = _parse_body(request)
    email = (data.get('email') or '').strip().lower()
    otp_code = (data.get('otp') or data.get('code') or '').strip()

    if not email:
        return JsonResponse({'success': False, 'error': 'Email is required'}, status=400)

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'User not found'}, status=404)

    if user.primary_verified:
        return JsonResponse({'success': False, 'error': 'User already verified'}, status=400)

    # ----------------------------------------------------------------
    # BYPASS MODE — accept any 6-digit code
    # ----------------------------------------------------------------
    if OTP_BYPASS:
        if not (otp_code.isdigit() and len(otp_code) == 6):
            return JsonResponse({
                'success': False,
                'error': 'Please enter a 6-digit code.'
            }, status=400)

        # Mark any pending registration OTPs as verified (cleanup)
        OTPVerification.objects.filter(
            user=user, purpose='REGISTRATION', verified=False
        ).update(verified=True)

        # Activate the user
        user.primary_verified = True
        user.is_active = True
        user.save(update_fields=['primary_verified', 'is_active'])

        # Try welcome email (best effort — will fail silently if SMTP is blocked)
        try:
            send_welcome_email(user.email, user.first_name or user.username)
        except Exception as e:
            print(f"[WELCOME] skipped (OTP bypass active): {e}")

        # Log the user in
        login(request, user)
        request.session.save()

        # Get or create token
        token_key = None
        try:
            token, _ = Token.objects.get_or_create(user=user)
            token_key = token.key
        except Exception:
            pass

        payload = {
            'success': True,
            'data': {
                'user': _user_payload(user),
                'message': 'Email verified successfully! (dev mode)',
            }
        }
        if token_key:
            payload['data']['token'] = token_key

        print(f"[OTP] ✅ DEV BYPASS accepted code '{otp_code}' for {email}")
        return JsonResponse(payload)

    # ----------------------------------------------------------------
    # NORMAL MODE — real OTP verification
    # ----------------------------------------------------------------
    otp = OTPVerification.objects.filter(
        user=user,
        code=otp_code,
        purpose='REGISTRATION',
        verified=False
    ).first()

    if otp and otp.is_valid():
        otp.verified = True
        otp.save(update_fields=['verified'])

        user.primary_verified = True
        user.is_active = True
        user.save(update_fields=['primary_verified', 'is_active'])

        send_welcome_email(user.email, user.first_name or user.username)

        login(request, user)
        request.session.save()

        token_key = None
        try:
            token, _ = Token.objects.get_or_create(user=user)
            token_key = token.key
        except Exception:
            pass

        payload = {
            'success': True,
            'data': {
                'user': _user_payload(user),
                'message': 'Email verified successfully!'
            }
        }
        if token_key:
            payload['data']['token'] = token_key

        return JsonResponse(payload)

    if otp:
        return JsonResponse({'success': False, 'error': 'OTP has expired. Please request a new one.'}, status=400)
    return JsonResponse({'success': False, 'error': 'Invalid OTP code. Please try again.'}, status=400)


@csrf_exempt
@require_http_methods(["POST"])
def resend_otp_view(request):
    """
    Resend OTP for registration.
    POST /accounts/resend-otp/
    """
    data = _parse_body(request)
    email = (data.get('email') or '').strip().lower()

    if not email:
        return JsonResponse({'success': False, 'error': 'Email is required'}, status=400)

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'User not found'}, status=404)

    if user.primary_verified:
        return JsonResponse({'success': False, 'error': 'User already verified'}, status=400)

    otp_code = generate_otp()
    OTPVerification.objects.create(
        user=user,
        code=otp_code,
        expires_at=generate_otp_expiry(),
        purpose='REGISTRATION'
    )

    # Skip email when bypass is active
    if OTP_BYPASS:
        print(f"[OTP] DEV BYPASS — skipping resend email. Code would be: {otp_code}")
        return JsonResponse({
            'success': True,
            'message': 'OTP bypass active — enter any 6-digit code'
        })

    otp_result = send_otp_email(email, otp_code, purpose="registration")

    if otp_result['success']:
        print(f"[OTP] New verification code for {email}: {otp_code}")
        return JsonResponse({'success': True, 'message': 'OTP resent successfully'})

    return JsonResponse({
        'success': False,
        'error': otp_result.get('error', 'Failed to send OTP')
    }, status=500)


# ============================================================================
# LOGIN / LOGOUT
# ============================================================================

@csrf_exempt
def sign_in_view(request):
    """
    User login with email/phone + password.
    POST /accounts/sign-in/
    """
    if request.user.is_authenticated:
        user = request.user
        return JsonResponse({
            'success': True,
            'message': 'Already logged in',
            'data': {'user': _user_payload(user)}
        })

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required for login'}, status=405)

    data = _parse_body(request)
    identifier = (data.get('identifier') or data.get('email') or '').strip().lower()
    password = data.get('password', '')
    remember_me = str(data.get('remember_me', '')).lower() in ('1', 'true', 'yes', 'on')

    ip_address = request.META.get('REMOTE_ADDR')
    user_agent = request.META.get('HTTP_USER_AGENT', '')

    try:
        user = User.objects.get(email=identifier)
    except User.DoesNotExist:
        try:
            user = User.objects.get(phone=identifier)
        except (User.DoesNotExist, ValueError):
            LoginAttempt.objects.create(
                email=identifier, ip_address=ip_address,
                user_agent=user_agent, success=False
            )
            return JsonResponse({'success': False, 'error': 'Invalid email/phone or password.'}, status=400)

    if user.banned:
        return JsonResponse({'success': False, 'error': 'Your account has been permanently banned. Please contact support.'}, status=403)

    if not user.primary_verified:
        return JsonResponse({
            'success': False,
            'error': 'Email not verified. Please verify your OTP first.',
            'code': 'EMAIL_NOT_VERIFIED',
            'data': {'email': user.email}
        }, status=403)

    is_locked, lock_time = is_account_locked(user, 'withdraw_lock_until')
    if is_locked:
        remaining = get_remaining_lock_time(user, 'withdraw_lock_until')
        return JsonResponse({
            'success': False,
            'error': f'Account is locked. Please try again in {format_lock_time(remaining)}.'
        }, status=403)

    if not user.check_password(password):
        LoginAttempt.objects.create(
            user=user, email=user.email, ip_address=ip_address,
            user_agent=user_agent, success=False
        )
        failed_attempts = request.session.get('failed_login_attempts', 0) + 1
        request.session['failed_login_attempts'] = failed_attempts

        if failed_attempts >= 5:
            user.withdraw_lock_until = timezone.now() + timezone.timedelta(minutes=30)
            user.save(update_fields=['withdraw_lock_until'])
            request.session['failed_login_attempts'] = 0
            return JsonResponse({
                'success': False,
                'error': 'Too many failed login attempts. Account locked for 30 minutes.'
            }, status=403)

        return JsonResponse({
            'success': False,
            'error': f'Invalid password. {5 - failed_attempts} attempts remaining.'
        }, status=400)

    user.last_activity = timezone.now()
    user.save(update_fields=['last_activity'])

    LoginAttempt.objects.create(
        user=user, email=user.email, ip_address=ip_address,
        user_agent=user_agent, success=True
    )

    login(request, user)
    request.session['failed_login_attempts'] = 0
    request.session.set_expiry(1209600 if remember_me else 3600)

    token_key = None
    try:
        token, _ = Token.objects.get_or_create(user=user)
        token_key = token.key
    except Exception:
        pass

    payload = {
        'success': True,
        'data': {'user': _user_payload(user)},
        'message': f'Welcome back, {user.first_name or user.username}!'
    }
    if token_key:
        payload['data']['token'] = token_key

    return JsonResponse(payload)


@login_required
def logout_view(request):
    """POST /accounts/logout/"""
    request.user.last_activity = timezone.now()
    request.user.save(update_fields=['last_activity'])

    try:
        Token.objects.filter(user=request.user).delete()
    except Exception:
        pass

    logout(request)
    return JsonResponse({'success': True, 'message': 'You have been logged out successfully.'})


# ============================================================================
# MODE SELECTION
# ============================================================================

@csrf_exempt
def select_mode_view(request):
    """
    Select user mode (Buyer / Seller).
    POST /accounts/select-mode/
    Accepts session OR 'Authorization: Token <key>'.
    """
    user = request.user

    if not user.is_authenticated:
        auth_header = request.headers.get('Authorization', '')
        if auth_header.startswith('Token '):
            token_key = auth_header.split(' ', 1)[1].strip()
            try:
                token = Token.objects.get(key=token_key)
                user = token.user
                request.user = user
            except Token.DoesNotExist:
                return JsonResponse({'success': False, 'error': 'Invalid or expired token. Please login again.'}, status=401)
        else:
            return JsonResponse({'success': False, 'error': 'You must be logged in to select a mode.'}, status=401)

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    data = _parse_body(request)
    mode = data.get('mode')
    gender = data.get('gender', 'Male')

    if mode not in ['Buyer', 'Seller']:
        return JsonResponse({'success': False, 'error': 'Invalid mode selected. Must be Buyer or Seller.'}, status=400)

    user.current_mode = mode
    if gender:
        user.gender = gender
    user.save(update_fields=['current_mode', 'gender'])

    initialize_mode_epoch_timer(user)

    emit_notification(
        user,
        f'Welcome to QuickTrade Metaverse! You are now in {mode} mode.',
        'WELCOME'
    )

    return JsonResponse({
        'success': True,
        'message': f'Mode set to {mode}',
        'data': {'current_mode': user.current_mode, 'gender': user.gender}
    })


# ============================================================================
# PASSWORD MANAGEMENT
# ============================================================================

@csrf_exempt
def forgotten_password_gate(request):
    """
    Request a password reset OTP.
    POST /accounts/forgot-password/
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    data = _parse_body(request)
    email = (data.get('email') or '').strip().lower()

    if not validate_email(email):
        return JsonResponse({'success': False, 'error': 'Please enter a valid email address.'}, status=400)

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        return JsonResponse({'success': True, 'message': 'If that email exists, an OTP has been sent.'})

    if user.banned:
        return JsonResponse({'success': False, 'error': 'This account has been permanently banned.'}, status=403)

    otp_code = generate_otp()
    OTPVerification.objects.create(
        user=user,
        code=otp_code,
        expires_at=generate_otp_expiry(),
        purpose='PASSWORD_RESET'
    )

    request.session['password_reset_user_id'] = user.id

    # Skip email when bypass is active
    if OTP_BYPASS:
        print(f"[OTP] DEV BYPASS — skipping reset email. Code would be: {otp_code}")
        return JsonResponse({
            'success': True,
            'message': 'OTP bypass active — enter any 6-digit code'
        })

    otp_result = send_otp_email(email, otp_code, purpose="password_reset")
    if otp_result['success']:
        print(f"[OTP] Password reset code for {email}: {otp_code}")
        return JsonResponse({'success': True, 'message': f'OTP sent to {email}.'})

    return JsonResponse({'success': False, 'error': otp_result.get('error', 'Failed to send OTP')}, status=500)


@csrf_exempt
def reset_password_with_otp(request):
    """
    Reset password using OTP.
    POST /accounts/reset-password-otp/
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    data = _parse_body(request)
    email = (data.get('email') or '').strip().lower()
    otp_code = (data.get('otp') or '').strip()
    new_password = data.get('new_password', '')
    confirm_password = data.get('confirm_password', '')

    if not (email and otp_code and new_password):
        return JsonResponse({'success': False, 'error': 'email, otp, new_password are required'}, status=400)

    if new_password != confirm_password:
        return JsonResponse({'success': False, 'error': 'Passwords do not match.'}, status=400)

    is_valid, errors = validate_password_strength(new_password)
    if not is_valid:
        return JsonResponse({'success': False, 'error': errors[0] if errors else 'Password too weak.'}, status=400)

    try:
        user = User.objects.get(email=email)
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Invalid request.'}, status=400)

    # Bypass for dev
    if OTP_BYPASS:
        if not (otp_code.isdigit() and len(otp_code) == 6):
            return JsonResponse({'success': False, 'error': 'Please enter a 6-digit code.'}, status=400)

        user.set_password(new_password)
        user.save(update_fields=['password'])

        OTPVerification.objects.filter(
            user=user, purpose='PASSWORD_RESET', verified=False
        ).update(verified=True)

        request.session.pop('password_reset_user_id', None)

        return JsonResponse({'success': True, 'message': 'Password reset successfully. Please sign in.'})

    # Normal mode
    otp = OTPVerification.objects.filter(
        user=user, code=otp_code, purpose='PASSWORD_RESET', verified=False
    ).first()

    if not otp or not otp.is_valid():
        return JsonResponse({'success': False, 'error': 'Invalid or expired OTP.'}, status=400)

    user.set_password(new_password)
    user.save(update_fields=['password'])

    otp.verified = True
    otp.save(update_fields=['verified'])

    request.session.pop('password_reset_user_id', None)

    return JsonResponse({'success': True, 'message': 'Password reset successfully. Please sign in.'})


@login_required
@csrf_exempt
def change_password_view(request):
    """
    Change password with current password verification.
    POST /accounts/change-password/
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    data = _parse_body(request)
    current_password = data.get('current_password', '')
    new_password = data.get('new_password', '')
    confirm_password = data.get('confirm_password', '')

    user = request.user

    if not user.check_password(current_password):
        return JsonResponse({'success': False, 'error': 'Current password is incorrect.'}, status=400)

    if new_password != confirm_password:
        return JsonResponse({'success': False, 'error': 'New passwords do not match.'}, status=400)

    is_valid, errors = validate_password_strength(new_password)
    if not is_valid:
        return JsonResponse({'success': False, 'error': errors[0] if errors else 'Password too weak.'}, status=400)

    user.set_password(new_password)
    user.save(update_fields=['password'])

    emit_notification(user, 'Your password has been changed successfully.', 'SECURITY')

    return JsonResponse({'success': True, 'message': 'Password changed successfully!'})


# ============================================================================
# PIN MANAGEMENT
# ============================================================================

@login_required
@csrf_exempt
def set_pin_view(request):
    """POST /accounts/set-pin/"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    data = _parse_body(request)
    pin = str(data.get('pin', '')).strip()
    confirm_pin = str(data.get('confirm_pin', '')).strip()
    current_pin = str(data.get('current_pin', '')).strip()

    if not (pin.isdigit() and len(pin) == 6):
        return JsonResponse({'success': False, 'error': 'PIN must be exactly 6 digits.'}, status=400)

    if pin != confirm_pin:
        return JsonResponse({'success': False, 'error': 'PINs do not match.'}, status=400)

    user = request.user
    existing = getattr(user, 'pin', None)

    if existing and existing not in ('000000', ''):
        from core.utils import check_pin
        if not check_pin(user, current_pin):
            return JsonResponse({'success': False, 'error': 'Current PIN is incorrect.'}, status=400)

    user.pin = hash_pin(pin)
    user.save(update_fields=['pin'])

    emit_notification(user, 'Transaction PIN updated successfully.', 'SECURITY')

    return JsonResponse({'success': True, 'message': 'Transaction PIN set successfully.'})


@login_required
@csrf_exempt
def verify_pin_view(request):
    """POST /accounts/verify-pin/"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST request required'}, status=405)

    data = _parse_body(request)
    pin = str(data.get('pin', '')).strip()

    from core.utils import check_pin
    if check_pin(request.user, pin):
        return JsonResponse({'success': True, 'message': 'PIN verified.'})

    return JsonResponse({'success': False, 'error': 'Invalid PIN.'}, status=400)


@login_required
def pin_status_view(request):
    """GET /accounts/pin-status/"""
    user = request.user
    pin = getattr(user, 'pin', None)
    configured = bool(pin and pin not in ('000000', ''))
    return JsonResponse({'success': True, 'data': {'pin_configured': configured}})