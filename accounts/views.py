from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, authenticate, logout
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.http import JsonResponse
from django.contrib.auth.hashers import check_password
import datetime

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
    initialize_mode_epoch_timer
)
from core.email_utils import send_otp_email, send_welcome_email


# ============================================================================
# REGISTRATION
# ============================================================================

def register_view(request):
    """User registration with email validation and OTP verification"""
    
    # If user is already logged in, redirect to dashboard
    if request.user.is_authenticated:
        return redirect('core:dashboard')
    
    if request.method == 'POST':
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip().lower()
        password1 = request.POST.get('password1', '')
        password2 = request.POST.get('password2', '')
        
        # Step 1: Validate email
        if not validate_email(email):
            messages.error(request, 'Invalid email format. Please enter a valid email address.')
            return render(request, 'accounts/register.html')
        
        # Step 2: Check if user already exists
        if User.objects.filter(email=email).exists():
            messages.error(request, 'This email is already registered. Please sign in.')
            return render(request, 'accounts/register.html')
        
        # Step 3: Check if passwords match
        if password1 != password2:
            messages.error(request, 'Passwords do not match. Please try again.')
            return render(request, 'accounts/register.html')
        
        # Step 4: Validate password strength
        is_valid, errors = validate_password_strength(password1)
        if not is_valid:
            for error in errors:
                messages.error(request, error)
            return render(request, 'accounts/register.html')
        
        # Step 5: Create user (inactive until OTP verification)
        user = User.objects.create_user(
            username=email,
            email=email,
            password=password1,
            first_name=first_name,
            last_name=last_name,
            primary_verified=False,
        )
        
        # Step 6: Generate and save OTP
        otp_code = generate_otp()
        OTPVerification.objects.create(
            user=user,
            code=otp_code,
            expires_at=generate_otp_expiry(),
            purpose='REGISTRATION'
        )
        
        # Store user ID in session for OTP verification
        request.session['pending_verification_user_id'] = user.id
        
        # Step 7: Send OTP via Resend
        otp_result = send_otp_email(email, otp_code, purpose="registration")
        
        if otp_result['success']:
            messages.success(request, f'Verification code sent to {email}. Please check your email.')
            print(f"[OTP] Verification code for {email}: {otp_code}")  # For development
        else:
            messages.error(request, f'Failed to send verification email: {otp_result.get("error", "Unknown error")}')
            # Don't delete the user, they can try again
        
        return redirect('accounts:verify_otp')
    
    return render(request, 'accounts/register.html')


def verify_otp_view(request):
    """Verify OTP for registration"""
    
    user_id = request.session.get('pending_verification_user_id')
    if not user_id:
        messages.error(request, 'Session expired. Please register again.')
        return redirect('accounts:register')
    
    user = get_object_or_404(User, id=user_id)
    
    # Check if user is already verified
    if user.primary_verified:
        messages.info(request, 'Your account is already verified. Please sign in.')
        return redirect('accounts:sign_in')
    
    if request.method == 'POST':
        otp_code = request.POST.get('otp', '').strip()
        action = request.POST.get('action', '')
        
        # Resend OTP
        if action == 'resend':
            # Check if there's already an OTP that's still valid
            existing_otp = OTPVerification.objects.filter(
                user=user,
                purpose='REGISTRATION',
                verified=False
            ).first()
            
            if existing_otp and existing_otp.is_valid():
                messages.warning(request, 'Your current OTP is still valid. Please check your email.')
            else:
                # Create new OTP
                new_otp = generate_otp()
                OTPVerification.objects.create(
                    user=user,
                    code=new_otp,
                    expires_at=generate_otp_expiry(),
                    purpose='REGISTRATION'
                )
                
                # Send new OTP via Resend
                otp_result = send_otp_email(user.email, new_otp, purpose="registration")
                
                if otp_result['success']:
                    messages.success(request, f'New OTP sent to {user.email}')
                    print(f"[OTP] New verification code for {user.email}: {new_otp}")
                else:
                    messages.error(request, f'Failed to send OTP: {otp_result.get("error", "Unknown error")}')
        
        # Verify OTP
        else:
            otp = OTPVerification.objects.filter(
                user=user,
                code=otp_code,
                purpose='REGISTRATION',
                verified=False
            ).first()
            
            if otp and otp.is_valid():
                # Mark OTP as verified
                otp.verified = True
                otp.save()
                
                # Mark user as verified
                user.primary_verified = True
                user.save()
                
                # Send welcome email
                send_welcome_email(user.email, user.first_name or user.username)
                
                # Log the user in
                login(request, user)
                
                # Clean up session
                request.session.pop('pending_verification_user_id', None)
                
                messages.success(request, 'Email verified successfully! Welcome to QuickTrade Metaverse.')
                return redirect('accounts:select_mode')
            
            else:
                if otp:
                    messages.error(request, 'OTP has expired. Please request a new one.')
                else:
                    messages.error(request, 'Invalid OTP code. Please try again.')
    
    return render(request, 'accounts/verify_otp.html', {
        'user': user,
        'email': user.email
    })


