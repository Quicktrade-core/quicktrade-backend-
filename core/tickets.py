# core/tickets.py
"""
Ticket engine for QuickTrade.

Ticket states:
  ACTIVE  — issued, holds signed payload, not yet scanned
  USED    — scanned by an authorized usher, locked forever
  EXPIRED — event ended before scan

Payload:
  Signed (not encrypted) using Django's signing library.
  Format: base64(signed_json) — tamper-proof, verify on scan.
"""

import json
import logging
from datetime import timedelta

from django.core import signing
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

# Signing salt — CHANGE THIS once and never again (invalidates old tickets)
TICKET_SIGNING_SALT = "quicktrade.ticket.v1"

# How long after creation the payload is valid (None = never expires here;
# ticket status is the source of truth)
TICKET_PAYLOAD_MAX_AGE = None


# ============================================================================
# PAYLOAD
# ============================================================================

def generate_ticket_payload(ticket_id: str, event_id: str, tier_badge: str = "") -> str:
    """
    Produce a signed payload string for a ticket. This string is what the
    frontend renders as a QR code.

    Anyone scanning the QR sees a base64 blob. Tampering invalidates it.
    """
    data = {
        "ticket_id": str(ticket_id),
        "event_id": str(event_id),
        "tier_badge": tier_badge or "",
        "iat": timezone.now().isoformat(),
    }
    return signing.dumps(data, salt=TICKET_SIGNING_SALT, compress=True)


def verify_ticket_payload(payload_str: str) -> dict:
    """
    Verify a payload returned by a scanner. Raises signing.BadSignature if
    tampered or expired.
    """
    return signing.loads(
        payload_str,
        salt=TICKET_SIGNING_SALT,
        max_age=TICKET_PAYLOAD_MAX_AGE,
    )


# ============================================================================
# GENERATION (fires on payment success)
# ============================================================================

def activate_tickets_for_deal(deal):
    """
    Called after a payment confirms for a ticket listing.

    Creates one ACTIVE Ticket per quantity purchased.
    Returns list of created Ticket instances.

    Idempotent: if tickets already exist for this deal, returns them
    without creating duplicates.
    """
    from transactions.models import Ticket

    if not deal.listing or getattr(deal.listing, "type", "product") != "ticket":
        return []

    existing = Ticket.objects.filter(order_deal=deal)
    if existing.exists():
        return list(existing)

    quantity = max(1, int(deal.quantity or 1))
    tier_badge = getattr(deal.listing, "tier_badge", "") or ""

    created = []
    with transaction.atomic():
        for _ in range(quantity):
            ticket = Ticket.objects.create(
                listing=deal.listing,
                buyer=deal.buyer,
                order_deal=deal,
                tier_badge=tier_badge,
                status="ACTIVE",
            )
            # Generate payload now that we have the ticket id
            ticket.payload = generate_ticket_payload(
                ticket_id=ticket.id,
                event_id=deal.listing.id,
                tier_badge=tier_badge,
            )
            ticket.save(update_fields=["payload"])
            created.append(ticket)

        # Increment listing's tickets_sold counter
        listing = deal.listing
        listing.tickets_sold = (listing.tickets_sold or 0) + quantity

        # Auto-mark sold out if capacity reached
        if listing.ticket_capacity and listing.tickets_sold >= listing.ticket_capacity:
            listing.is_sold_out = True
            listing.available_now = False

        listing.save(update_fields=["tickets_sold", "is_sold_out", "available_now"])

    logger.info(f"[TICKETS] Activated {len(created)} tickets for deal {deal.id}")
    return created


# ============================================================================
# SCAN / REDEEM — ATOMIC
# ============================================================================

