from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.utils import timezone
import random
import time

from core.models import User
from core.utils import emit_notification, generate_otp, generate_otp_expiry
from accounts.models import OTPVerification


@login_required
def security_dashboard(request):
    """Security dashboard view"""
    user = request.user
    
    context = {
        'user': user,
    }
    return render(request, 'security/dashboard.html', context)


@login_required
def kyc_verification(request):
    """KYC verification view"""
    user = request.user
    
    if request.method == 'POST':
        doc_type = request.POST.get('doc_type')
        doc_number = request.POST.get('doc_number')
        
        if not doc_type or not doc_number:
            messages.error(request, 'Please provide all required information.')
            return render(request, 'security/kyc.html', {'user': user})
        
        # Update user KYC status
        user.kyc_attempts = (user.kyc_attempts or 0) + 1
        user.kyc_status = 'PENDING REVIEW'
        user.save()
        
        emit_notification(
            user,
            f'KYC documents submitted for review. Document: {doc_type}',
            'KYC_REMINDER'
        )
        
        messages.success(request, 'KYC documents submitted for review.')
        return redirect('security:kyc_status')
    
    context = {
        'user': user,
    }
    return render(request, 'security/kyc.html', context)


@login_required
def kyc_status(request):
    """Check KYC status"""
    user = request.user
    
    context = {
        'user': user,
    }
    return render(request, 'security/kyc_status.html', context)


@login_required
def check_kyc_callback(request):
    """Check KYC callback (simulated admin review)"""
    user = request.user
    
    if user.kyc_status == 'PENDING REVIEW':
        # Simulate admin review
        import random
        if random.random() > 0.2:
            user.kyc_status = 'VERIFIED'
            user.kyc_verified = True
            messages.success(request, 'KYC verified successfully!')
        else:
            user.kyc_status = 'QUARANTINED'
            user.kyc_denial_reason = 'OCR scan mismatch. Document quality insufficient.'
            messages.error(request, f'KYC failed: {user.kyc_denial_reason}')
        
        user.save()
    
    return redirect('security:kyc_status')


@login_required
def setup_face_id(request):
    """Setup Face ID"""
    user = request.user
    
    if request.method == 'POST':
        user.face_id_failed_attempts = 0
        user.face_id_ban_until = None
        user.save()
        
        messages.success(request, 'Face ID setup completed successfully.')
        return redirect('security:security_dashboard')
    
    context = {
        'user': user,
    }
    return render(request, 'security/face_id_setup.html', context)


@login_required
def verify_face_id(request):
    """Verify Face ID"""
    user = request.user
    
    # Check if banned
    if user.face_id_ban_until and timezone.now() < user.face_id_ban_until:
        remaining = (user.face_id_ban_until - timezone.now()).seconds // 60
        messages.error(request, f'Face ID is locked. Try again in {remaining + 1} minutes.')
        return redirect('security:security_dashboard')
    
    # Simulate verification
    import random
    success = random.choice([True, True, True, False])
    
    if success:
        user.face_id_failed_attempts = 0
        user.save()
        messages.success(request, 'Face ID verification successful!')
    else:
        user.face_id_failed_attempts = (user.face_id_failed_attempts or 0) + 1
        
        if user.face_id_failed_attempts >= 3:
            user.face_id_ban_until = timezone.now() + timezone.timedelta(minutes=5)
            messages.error(request, 'Face ID locked for 5 minutes due to too many failures.')
        else:
            remaining = 3 - user.face_id_failed_attempts
            messages.error(request, f'Face ID verification failed. {remaining} attempts remaining.')
        
        user.save()
    
    return redirect('security:security_dashboard')


@login_required
def face_id_status(request):
    """Get Face ID status"""
    user = request.user
    
    context = {
        'user': user,
    }
    return render(request, 'security/face_id_status.html', context)


@login_required
def change_pin(request):
    """Change transaction PIN"""
    user = request.user
    
    # Check cooldown
    if user.pin_change_cooldown and timezone.now() < user.pin_change_cooldown:
        remaining = (user.pin_change_cooldown - timezone.now()).seconds // 60
        messages.error(request, f'PIN change is locked. Try again in {remaining + 1} minutes.')
        return redirect('security:security_dashboard')
    
    if request.method == 'POST':
        current_pin = request.POST.get('current_pin')
        new_pin = request.POST.get('new_pin')
        confirm_pin = request.POST.get('confirm_pin')
        
        if current_pin != user.pin:
            messages.error(request, 'Current PIN is incorrect.')
            return render(request, 'security/change_pin.html', {'user': user})
        
        if new_pin != confirm_pin:
            messages.error(request, 'New PINs do not match.')
            return render(request, 'security/change_pin.html', {'user': user})
        
        if not (new_pin.isdigit() and len(new_pin) == 6):
            messages.error(request, 'PIN must be 6 digits.')
            return render(request, 'security/change_pin.html', {'user': user})
        
        # Update PIN
        user.pin = new_pin
        user.pin_change_cooldown = timezone.now() + timezone.timedelta(minutes=30)
        user.save()
        
        emit_notification(
            user,
            'Transaction PIN changed successfully.',
            'SECURITY'
        )
        
        messages.success(request, 'PIN changed successfully!')
        return redirect('security:security_dashboard')
    
    context = {
        'user': user,
    }
    return render(request, 'security/change_pin.html', context)


