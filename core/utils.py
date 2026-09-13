# core/utils.py
import re
import hashlib
import random
import math
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth.hashers import make_password, check_password as dj_check_password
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
    'validate_password_strength',
    'hash_password',
    'generate_otp',
    'generate_otp_expiry',
    'validate_email',
    'is_content_safe',
    'parse_and_clean_hashtags',
    'check_trading_hours',
    'get_calculated_hours_to_open',
    'verify_secure_pin',
    'hash_pin',
    'check_pin',
    'check_lock_active',
    'get_remaining_lock_time',
    'format_lock_time',
    'is_account_locked',
    'update_reputation_ledger',
    'get_penalty_key',
    'initialize_mode_epoch_timer',
    'run_secure_auth_challenge',
    'ensure_secure_pin_configured',
    'verify_face_id_biometric',
]


# ============================================================================
# AUTHENTICATION UTILITIES
# ============================================================================

def validate_password_strength(password):
    """
    Validate password strength:
    - AT LEAST 8 characters
    - Must have at least one uppercase letter
    - Must have at least one lowercase letter
    - Must have at least one digit
    - Must have at least one special symbol
    """
    errors = []

    if not password:
        return False, ["Password is required"]

    if len(password) < 8:
        errors.append("Password must be at least 8 characters long")

    if not any(char.isupper() for char in password):
        errors.append("Password must contain an UPPERCASE letter")

    if not any(char.islower() for char in password):
        errors.append("Password must contain a lowercase letter")

    if not any(char.isdigit() for char in password):
        errors.append("Password must contain a number")

    if not any(not char.isalnum() for char in password):
        errors.append("Password must contain a special symbol")

    if errors:
        return False, errors

    return True, []


def hash_password(password):
    """Hash password using SHA256 (legacy helper - prefer Django's make_password)"""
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
    # Simple regex fallback
    pattern = r'^[^@\s]+@[^@\s]+\.[^@\s]+$'
    return bool(re.match(pattern, email))


# ============================================================================
# PIN HASHING (never store PINs in plaintext)
# ============================================================================

def hash_pin(pin):
    """Hash a 6-digit PIN using Django's password hasher."""
    return make_password(str(pin))


def check_pin(user, pin_input):
    """Verify a PIN against the user's stored hash. Falls back to plaintext compare for legacy users."""
    if not pin_input:
        return False
    stored = getattr(user, 'pin', None)
    if not stored:
        return False
    # If it looks like a Django hash (starts with algo$), use check_password
    if stored.startswith(('pbkdf2_', 'argon2', 'bcrypt', 'scrypt')):
        return dj_check_password(str(pin_input), stored)
    # Legacy plaintext compare (for existing users). Also upgrade them transparently.
    if stored == str(pin_input):
        try:
            user.pin = hash_pin(pin_input)
            user.save(update_fields=['pin'])
        except Exception:
            pass
        return True
    return False


def verify_secure_pin(user, pin_input):
    """Verify user's transaction PIN (hashed)."""
    return check_pin(user, pin_input)


# ============================================================================
# NOTIFICATION UTILITIES
# ============================================================================

def emit_notification(user, message, notification_type='INFO', source_user=None, listing=None, deal=None):
    """
    Unified Metaverse Signal Dispatcher.
    Creates and emits notifications to the user.
    """
    from social.models import Notification

    Notification.objects.create(
        user=user,
        type=notification_type,
        message=message,
        source_user=source_user,
        listing=listing,
        deal=deal
    )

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
    mode = user.current_mode.lower() if user.current_mode else 'buyer'
    if mode not in ('buyer', 'seller'):
        mode = 'buyer'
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
    from user_profiles.models import Profile

    profile = Profile.objects.filter(user=user).first()
    ux = profile.default_latitude if profile else 6.5244
    uy = profile.default_longitude if profile else 3.3792

    listings = Listing.objects.filter(available_now=True)

    scored_nodes = []
    for item in listings:
        ix = item.x or 6.5244
        iy = item.y or 3.3792

        dist = math.sqrt((ix - ux) ** 2 + (iy - uy) ** 2) * 100

        if dist <= radius:
            rating = item.seller_rating or 4.0
            trust = item.seller_integrity or 90.0

            if item.seller:
                rating = max(rating, (item.seller.trust_rating or 95.0) / 20)
                trust = max(trust, item.seller.percentage_successful or 90.0)

            scored_nodes.append({
                'name': item.seller.username if item.seller else 'Merchant',
                'rating': rating,
                'trust': trust,
                'distance': dist,
                'title': item.title
            })

    ranked_nodes = sorted(scored_nodes, key=lambda k: (k['rating'], k['trust']), reverse=True)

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
# FACE ID UTILITIES (simulated - replace with real biometrics later)
# ============================================================================