class RedeemError(Exception):
    """Raised on redeem failures. Carries an HTTP status code and reason."""
    def __init__(self, message, code=400, http_status=400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status


def redeem_ticket(payload_str: str, scanner_user):
    """
    Validate a scanned payload and flip the ticket to USED.

    Atomic: uses select_for_update() so two simultaneous scans of the same
    ticket cannot both succeed. The loser gets a 409 Conflict.

    Raises RedeemError with .http_status for the view to translate.
    """
    from transactions.models import Ticket
    from marketplace.models import Listing

    # 1. Verify signature — rejects tampered payloads immediately
    try:
        data = verify_ticket_payload(payload_str)
    except signing.SignatureExpired:
        raise RedeemError("Ticket payload has expired.", code="PAYLOAD_EXPIRED", http_status=400)
    except signing.BadSignature:
        raise RedeemError("Invalid or forged ticket payload.", code="BAD_SIGNATURE", http_status=400)

    ticket_id = data.get("ticket_id")
    if not ticket_id:
        raise RedeemError("Payload missing ticket_id.", code="MISSING_ID", http_status=400)

    # 2. Atomic lock + flip
    with transaction.atomic():
        try:
            ticket = (
                Ticket.objects
                .select_for_update(nowait=False)
                .select_related("listing", "listing__seller")
                .get(id=ticket_id)
            )
        except Ticket.DoesNotExist:
            raise RedeemError("Ticket not found.", code="NOT_FOUND", http_status=404)

        # 3. Event must still be live
        listing = ticket.listing
        now = timezone.now()
        if listing.event_end_time and now > listing.event_end_time:
            # Auto-expire if the cron hasn't caught it yet
            if ticket.status == "ACTIVE":
                ticket.status = "EXPIRED"
                ticket.save(update_fields=["status"])
            raise RedeemError("Event has ended. Ticket expired.", code="EVENT_ENDED", http_status=410)

        # 4. Scanner authorization — must be the host or in authorized_scanners
        is_host = listing.seller_id == scanner_user.id
        authorized = scanner_user.id in (listing.authorized_scanners or [])
        if not (is_host or authorized):
            raise RedeemError(
                "You are not an authorized scanner for this event.",
                code="NOT_AUTHORIZED",
                http_status=403,
            )

        # 5. State check
        if ticket.status == "USED":
            raise RedeemError(
                f"Ticket already used at {ticket.scanned_at.isoformat()}.",
                code="ALREADY_USED",
                http_status=409,
            )
        if ticket.status == "EXPIRED":
            raise RedeemError("Ticket expired.", code="EXPIRED", http_status=410)
        if ticket.status != "ACTIVE":
            raise RedeemError(
                f"Ticket cannot be redeemed (status: {ticket.status}).",
                code="INVALID_STATE",
                http_status=400,
            )

        # 6. Flip atomically
        ticket.status = "USED"
        ticket.scanned_by = scanner_user
        ticket.scanned_at = now
        ticket.save(update_fields=["status", "scanned_by", "scanned_at"])

    logger.info(f"[TICKETS] Ticket {ticket.id} redeemed by {scanner_user.id}")
    return ticket


# ============================================================================
# EXPIRY (cron)
# ============================================================================

def expire_tickets_for_listing(listing):
    """Flip all ACTIVE tickets for a listing to EXPIRED."""
    from transactions.models import Ticket
    count = Ticket.objects.filter(
        listing=listing, status="ACTIVE"
    ).update(status="EXPIRED")
    return count


def expire_all_due_tickets():
    """
    Sweep every listing whose event_end_time has passed and expire any
    still-ACTIVE tickets.
    Returns total count flipped.
    """
    from transactions.models import Ticket
    from marketplace.models import Listing

    now = timezone.now()
    due_listings = Listing.objects.filter(
        type="ticket",
        event_end_time__lt=now,
    )
    total = 0
    for listing in due_listings:
        total += expire_tickets_for_listing(listing)
    return total


# ============================================================================
# TRANSFER
# ============================================================================

class TransferError(Exception):
    def __init__(self, message, code=400, http_status=400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status


def transfer_ticket(ticket_id, from_user, to_user):
    """
    Transfer an ACTIVE ticket from one user to another.
    Only ACTIVE tickets are transferable.
    """
    from transactions.models import Ticket

    with transaction.atomic():
        try:
            ticket = Ticket.objects.select_for_update().get(id=ticket_id)
        except Ticket.DoesNotExist:
            raise TransferError("Ticket not found.", code="NOT_FOUND", http_status=404)

        if ticket.buyer_id != from_user.id:
            raise TransferError("You do not own this ticket.", code="NOT_OWNER", http_status=403)

        if ticket.status != "ACTIVE":
            raise TransferError(
                f"Only unscanned tickets can be transferred (this one is {ticket.status}).",
                code="NOT_ACTIVE",
                http_status=400,
            )

        if to_user.id == from_user.id:
            raise TransferError("Cannot transfer to yourself.", code="SELF", http_status=400)

        ticket.buyer = to_user
        ticket.transferred_from = from_user
        ticket.transferred_at = timezone.now()
        ticket.save(update_fields=["buyer", "transferred_from", "transferred_at"])

    logger.info(f"[TICKETS] Ticket {ticket.id} transferred {from_user.id} → {to_user.id}")
    return ticket