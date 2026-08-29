import re
import hashlib
import random
import math
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth.hashers import make_password
from django.db import models


# Add to the imports at the top
from decimal import Decimal

# Add the escrow fee functions (or import from paystack_utils)
from .paystack_utils import (
    calculate_escrow_fees,
    calculate_deal_escrow_fees,
    format_escrow_breakdown,
    initialize_paystack_payment,
    verify_paystack_payment,
    process_refund,
    get_transaction_status
)

# Export these functions so they're available to other modules
__all__ = [
    'calculate_escrow_fees',
    'calculate_deal_escrow_fees',
    'format_escrow_breakdown',
    'initialize_paystack_payment',
    'verify_paystack_payment',
    'process_refund',
    'get_transaction_status',
    'emit_notification',
    'get_scrolling_mvp_ticker',
    # ... other exports
]

# ============================================================================
# AUTHENTICATION UTILITIES
# ============================================================================

def validate_password_strength(password):
    """
    Validate password strength:
    - Less than 8 characters
    - Must have uppercase letter
    - Must have special symbol
    """
    errors = []
    
    if len(password) >= 8:
        errors.append("Password must be LESS than 8 characters")
    
    if not any(char.isupper() for char in password):
        errors.append("Password must contain an UPPERCASE letter")
    
    if not any(not char.isalnum() for char in password):
        errors.append("Password must contain a special symbol")
    
    if errors:
        return False, errors
    
    return True, []


def hash_password(password):
    """Hash password using SHA256"""
    return hashlib.sha256(password.encode()).hexdigest()


def generate_otp():
    """Generate a 6-digit OTP"""
    return str(random.randint(100000, 999999))


def generate_otp_expiry():
    """Generate OTP expiry time (5 minutes from now)"""
    return timezone.now() + timedelta(minutes=5)


def validate_email(email):
    """Basic email validation"""
    if not email or '@' not in email:
        return False
    return True


# ============================================================================
# NOTIFICATION UTILITIES
# ============================================================================

def emit_notification(user, message, notification_type='INFO', source_user=None, listing=None, deal=None):
    """
    Unified Metaverse Signal Dispatcher.
    Creates and emits notifications to the user.
    """
    # Import here to avoid circular imports
    from social.models import Notification
    
    # Create notification
    Notification.objects.create(
        user=user,
        type=notification_type,
        message=message,
        source_user=source_user,
        listing=listing,
        deal=deal
    )
    
    # Also print to console for development
    print(f"\n[📢 {notification_type}] {message}")


# ============================================================================
# REPUTATION UTILITIES
# ============================================================================

def initialize_mode_epoch_timer(user):
    """Initialize reputation epoch tracking"""
    from user_profiles.models import ReputationEpoch
    
    epoch, created = ReputationEpoch.objects.get_or_create(user=user)
    if created:
        epoch.starting_rating = user.trust_rating / 20 if user.trust_rating else 5.0
        epoch.starting_integrity = user.percentage_successful or 100.0
        epoch.save()
    
    emit_notification(
        user,
        f"Your security epoch for [{user.current_mode} Mode] is now active. "
        "The spatial grid runs on a 180-day cycle.",
        'SYSTEM'
    )


def get_penalty_key(user):
    """Get penalty key based on user mode"""
    mode = user.current_mode.lower() if user.current_mode else 'buyer'
    if mode == 'hybrid':
        return 'hybrid_irrational'
    return f"{mode}_irrational"


def update_reputation_ledger(buyer, seller, outcome_type):
    """Update user reputation based on outcome"""
    mapping = {
        'success': {'rating': 0.05, 'integrity': 0.5},
        'buyer_irrational': {'rating': -0.1, 'integrity': -1.0},
        'seller_irrational': {'rating': -0.05, 'integrity': -1.0},
        'hybrid_irrational': {'rating': -0.05, 'integrity': -2.0}
    }
    
    impact = mapping.get(outcome_type, {'rating': 0.0, 'integrity': 0.0})
    rating_change = impact['rating']
    integrity_change = impact['integrity']
    
    users_to_update = []
    
    if outcome_type == 'success':
        if buyer:
            users_to_update.append(buyer)
        if seller:
            users_to_update.append(seller)
    else:
        offender = seller if buyer is None else buyer
        if offender:
            users_to_update.append(offender)
    
    for user in users_to_update:
        if not user:
            continue
        
        old_rating = user.trust_rating or 95.0
        new_rating = max(50.0, min(100.0, old_rating + rating_change * 20))
        user.trust_rating = round(new_rating, 1)
        
        old_integrity = user.percentage_successful or 100.0
        new_integrity = max(0.0, min(100.0, old_integrity + integrity_change))
        user.percentage_successful = round(new_integrity, 1)
        
        if rating_change < 0:
            user.strikes = (user.strikes or 0) + 1
            if user.strikes >= 2:
                user.restricted = True
                emit_notification(
                    user,
                    f"🚨 WARNING: Your account has received {user.strikes} strikes.",
                    'PENALTY'
                )
            if user.strikes >= 3:
                user.banned = True
                user.is_active = False
                emit_notification(
                    user,
                    "🚫 PERMANENT NIN LIFE BAN: 3-strike policy violated.",
                    'PENALTY'
                )
        
        user.save()