# ============================================================================
# LOGIN
# ============================================================================

def sign_in_view(request):
    """User login with email/phone and password"""
    
    if request.user.is_authenticated:
        return redirect('core:dashboard')
    
    if request.method == 'POST':
        identifier = request.POST.get('identifier', '').strip().lower()
        password = request.POST.get('password', '')
        remember_me = request.POST.get('remember_me', False)
        
        # Get client IP and user agent for logging
        ip_address = request.META.get('REMOTE_ADDR')
        user_agent = request.META.get('HTTP_USER_AGENT', '')
        
        # Try to find user by email
        try:
            user = User.objects.get(email=identifier)
        except User.DoesNotExist:
            # Try to find by phone (if phone field exists)
            try:
                user = User.objects.get(phone=identifier)
            except (User.DoesNotExist, ValueError):
                # Log failed attempt
                LoginAttempt.objects.create(
                    email=identifier,
                    ip_address=ip_address,
                    user_agent=user_agent,
                    success=False
                )
                messages.error(request, 'Invalid email/phone or password.')
                return render(request, 'accounts/sign_in.html')
        
        # Check if user is banned
        if user.banned:
            messages.error(request, 'Your account has been permanently banned. Please contact support.')
            return render(request, 'accounts/sign_in.html')
        
        # Check if account is locked (too many failed attempts)
        is_locked, lock_time = is_account_locked(user, 'withdraw_lock_until')
        if is_locked:
            remaining = get_remaining_lock_time(user, 'withdraw_lock_until')
            messages.error(request, f'Account is locked. Please try again in {format_lock_time(remaining)}.')
            return render(request, 'accounts/sign_in.html')
        
        # Verify password
        if user.check_password(password):
            # Update last activity
            user.last_activity = timezone.now()
            user.save()
            
            # Log successful attempt
            LoginAttempt.objects.create(
                user=user,
                email=user.email,
                ip_address=ip_address,
                user_agent=user_agent,
                success=True
            )
            
            # Log the user in
            login(request, user)
            
            # Set session expiry based on remember me
            if remember_me:
                request.session.set_expiry(1209600)  # 2 weeks
            else:
                request.session.set_expiry(3600)  # 1 hour
            
            # Check if user has selected mode
            if not user.current_mode or user.current_mode == 'Buyer':
                return redirect('accounts:select_mode')
            
            messages.success(request, f'Welcome back, {user.first_name}!')
            return redirect('core:dashboard')
        
        else:
            # Log failed attempt
            LoginAttempt.objects.create(
                user=user,
                email=user.email,
                ip_address=ip_address,
                user_agent=user_agent,
                success=False
            )
            
            # Increment failed attempts (track in session)
            failed_attempts = request.session.get('failed_login_attempts', 0) + 1
            request.session['failed_login_attempts'] = failed_attempts
            
            # Lock account after 5 failed attempts
            if failed_attempts >= 5:
                user.withdraw_lock_until = timezone.now() + timezone.timedelta(minutes=30)
                user.save()
                messages.error(request, 'Too many failed login attempts. Account locked for 30 minutes.')
                request.session['failed_login_attempts'] = 0
            else:
                messages.error(request, f'Invalid password. {5 - failed_attempts} attempts remaining.')
            
            return render(request, 'accounts/sign_in.html')
    
    return render(request, 'accounts/sign_in.html')