def verify_face_id_biometric(user, success=None):
    """
    Simulated Face ID verification.

    In production, this should receive a biometric token/signature from the client
    and verify it against a trusted provider. For now we accept an optional
    `success` bool so the caller (view) can decide, otherwise simulate.
    """
    if success is None:
        success = random.choice([True, True, True, False])

    if success:
        user.face_id_failed_attempts = 0
        user.save(update_fields=['face_id_failed_attempts'])
        print("[✓] BIOMETRIC MATCH: Identity verified successfully!")
        return True

    user.face_id_failed_attempts = (user.face_id_failed_attempts or 0) + 1
    if user.face_id_failed_attempts >= 3:
        user.face_id_ban_until = timezone.now() + timedelta(minutes=5)
        print("[🚨 MAXIMUM ATTEMPTS EXCEEDED] Face ID locked for 5 minutes.")
    user.save(update_fields=['face_id_failed_attempts', 'face_id_ban_until'])
    print("[❌ EYE MATCH FAILURE] Biometrics rejected.")
    return False


# ============================================================================
# SECURE AUTH CHALLENGE (JSON-based - no more input())
# ============================================================================

def ensure_secure_pin_configured(user):
    """
    Returns True if the user already has a PIN, False otherwise.
    No longer prompts on the server. The frontend is responsible for
    collecting and POSTing a new PIN if this returns False.
    """
    pin = getattr(user, 'pin', None)
    if pin and pin not in ('000000', ''):
        return True
    return False


def run_secure_auth_challenge(user, operation_name="Transaction", pin_input=None, use_face_id=False, face_id_success=None):
    """
    Verify a user's identity for a sensitive operation.

    This is now a *pure* server-side function - no input() / print() blocking.
    The view is responsible for collecting `pin_input` (or `use_face_id`) from
    the request JSON and passing it in.

    Returns:
        (success: bool, message: str, lock_seconds: int)
    """
    # 1. Ensure a PIN exists
    if not ensure_secure_pin_configured(user):
        return False, "No transaction PIN configured. Please set one in Security settings.", 0

    # 2. Check for active lockout
    is_locked, lock_time = check_lock_active(user, 'withdraw_lock_until')
    if is_locked:
        remaining = get_remaining_lock_time(user, 'withdraw_lock_until')
        return False, f"Account locked. Try again in {format_lock_time(remaining)}.", remaining

    # 3. Face ID path
    if use_face_id:
        if verify_face_id_biometric(user, success=face_id_success):
            user.withdraw_failed_strikes = 0
            user.save(update_fields=['withdraw_failed_strikes'])
            return True, "Face ID verified.", 0
        user.withdraw_failed_strikes = (user.withdraw_failed_strikes or 0) + 1
        user.save(update_fields=['withdraw_failed_strikes'])
        return _handle_failed_strike(user)

    # 4. PIN path
    if pin_input is None:
        return False, "PIN required.", 0

    if check_pin(user, pin_input):
        user.withdraw_failed_strikes = 0
        user.save(update_fields=['withdraw_failed_strikes'])
        return True, "PIN verified.", 0

    user.withdraw_failed_strikes = (user.withdraw_failed_strikes or 0) + 1
    user.save(update_fields=['withdraw_failed_strikes'])
    return _handle_failed_strike(user)


def _handle_failed_strike(user):
    """Increment strike count, lock account after 3 failures."""
    strikes = user.withdraw_failed_strikes or 0

    if strikes >= 3:
        lock_duration = 7200  # 2 hours
        user.withdraw_lock_until = timezone.now() + timedelta(seconds=lock_duration)
        user.withdraw_failed_strikes = 0
        user.save(update_fields=['withdraw_lock_until', 'withdraw_failed_strikes'])

        emit_notification(
            user,
            "Account locked for 2 hours due to 3 consecutive authorization failures.",
            'ALERT'
        )
        return False, "3 consecutive failures. Account locked for 2 hours.", lock_duration

    remaining = 3 - strikes
    return False, f"Invalid credentials. {remaining} attempt(s) remaining.", 0


# ============================================================================
# SESSION UTILITIES
# ============================================================================

def is_account_locked(user, lock_field='withdraw_lock_until'):
    """Check if user account is locked"""
    lock_time = getattr(user, lock_field, None)
    if lock_time and timezone.now() < lock_time:
        return True, lock_time
    return False, None