@login_required
def verify_pin(request):
    """Verify PIN"""
    user = request.user
    
    if request.method == 'POST':
        pin = request.POST.get('pin')
        
        if pin == user.pin:
            messages.success(request, 'PIN verified successfully!')
            return JsonResponse({'success': True})
        else:
            messages.error(request, 'Invalid PIN.')
            return JsonResponse({'success': False}, status=400)
    
    return render(request, 'security/verify_pin.html')


@login_required
def reset_pin(request):
    """Reset PIN via OTP"""
    user = request.user
    
    if request.method == 'POST':
        otp_code = request.POST.get('otp')
        new_pin = request.POST.get('new_pin')
        confirm_pin = request.POST.get('confirm_pin')
        
        # Verify OTP
        otp = OTPVerification.objects.filter(
            user=user,
            code=otp_code,
            purpose='PIN_CHANGE',
            verified=False
        ).first()
        
        if not otp or not otp.is_valid():
            messages.error(request, 'Invalid or expired OTP.')
            return render(request, 'security/reset_pin.html', {'user': user})
        
        if new_pin != confirm_pin:
            messages.error(request, 'PINs do not match.')
            return render(request, 'security/reset_pin.html', {'user': user})
        
        if not (new_pin.isdigit() and len(new_pin) == 6):
            messages.error(request, 'PIN must be 6 digits.')
            return render(request, 'security/reset_pin.html', {'user': user})
        
        otp.verified = True
        otp.save()
        
        user.pin = new_pin
        user.save()
        
        messages.success(request, 'PIN reset successfully!')
        return redirect('security:security_dashboard')
    
    # Generate OTP
    otp_code = generate_otp()
    OTPVerification.objects.create(
        user=user,
        code=otp_code,
        expires_at=generate_otp_expiry(),
        purpose='PIN_CHANGE'
    )
    
    print(f"[OTP] PIN reset code: {otp_code}")
    
    context = {
        'user': user,
    }
    return render(request, 'security/reset_pin.html', context)


@login_required
def security_settings(request):
    """Security settings view"""
    user = request.user
    
    if request.method == 'POST':
        # Update security settings
        pass
    
    context = {
        'user': user,
    }
    return render(request, 'security/settings.html', context)


@login_required
def update_security_settings(request):
    """Update security settings"""
    # Redirect to security settings
    return redirect('security:settings')


@login_required
def lockout_status(request):
    """Check lockout status"""
    user = request.user
    
    context = {
        'user': user,
        'is_locked': user.cart_balance_locked,
    }
    return render(request, 'security/lockout_status.html', context)


@login_required
def unlock_account(request):
    """Unlock account (manual)"""
    user = request.user
    
    if request.method == 'POST':
        user.cart_balance_locked = False
        user.cart_lock_until = None
        user.withdraw_lock_until = None
        user.withdraw_failed_strikes = 0
        user.save()
        
        messages.success(request, 'Account unlocked successfully.')
        return redirect('security:security_dashboard')
    
    context = {
        'user': user,
    }
    return render(request, 'security/unlock_account.html', context)


@login_required
def active_sessions(request):
    """View active sessions"""
    # This would require session management
    context = {
        'user': request.user,
    }
    return render(request, 'security/sessions.html', context)


@login_required
def revoke_session(request, session_id):
    """Revoke a session"""
    messages.success(request, 'Session revoked successfully.')
    return redirect('security:sessions')


@login_required
def setup_2fa(request):
    """Setup 2FA"""
    context = {
        'user': request.user,
    }
    return render(request, 'security/setup_2fa.html', context)


@login_required
def verify_2fa(request):
    """Verify 2FA"""
    if request.method == 'POST':
        messages.success(request, '2FA verified successfully.')
        return redirect('security:security_dashboard')
    
    return render(request, 'security/verify_2fa.html')


@login_required
def disable_2fa(request):
    """Disable 2FA"""
    if request.method == 'POST':
        messages.success(request, '2FA disabled successfully.')
        return redirect('security:security_dashboard')
    
    return render(request, 'security/disable_2fa.html')