# ============================================================================
# CONTENT SAFETY UTILITIES
# ============================================================================

def is_content_safe(text):
    """Check if content contains forbidden terms"""
    forbidden = ["abuse", "abusive", "sex", "crime", "illegal", "immoral", "kill", "hate", "scam", "fraud", "porn", "nsfw"]
    if not text:
        return True
    text_lower = text.lower().strip()
    return not any(word in text_lower for word in forbidden)


def parse_and_clean_hashtags(raw_input):
    """Extract and clean hashtags from input"""
    if not raw_input:
        return []
    words = raw_input.replace(',', ' ').split()
    cleaned = []
    for word in words:
        clean = re.sub(r'[^a-zA-Z0-9]', '', word)
        if clean:
            cleaned.append(f"#{clean.lower()}")
    return cleaned


# ============================================================================
# TRADING HOURS UTILITIES
# ============================================================================

def check_trading_hours():
    """Check if trading is allowed (8 AM - 6 PM)"""
    now = timezone.now()
    hour = now.hour
    return 8 <= hour < 18


def get_calculated_hours_to_open():
    """Get hours until trading opens"""
    now = timezone.now()
    hour = now.hour
    if hour >= 18:
        return (24 - hour) + 8
    return 8 - hour


# ============================================================================
# SECURITY UTILITIES
# ============================================================================

def verify_secure_pin(user, pin_input):
    """Verify user's transaction PIN"""
    return pin_input == user.pin


def check_lock_active(user, lock_key):
    """Check if a security lock is active"""
    lock_time = getattr(user, lock_key, None)
    if lock_time:
        if timezone.now() < lock_time:
            return True, lock_time
    return False, None


def get_remaining_lock_time(user, lock_field='withdraw_lock_until'):
    """Get remaining lock time in seconds"""
    lock_time = getattr(user, lock_field, None)
    if lock_time:
        remaining = (lock_time - timezone.now()).total_seconds()
        if remaining > 0:
            return int(remaining)
    return 0


def format_lock_time(seconds):
    """Format lock time into readable format"""
    if seconds <= 0:
        return "0 minutes"
    
    minutes = seconds // 60
    hours = minutes // 60
    
    if hours > 0:
        return f"{hours} hour(s) and {minutes % 60} minute(s)"
    return f"{minutes} minute(s)"


# ============================================================================
# SPATIAL & LOCATION UTILITIES
# ============================================================================

def get_scrolling_mvp_ticker(user, radius=50.0):
    """Generate scrolling MVP ticker"""
    from marketplace.models import Listing
    from user_profiles.models import UserProfile
    
    # Get user coordinates
    profile = UserProfile.objects.filter(user=user).first()
    ux = profile.default_latitude if profile else 6.5244
    uy = profile.default_longitude if profile else 3.3792
    
    # Get all listings
    listings = Listing.objects.filter(available_now=True)
    
    scored_nodes = []
    for item in listings:
        ix = item.x or 6.5244
        iy = item.y or 3.3792
        
        # Calculate distance
        dist = math.sqrt((ix - ux)**2 + (iy - uy)**2) * 100
        
        if dist <= radius:
            rating = item.seller_rating or 4.0
            trust = item.seller_integrity or 90.0
            
            # Use seller's actual rating if available
            if item.seller:
                rating = max(rating, item.seller.trust_rating / 20 or 4.0)
                trust = max(trust, item.seller.percentage_successful or 90.0)
            
            scored_nodes.append({
                'name': item.seller_name or item.seller.username if item.seller else 'Merchant',
                'rating': rating,
                'trust': trust,
                'distance': dist,
                'title': item.title
            })
    
    ranked_nodes = sorted(scored_nodes, key=lambda k: (k['rating'], k['trust']), reverse=True)
    
    # Build ticker
    ticker_elements = []
    medals = {1: "🥇 1st MVP", 2: "🥈 2nd MVP", 3: "🥉 3rd MVP"}
    
    for rank in range(1, 4):
        if rank <= len(ranked_nodes):
            node = ranked_nodes[rank - 1]
            medal_label = medals[rank]
            ticker_elements.append(
                f"{medal_label}: {node['name']} ({node['rating']:.2f}⭐ | {node['trust']:.1f}% Trust - {node['distance']:.1f}km)"
            )
    
    if ticker_elements:
        marquee_content = "  * ".join(ticker_elements)
        return f" [PROXIMITY LIMIT: {radius}km TOP MVPs]  >>  {marquee_content}  >>  "
    else:
        return f"[GRID SCANNER] No active merchant nodes found within {radius}km."