# ============================================================================
# LOGOUT
# ============================================================================

@login_required
def logout_view(request):
    """User logout"""
    
    # Update last activity before logout
    request.user.last_activity = timezone.now()
    request.user.save()
    
    logout(request)
    messages.success(request, 'You have been logged out successfully.')
    return redirect('accounts:sign_in')


# ============================================================================
# MODE SELECTION
# ============================================================================

@login_required
def select_mode_view(request):
    """Select user mode (Buyer, Seller, Hybrid) and gender"""
    
    user = request.user
    
    if request.method == 'POST':
        mode = request.POST.get('mode')
        gender = request.POST.get('gender')
        
        # Validate mode
        if mode not in ['Buyer', 'Seller', 'Hybrid']:
            messages.error(request, 'Invalid mode selected.')
            return render(request, 'accounts/select_mode.html')
        
        # Validate gender
        if gender not in ['Male', 'Female', 'Custom']:
            messages.error(request, 'Invalid gender selected.')
            return render(request, 'accounts/select_mode.html')
        
        # Update user
        user.current_mode = mode
        user.gender = gender
        user.save()
        
        # Initialize reputation epoch
        initialize_mode_epoch_timer(user)
        
        # Send welcome notification
        emit_notification(
            user,
            f'Welcome to QuickTrade Metaverse! You are now in {mode} mode.',
            'WELCOME'
        )
        
        messages.success(request, f'Mode set to {mode}. Welcome to QuickTrade!')
        return redirect('core:dashboard')
    
    return render(request, 'accounts/select_mode.html')


# ============================================================================
# PASSWORD MANAGEMENT
# ============================================================================

def forgotten_password_gate(request):
    """Forgotten password recovery with OTP"""
    
    if request.user.is_authenticated:
        return redirect('core:dashboard')
    
    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        action = request.POST.get('action', '')
        
        # Validate email
        if not validate_email(email):
            messages.error(request, 'Please enter a valid email address.')
            return render(request, 'accounts/forgotten_password.html')
        
        # Check if user exists
        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            messages.error(request, 'No account found with this email address.')
            return render(request, 'accounts/forgotten_password.html')
        
        # Check if user is locked
        if user.banned:
            messages.error(request, 'This account has been permanently banned.')
            return render(request, 'accounts/forgotten_password.html')
        
        # Option 1: OTP-based recovery
        if action == 'otp':
            # Generate OTP
            otp_code = generate_otp()
            OTPVerification.objects.create(
                user=user,
                code=otp_code,
                expires_at=generate_otp_expiry(),
                purpose='PASSWORD_RESET'
            )
            
            # Store user ID in session
            request.session['password_reset_user_id'] = user.id
            
            # Send OTP via Resend
            otp_result = send_otp_email(email, otp_code, purpose="password_reset")
            
            if otp_result['success']:
                messages.success(request, f'OTP sent to {email}. Please check your email.')
                print(f"[OTP] Password reset code for {email}: {otp_code}")
            else:
                messages.error(request, f'Failed to send OTP: {otp_result.get("error", "Unknown error")}')
            
            return redirect('accounts:reset_password_with_otp')
        
        # Option 2: PIN-based recovery
        elif action == 'pin':
            pin = request.POST.get('pin', '').strip()
            
            if user.pin == pin:
                # Store user ID in session
                request.session['password_reset_user_id'] = user.id
                request.session['pin_verified'] = True
                
                messages.success(request, 'PIN verified. Please enter your new password.')
                return render(request, 'accounts/reset_password_confirm.html', {'user': user})
            else:
                messages.error(request, 'Invalid PIN. Please try again.')
                return render(request, 'accounts/forgotten_password.html', {'user': user})
    
    return render(request, 'accounts/forgotten_password.html')


def reset_password_with_otp(request):
    """Reset password using OTP verification"""
    
    user_id = request.session.get('password_reset_user_id')
    if not user_id:
        messages.error(request, 'Session expired. Please start over.')
        return redirect('accounts:forgotten_password')
    
    user = get_object_or_404(User, id=user_id)
    
    if request.method == 'POST':
        otp_code = request.POST.get('otp', '').strip()
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')
        action = request.POST.get('action', '')
        
        # Resend OTP
        if action == 'resend':
            new_otp = generate_otp()
            OTPVerification.objects.create(
                user=user,
                code=new_otp,
                expires_at=generate_otp_expiry(),
                purpose='PASSWORD_RESET'
            )
            
            # Send new OTP via Resend
            otp_result = send_otp_email(user.email, new_otp, purpose="password_reset")
            
            if otp_result['success']:
                messages.success(request, f'New OTP sent to {user.email}')
                print(f"[OTP] New password reset code for {user.email}: {new_otp}")
            else:
                messages.error(request, f'Failed to send OTP: {otp_result.get("error", "Unknown error")}')
            
            return render(request, 'accounts/reset_password_otp.html', {'user': user})
        
        # Verify OTP and reset password
        otp = OTPVerification.objects.filter(
            user=user,
            code=otp_code,
            purpose='PASSWORD_RESET',
            verified=False
        ).first()
        
        if otp and otp.is_valid():
            # Validate new password
            if new_password != confirm_password:
                messages.error(request, 'Passwords do not match.')
                return render(request, 'accounts/reset_password_otp.html', {'user': user})
            
            is_valid, errors = validate_password_strength(new_password)
            if not is_valid:
                for error in errors:
                    messages.error(request, error)
                return render(request, 'accounts/reset_password_otp.html', {'user': user})
            
            # Update password
            user.set_password(new_password)
            user.save()
            
            # Mark OTP as verified
            otp.verified = True
            otp.save()
            
            # Clean up session
            request.session.pop('password_reset_user_id', None)
            
            messages.success(request, 'Password reset successfully! Please sign in with your new password.')
            return redirect('accounts:sign_in')
        
        else:
            messages.error(request, 'Invalid or expired OTP. Please try again.')
    
    return render(request, 'accounts/reset_password_otp.html', {'user': user})


@login_required
def change_password_view(request):
    """Change password with current password verification"""
    
    user = request.user
    
    if request.method == 'POST':
        current_password = request.POST.get('current_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')
        
        # Verify current password
        if not user.check_password(current_password):
            messages.error(request, 'Current password is incorrect.')
            return render(request, 'accounts/change_password.html')
        
        # Verify new passwords match
        if new_password != confirm_password:
            messages.error(request, 'New passwords do not match.')
            return render(request, 'accounts/change_password.html')
        
        # Validate new password strength
        is_valid, errors = validate_password_strength(new_password)
        if not is_valid:
            for error in errors:
                messages.error(request, error)
            return render(request, 'accounts/change_password.html')
        
        # Update password
        user.set_password(new_password)
        user.save()
        
        # Send notification
        emit_notification(
            user,
            'Your password has been changed successfully.',
            'SECURITY'
        )
        
        messages.success(request, 'Password changed successfully!')
        return redirect('accounts:change_password')
    
    return render(request, 'accounts/change_password.html')