# ============================================================================
# FACE ID UTILITIES
# ============================================================================

def verify_face_id_biometric(user_dict):
    """Simulated face ID verification"""
    from django.contrib.auth import get_user_model
    User = get_user_model()
    
    print(f"\n[BIOMETRIC PORTAL] Align face with terminal scanner...")
    
    # Simulated Face ID Decision
    scan_success = random.choice([True, True, True, False])  # 75% Success simulation
    
    if scan_success:
        print("[✓] BIOMETRIC MATCH: Identity verified successfully!")
        return True
    else:
        # Increment failed attempts
        user_dict.face_id_failed_attempts = (user_dict.face_id_failed_attempts or 0) + 1
        
        if user_dict.face_id_failed_attempts >= 3:
            user_dict.face_id_ban_until = timezone.now() + timedelta(minutes=5)
            print("[🚨 MAXIMUM ATTEMPTS EXCEEDED] Face ID locked for 5 minutes.")
        
        user_dict.save()
        print("[❌ EYE MATCH FAILURE] Biometrics rejected.")
        return False


def run_secure_auth_challenge(user_dict, operation_name="Transaction"):
    """Consolidated authentication challenge supporting PIN or Face ID"""
    # Ensure PIN is configured
    ensure_secure_pin_configured(user_dict)
    
    # Check if user has active lockout
    is_locked, secs_left = check_lock_active(user_dict, 'withdraw_lock_until')
    if is_locked:
        hrs = secs_left // 3600
        mins = (secs_left % 3600) // 60
        print(f"[❌ SYSTEM ACCESS BLOCKED] Security Protocol Active!")
        print(f"Failed withdrawal lock active. Remaining: {hrs:02d}h {mins:02d}m.")
        return False

    user_dict.withdraw_failed_strikes = getattr(user_dict, 'withdraw_failed_strikes', 0)
    
    print(f"\n--- SECURE CHALLENGE: {operation_name.upper()} ---")
    print("Choose verification vector:")
    print(" [1] 6-Digit Secure Transaction PIN")
    print(" [2] Terminal Facial ID Biometrics")
    auth_vector = input("Select channel: ").strip()

    if auth_vector == "2":
        if verify_face_id_biometric(user_dict):
            user_dict.withdraw_failed_strikes = 0
            user_dict.save()
            return True
        else:
            user_dict.withdraw_failed_strikes += 1
            user_dict.save()

    else:
        user_pin = user_dict.pin or "000000"
        pin_try = input("Enter 6-digit transaction PIN to confirm: ").strip()
        
        if pin_try == user_pin:
            user_dict.withdraw_failed_strikes = 0
            user_dict.save()
            return True
        else:
            user_dict.withdraw_failed_strikes += 1
            user_dict.save()
            print(f"[!] INVALID PIN: Access declined. Strike: {user_dict.withdraw_failed_strikes}/3")

    # Check if threshold reached
    if user_dict.withdraw_failed_strikes >= 3:
        lock_duration = 7200  # 2 Hours in seconds
        user_dict.withdraw_lock_until = timezone.now() + timedelta(seconds=lock_duration)
        user_dict.withdraw_failed_strikes = 0
        user_dict.save()
        
        emit_notification(
            user_dict,
            f"Account locked for 2 hours due to 3 consecutive authorization failures.",
            'ALERT'
        )
        
        print("[❌ SECURITY PROTOCOL TRIGGERED]")
        print("Profile Balance & Cart Balance locked down for 2 hours!")
        return False

    return False


def ensure_secure_pin_configured(user_dict):
    """Ensure user has a PIN configured"""
    if hasattr(user_dict, 'pin') and user_dict.pin and user_dict.pin != "000000":
        return True
    
    print("\n[🔒 SECURITY ENROLLMENT REQUIRED] A 6-digit PIN must be configured!")
    
    while True:
        new_pin = input("Create your new 6-digit transaction PIN: ").strip()
        if not (new_pin.isdigit() and len(new_pin) == 6):
            print("[!] Error: PIN must be exactly 6 numeric digits.")
            continue
            
        confirm_pin = input("Re-enter/Confirm your 6-digit PIN: ").strip()
        if new_pin != confirm_pin:
            print("[!] Error: PIN mismatch!")
            continue
            
        user_dict.pin = new_pin
        user_dict.save()
        break
    
    # Mandatory Face ID backup enrollment
    verify_face_id_biometric(user_dict)
    
    emit_notification(
        user_dict,
        "Secure profile mapping: PIN and Biometrics successfully initialized.",
        'SECURITY'
    )
    print("[✓] SECURITY PROTOCOL INITIALIZED!")
    return True


# ============================================================================
# SESSION UTILITIES
# ============================================================================

def is_account_locked(user, lock_field='withdraw_lock_until'):
    """Check if user account is locked"""
    lock_time = getattr(user, lock_field, None)
    if lock_time and timezone.now() < lock_time:
        return True, lock_time
    return False, None