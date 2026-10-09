# transactions/views.py
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.db import transaction as db_transaction
from decimal import Decimal
import time
import os
import random
import math
import json

from .models import Deal, CartItem, TransactionLog, Payment, Ticket
from core.models import User
from core.decorators import api_login_required
from marketplace.models import Listing, VideoListing
from social.models import Notification
from core.utils import (
    emit_notification,
    check_trading_hours,
    get_calculated_hours_to_open,
    update_reputation_ledger,
    get_penalty_key,
    verify_secure_pin,
    check_lock_active,
    get_remaining_lock_time,
    format_lock_time,
    run_secure_auth_challenge,
    ensure_secure_pin_configured,
)
from core.tickets import (
    activate_tickets_for_deal,
    redeem_ticket,
    transfer_ticket,
    RedeemError,
    TransferError,
)
from core.email_utils import send_deal_notification_email, send_payment_receipt_email


# ============================================================================
# CART
# ============================================================================

@csrf_exempt
@api_login_required
def cart_view(request):
    """GET /transactions/cart/"""
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)

    from core.paystack_utils import DELIVERY_FEE

    items = (
        CartItem.objects
        .filter(user=request.user)
        .select_related('listing', 'listing__category', 'listing__seller')
        .order_by('-added_at')
    )

    data = []
    subtotal = Decimal('0.00')
    buyer_fees_total = Decimal('0.00')
    buyer_total = Decimal('0.00')
    has_physical_items = False

    for item in items:
        if not item.listing:
            continue

        base = Decimal(str(item.listing.price))
        buyer_price = Decimal(str(item.listing.buyer_price))
        buyer_fee = Decimal(str(item.listing.buyer_fee))
        seller_payout = Decimal(str(item.listing.seller_payout))

        line_base = base * item.quantity
        line_buyer_fee = buyer_fee * item.quantity
        line_buyer_total = buyer_price * item.quantity

        subtotal += line_base
        buyer_fees_total += line_buyer_fee
        buyer_total += line_buyer_total

        if item.listing.type != 'ticket':
            has_physical_items = True

        data.append({
            'cart_item_id': item.id,
            'quantity': item.quantity,
            'base_price': str(base),
            'buyer_price': str(buyer_price),
            'buyer_fee': str(buyer_fee),
            'seller_payout': str(seller_payout),
            'line_subtotal': str(line_base),
            'line_buyer_total': str(line_buyer_total),
            'listing': {
                'id': item.listing.id,
                'title': item.listing.title,
                'description': item.listing.description,
                'type': item.listing.type,
                'price': str(base),
                'buyer_price': str(buyer_price),
                'image_url': item.listing.image_url,
                'category': {
                    'slug': item.listing.category.slug if item.listing.category else None,
                    'name': item.listing.category.name if item.listing.category else None,
                },
                'seller': {
                    'id': item.listing.seller.id,
                    'name': item.listing.seller.get_full_name() or item.listing.seller.username,
                },
                'available_now': item.listing.available_now,
            },
        })

    # Delivery fee only applies if there's at least one physical item
    delivery = DELIVERY_FEE if (data and has_physical_items) else Decimal('0.00')
    grand_total = buyer_total + delivery

    return JsonResponse({
        'success': True,
        'count': len(data),
        'subtotal': str(subtotal),
        'buyer_fees_total': str(buyer_fees_total),
        'delivery': str(delivery),
        'grand_total': str(grand_total),
        'items': data,
    })


@csrf_exempt
@api_login_required
def cart_count(request):
    items = CartItem.objects.filter(user=request.user)
    return JsonResponse({
        'success': True,
        'data': {
            'distinct_items': items.count(),
            'total_quantity': sum(i.quantity for i in items),
        },
    })


@csrf_exempt
@api_login_required
def add_to_cart(request, listing_id):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    listing = get_object_or_404(Listing, id=listing_id)
    if not listing.available_now:
        return JsonResponse({'success': False, 'error': 'This item is no longer available.'}, status=400)

    qty = 1
    try:
        if request.content_type and 'application/json' in request.content_type:
            body = json.loads(request.body or '{}')
            qty = int(body.get('quantity', 1))
    except Exception:
        qty = 1

    # Tickets cap at 7 per line; products at 99
    max_qty = 7 if listing.type == 'ticket' else 99
    qty = max(1, min(qty, max_qty))

    with db_transaction.atomic():
        item, created = CartItem.objects.get_or_create(
            user=request.user, listing=listing,
            defaults={'quantity': qty},
        )
        if not created:
            item.quantity = min(item.quantity + qty, max_qty)
            item.save(update_fields=['quantity'])

    return JsonResponse({
        'success': True,
        'message': 'Added to cart',
        'data': {'cart_item_id': item.id, 'quantity': item.quantity, 'created': created},
    })


@csrf_exempt
@api_login_required
def update_cart_item(request, item_id):
    if request.method not in ('POST', 'PATCH', 'PUT'):
        return JsonResponse({'success': False, 'error': 'POST/PATCH required'}, status=405)

    item = get_object_or_404(CartItem, id=item_id, user=request.user)

    try:
        if request.content_type and 'application/json' in request.content_type:
            body = json.loads(request.body or '{}')
        else:
            body = request.POST
        qty = int(body.get('quantity', item.quantity))
    except Exception:
        return JsonResponse({'success': False, 'error': 'Invalid quantity'}, status=400)

    if qty <= 0:
        item.delete()
        return JsonResponse({'success': True, 'message': 'Item removed', 'data': {'removed': True}})

    max_qty = 7 if (item.listing and item.listing.type == 'ticket') else 99
    item.quantity = min(qty, max_qty)
    item.save(update_fields=['quantity'])
    return JsonResponse({
        'success': True, 'message': 'Quantity updated',
        'data': {'cart_item_id': item.id, 'quantity': item.quantity},
    })


@csrf_exempt
@api_login_required
def remove_from_cart(request, item_id):
    item = get_object_or_404(CartItem, id=item_id, user=request.user)
    item.delete()
    return JsonResponse({'success': True, 'message': 'Removed from cart'})


@csrf_exempt
@api_login_required
def clear_cart(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)
    CartItem.objects.filter(user=request.user).delete()
    return JsonResponse({'success': True, 'message': 'Cart cleared'})


# ============================================================================
# CART BALANCE
# ============================================================================

@csrf_exempt
@api_login_required
def allocate_funds(request):
    user = request.user
    if request.method == 'POST':
        try:
            amount = float(request.POST.get('amount'))
        except (ValueError, TypeError):
            messages.error(request, 'Invalid amount.')
            return redirect('transactions:cart')

        if amount <= 0:
            messages.error(request, 'Amount must be positive.')
            return redirect('transactions:cart')

        if user.profile_balance < amount:
            messages.error(request, 'Insufficient profile balance.')
            return redirect('transactions:cart')

        if not run_secure_auth_challenge(user, 'Fund Allocation'):
            messages.error(request, 'Authentication failed.')
            return redirect('transactions:cart')

        user.profile_balance -= Decimal(str(amount))
        user.cart_balance += Decimal(str(amount))
        user.save()
        TransactionLog.objects.create(user=user, action='ALLOCATE_FUNDS', amount=amount,
                                       details={'from': 'profile', 'to': 'cart'})
        messages.success(request, f'Allocated ₦{amount:,.2f} to cart.')
    return redirect('transactions:cart')


@csrf_exempt
@api_login_required
def withdraw_funds(request):
    user = request.user
    if request.method == 'POST':
        try:
            amount = float(request.POST.get('amount'))
        except (ValueError, TypeError):
            messages.error(request, 'Invalid amount.')
            return redirect('transactions:cart')

        if amount <= 0 or user.cart_balance < amount:
            messages.error(request, 'Invalid amount or insufficient balance.')
            return redirect('transactions:cart')

        if not run_secure_auth_challenge(user, 'Fund Withdrawal'):
            messages.error(request, 'Authentication failed.')
            return redirect('transactions:cart')

        user.cart_balance -= Decimal(str(amount))
        user.profile_balance += Decimal(str(amount))
        user.save()
        TransactionLog.objects.create(user=user, action='WITHDRAW_FUNDS', amount=amount,
                                       details={'from': 'cart', 'to': 'profile'})
        messages.success(request, f'Withdrew ₦{amount:,.2f} to profile.')
    return redirect('transactions:cart')


# ============================================================================
# DEAL
# ============================================================================

@login_required
def create_deal(request, listing_id):
    listing = get_object_or_404(Listing, id=listing_id)
    user = request.user

    if user.current_mode == 'Seller':
        messages.error(request, 'Sellers cannot create deals.')
        return redirect('marketplace:listing_detail', listing_id=listing.id)

    cart_item, created = CartItem.objects.get_or_create(user=user, listing=listing)
    if created:
        messages.success(request, f'"{listing.title}" added to cart.')
    return redirect('transactions:cart')


@login_required
def deal_detail(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id)
    if deal.buyer != request.user and deal.seller != request.user:
        messages.error(request, 'Not your deal.')
        return redirect('core:dashboard')
    return render(request, 'transactions/deal_detail.html', {
        'deal': deal, 'user': request.user,
        'is_buyer': deal.buyer == request.user,
        'is_seller': deal.seller == request.user,
    })


# ============================================================================
# TICKET ENDPOINTS (buyer-facing)
# ============================================================================

@csrf_exempt
@api_login_required
def tickets_list(request):
    """GET /transactions/tickets/"""
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)

    status_filter = request.GET.get('status')  # ACTIVE | USED | EXPIRED | None (all)
    qs = Ticket.objects.filter(buyer=request.user).select_related(
        'listing', 'listing__seller', 'order_deal'
    )
    if status_filter in ('ACTIVE', 'USED', 'EXPIRED'):
        qs = qs.filter(status=status_filter)

    data = [_ticket_payload(t) for t in qs.order_by('-created_at')]
    return JsonResponse({'success': True, 'count': len(data), 'tickets': data})


@csrf_exempt
@api_login_required
def ticket_detail(request, ticket_id):
    """GET /transactions/tickets/<uuid>/"""
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)

    try:
        ticket = Ticket.objects.select_related(
            'listing', 'listing__seller', 'scanned_by', 'order_deal'
        ).get(id=ticket_id, buyer=request.user)
    except Ticket.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Ticket not found.'}, status=404)

    return JsonResponse({'success': True, 'ticket': _ticket_payload(ticket, include_payload=True)})


@csrf_exempt
@api_login_required
def tickets_count(request):
    """GET /transactions/tickets/count/  — for the badge"""
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)
    count = Ticket.objects.filter(buyer=request.user, status='ACTIVE').count()
    return JsonResponse({'success': True, 'data': {'active_tickets': count}})


@csrf_exempt
@api_login_required
def ticket_transfer(request, ticket_id):
    """POST /transactions/tickets/<uuid>/transfer/   Body: { email }"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    try:
        body = json.loads(request.body or '{}')
    except Exception:
        return JsonResponse({'success': False, 'error': 'Invalid JSON.'}, status=400)

    email = (body.get('email') or '').strip().lower()
    if not email:
        return JsonResponse({'success': False, 'error': 'Recipient email required.'}, status=400)

    try:
        to_user = User.objects.get(email=email)
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'No user with that email.'}, status=404)

    try:
        ticket = transfer_ticket(ticket_id, request.user, to_user)
    except TransferError as e:
        return JsonResponse({'success': False, 'error': e.message, 'code': e.code}, status=e.http_status)

    emit_notification(
        to_user,
        f'{request.user.get_full_name() or request.user.username} transferred a ticket to you: "{ticket.listing.title}".',
        'SYSTEM', source_user=request.user, listing=ticket.listing,
    )

    return JsonResponse({
        'success': True,
        'message': f'Ticket transferred to {to_user.email}.',
        'data': {'ticket_id': str(ticket.id)},
    })


def _ticket_payload(ticket, include_payload=False):
    """Shape returned by ticket list + detail."""
    listing = ticket.listing
    data = {
        'id': str(ticket.id),
        'short_id': ticket.short_id,
        'status': ticket.status,
        'tier_badge': ticket.tier_badge,
        'created_at': ticket.created_at.isoformat(),
        'scanned_at': ticket.scanned_at.isoformat() if ticket.scanned_at else None,
        'event': {
            'listing_id': listing.id,
            'title': listing.title,
            'event_name': listing.event_name or listing.title,
            'event_date': listing.event_date.isoformat() if listing.event_date else None,
            'event_end_time': listing.event_end_time.isoformat() if listing.event_end_time else None,
            'event_venue': listing.event_venue,
            'image_url': listing.image_url,
            'seller_name': listing.seller.get_full_name() or listing.seller.username,
        },
    }
    if include_payload:
        # Only exposed on the detail endpoint — the frontend renders this as a QR
        data['payload'] = ticket.payload
    return data


# ============================================================================
# TICKET — SCANNER ENDPOINT  (DORMANT — seller app will call this)
# ============================================================================

@csrf_exempt
@api_login_required
def ticket_redeem(request, ticket_id):
    """
    DORMANT.
    POST /transactions/tickets/<uuid>/redeem/
    Body: { "payload": "<signed string>" }

    The seller app scans the QR, extracts the payload, and POSTs here.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    try:
        body = json.loads(request.body or '{}')
    except Exception:
        return JsonResponse({'success': False, 'error': 'Invalid JSON.'}, status=400)

    payload = body.get('payload') or ''
    if not payload:
        return JsonResponse({'success': False, 'error': 'payload required.'}, status=400)

    try:
        ticket = redeem_ticket(payload, request.user)
    except RedeemError as e:
        return JsonResponse({'success': False, 'error': e.message, 'code': e.code}, status=e.http_status)

    # Best-effort notify the buyer their ticket was scanned
    try:
        emit_notification(
            ticket.buyer,
            f'Your ticket for "{ticket.listing.title}" was scanned at the gate.',
            'SYSTEM', listing=ticket.listing,
        )
    except Exception:
        pass

    return JsonResponse({
        'success': True,
        'message': 'Ticket redeemed.',
        'data': {
            'ticket_id': str(ticket.id),
            'scanned_at': ticket.scanned_at.isoformat(),
            'scanned_by': ticket.scanned_by_id,
        },
    })


@csrf_exempt
@api_login_required
def ticket_verify_only(request):
    """
    DORMANT.
    POST /transactions/tickets/verify/
    Body: { "payload": "<signed string>" }

    Verifies a payload WITHOUT flipping to USED. Useful for a "preview scan"
    in the seller app. Returns ticket + event summary if valid.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)

    from core.tickets import verify_ticket_payload
    from django.core import signing

    try:
        body = json.loads(request.body or '{}')
    except Exception:
        return JsonResponse({'success': False, 'error': 'Invalid JSON.'}, status=400)

    payload = body.get('payload') or ''
    if not payload:
        return JsonResponse({'success': False, 'error': 'payload required.'}, status=400)

    try:
        data = verify_ticket_payload(payload)
    except signing.BadSignature:
        return JsonResponse({'success': False, 'error': 'Invalid payload.', 'code': 'BAD_SIGNATURE'}, status=400)

    try:
        ticket = Ticket.objects.select_related('listing', 'buyer').get(id=data.get('ticket_id'))
    except (Ticket.DoesNotExist, ValueError):
        return JsonResponse({'success': False, 'error': 'Ticket not found.', 'code': 'NOT_FOUND'}, status=404)

    # Authorization check
    listing = ticket.listing
    if listing.seller_id != request.user.id and request.user.id not in (listing.authorized_scanners or []):
        return JsonResponse({'success': False, 'error': 'Not authorized to scan for this event.', 'code': 'NOT_AUTHORIZED'}, status=403)

    return JsonResponse({
        'success': True,
        'ticket': {
            'id': str(ticket.id),
            'status': ticket.status,
            'tier_badge': ticket.tier_badge,
            'buyer_name': ticket.buyer.get_full_name() or ticket.buyer.username,
            'event_name': listing.event_name or listing.title,
        },
    })


# ============================================================================
# TRANSACTION HISTORY
# ============================================================================

@login_required
def transaction_history(request):
    transactions = TransactionLog.objects.filter(user=request.user).order_by('-created_at')
    return render(request, 'transactions/transaction_history.html', {
        'transactions': transactions, 'user': request.user,
    })


@login_required
def transaction_detail(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id)
    if deal.buyer != request.user and deal.seller != request.user:
        messages.error(request, 'Not your transaction.')
        return redirect('transactions:transaction_history')
    return render(request, 'transactions/transaction_detail.html', {'deal': deal, 'user': request.user})


# ============================================================================
# PAYMENT — INITIATE / VERIFY / WEBHOOK
# ============================================================================

@login_required
def initiate_payment(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user:
        messages.error(request, 'Not the buyer.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    if deal.status not in ['PENDING', 'ACTIVE_NEGOTIATION']:
        messages.error(request, f'Deal already {deal.status}.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    existing = Payment.objects.filter(deal=deal, status__in=['INITIATED', 'SUCCESS']).first()
    if existing and existing.status == 'SUCCESS':
        messages.warning(request, 'Payment already completed.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    from core.paystack_utils import calculate_fees_for_listing, initialize_paystack_payment

    fee_data = calculate_fees_for_listing(deal.listing, quantity=deal.quantity)
    amount_to_pay = fee_data['buyer_pays']

    reference = f"QT-{int(time.time())}-{random.randint(1000, 9999)}"

    result = initialize_paystack_payment(
        email=user.email,
        amount=amount_to_pay,
        reference=reference,
        metadata={
            'deal_id': deal.id,
            'user_id': user.id,
            'type': 'ticket' if deal.is_ticket_deal else 'product',
            'listing_id': deal.listing.id if deal.listing else None,
            'quantity': deal.quantity,
        },
    )

    if result['success']:
        Payment.objects.create(
            deal=deal, user=user, reference=reference,
            amount=amount_to_pay, status='INITIATED',
            buyer_fee=fee_data.get('buyer_fee', 0),
            seller_fee=fee_data.get('seller_fee', 0),
            fee_percentage=fee_data.get('fee_percentage', 0),
            fee_tier=fee_data.get('tier', ''),
        )
        request.session['pending_payment_reference'] = reference
        request.session['pending_deal_id'] = deal.id
        TransactionLog.objects.create(
            user=user, deal=deal, action='PAYMENT_INITIATED',
            amount=amount_to_pay, details={'reference': reference},
        )
        return redirect(result['authorization_url'])

    messages.error(request, f'Payment init failed: {result.get("error")}')
    return redirect('transactions:deal_detail', deal_id=deal.id)


@login_required
def verify_payment(request):
    reference = request.GET.get('reference')
    if not reference:
        messages.error(request, 'No reference.')
        return redirect('core:dashboard')

    payment = get_object_or_404(Payment, reference=reference)

    from core.paystack_utils import verify_paystack_payment
    result = verify_paystack_payment(reference)

    if result['success'] and result['status'] == 'success':
        payment.mark_success(result)
        deal = payment.deal

        deal.payment_made = True
        deal.escrow_locked = True
        deal.status = 'ESCROW_LOCKED'
        deal.save()

        user = payment.user
        # Deduct from cart balance
        user.cart_balance -= Decimal(str(payment.amount))
        user.save()

        TransactionLog.objects.create(
            user=user, deal=deal, action='PAYMENT_SUCCESS',
            amount=payment.amount,
            details={'reference': reference, 'type': deal.listing.type if deal.listing else 'product'},
        )

        # ==============================================================
        # TICKETS — generate digital assets on payment success
        # ==============================================================
        if deal.is_ticket_deal:
            tickets = activate_tickets_for_deal(deal)
            emit_notification(
                user,
                f'{len(tickets)} ticket(s) for "{deal.listing.title}" added to your My Assets.',
                'SYSTEM', listing=deal.listing,
            )
            # DORMANT — seller payout fires on scan, not here. Left disabled on purpose.
            # activate_seller_payout_on_ticket_sale(deal)   # noqa

        # Receipts / notifications
        try:
            send_payment_receipt_email(
                email=user.email, deal_id=deal.id,
                amount=str(payment.amount), reference=reference,
                fee=str(payment.buyer_fee or 0),
            )
            send_deal_notification_email(
                email=deal.seller.email, deal_id=deal.id,
                deal_amount=str(deal.amount), status='PAID', role='seller',
            )
        except Exception as e:
            print(f"[EMAIL] payment notify failed: {e}")

        emit_notification(
            deal.seller, f'Payment received for deal {deal.id}. Amount: ₦{deal.amount:,.2f}',
            'DEAL', source_user=user,
        )

        request.session.pop('pending_payment_reference', None)
        request.session.pop('pending_deal_id', None)

        messages.success(request, f'Payment of ₦{payment.amount:,.2f} successful!')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    # failure path
    payment.mark_failed(result)
    TransactionLog.objects.create(
        user=payment.user, deal=payment.deal, action='PAYMENT_FAILED',
        amount=payment.amount, details={'reference': reference},
    )
    messages.error(request, f'Payment failed: {result.get("error", "Unknown")}')
    return redirect('transactions:deal_detail', deal_id=payment.deal.id)


def paystack_webhook(request):
    import hmac, hashlib
    from django.http import HttpResponse

    @csrf_exempt
    def webhook_handler(request):
        if request.method != 'POST':
            return HttpResponse('Method not allowed', status=405)

        signature = request.headers.get('x-paystack-signature')
        if not signature:
            return HttpResponse('Missing signature', status=400)

        secret = os.getenv('PAYSTACK_SECRET_KEY')
        computed = hmac.new(secret.encode('utf-8'), request.body, hashlib.sha512).hexdigest()
        if not hmac.compare_digest(computed, signature):
            return HttpResponse('Invalid signature', status=400)

        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return HttpResponse('Invalid JSON', status=400)

        event = data.get('event')
        event_data = data.get('data', {})

        if event == 'charge.success':
            reference = event_data.get('reference')
            if reference:
                try:
                    payment = Payment.objects.get(reference=reference)
                    if payment.status != 'SUCCESS':
                        from core.paystack_utils import verify_paystack_payment
                        verified = verify_paystack_payment(reference)
                        if verified.get('success'):
                            payment.mark_success(verified)
                            deal = payment.deal
                            deal.payment_made = True
                            deal.escrow_locked = True
                            deal.status = 'ESCROW_LOCKED'
                            deal.save()

                            payment.user.cart_balance -= Decimal(str(payment.amount))
                            payment.user.save()

                            TransactionLog.objects.create(
                                user=payment.user, deal=deal,
                                action='PAYMENT_SUCCESS_WEBHOOK',
                                amount=payment.amount, details={'reference': reference},
                            )

                            if deal.is_ticket_deal:
                                activate_tickets_for_deal(deal)
                except Payment.DoesNotExist:
                    pass

        elif event == 'charge.failed':
            reference = event_data.get('reference')
            if reference:
                try:
                    p = Payment.objects.get(reference=reference)
                    if p.status == 'INITIATED':
                        p.mark_failed(event_data)
                except Payment.DoesNotExist:
                    pass

        elif event == 'refund.processed':
            reference = event_data.get('reference')
            if reference:
                try:
                    p = Payment.objects.get(reference=reference)
                    if p.status != 'REFUNDED':
                        p.mark_refunded()
                        p.deal.status = 'REFUNDED'
                        p.deal.save()
                        p.user.cart_balance += Decimal(str(p.amount))
                        p.user.save()
                except Payment.DoesNotExist:
                    pass

        return HttpResponse('OK', status=200)

    return webhook_handler(request)


# ============================================================================
# SELLER / ESCROW — kept as-is for now
# ============================================================================

@login_required
def process_payment(request, deal_id):
    """Legacy manual payment path (kept for completeness)."""
    return initiate_payment(request, deal_id)


@login_required
def release_funds(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id)

    # Tickets do not release here — payout fires on scan (dormant)
    if deal.is_ticket_deal:
        messages.info(request, 'Ticket payouts are handled when the ticket is scanned at the gate.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    if deal.buyer != request.user:
        messages.error(request, 'Only the buyer can release.')
        return redirect('transactions:escrow_resolution', deal_id=deal.id)

    if not deal.escrow_locked or deal.escrow_released:
        messages.error(request, 'Cannot release.')
        return redirect('transactions:escrow_resolution', deal_id=deal.id)

    deal.seller.profile_balance += Decimal(str(deal.amount))
    deal.seller.save()

    deal.escrow_released = True
    deal.status = 'CONCLUDED'
    deal.save()

    update_reputation_ledger(deal.buyer, deal.seller, 'success')
    TransactionLog.objects.create(
        user=deal.seller, deal=deal, action='ESCROW_RELEASE',
        amount=deal.amount, details={'status': 'CONCLUDED'},
    )

    emit_notification(deal.seller, f'Funds released for deal {deal.id}.', 'FINANCE')
    messages.success(request, f'Released ₦{deal.amount:,.2f} to seller.')
    return redirect('transactions:deal_detail', deal_id=deal.id)


@login_required
def escrow_resolution(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id)
    if deal.buyer != request.user and deal.seller != request.user:
        return redirect('core:dashboard')
    return render(request, 'transactions/escrow_resolution.html', {'deal': deal, 'user': request.user})


@login_required
def dispute_escrow(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id)
    if request.method == 'POST':
        reason = request.POST.get('reason', '')
        if reason:
            deal.status = 'ESCALATED'
            deal.save()
            from social.models import Report
            Report.objects.create(
                reporter=request.user,
                target=deal.seller if deal.buyer == request.user else deal.buyer,
                reason=f"Escrow dispute deal {deal.id}: {reason}",
                ticket_id=f"DIS-{random.randint(100000, 999999)}",
            )
            emit_notification(deal.seller, f'Deal {deal.id} disputed.', 'ALERT')
            messages.success(request, 'Dispute filed.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    return render(request, 'transactions/dispute_escrow.html', {'deal': deal})


@login_required
def request_refund(request, deal_id):
    """DORMANT for tickets."""
    deal = get_object_or_404(Deal, id=deal_id)
    messages.info(request, 'Refunds are handled by support for now.')
    return redirect('transactions:deal_detail', deal_id=deal.id)


# ============================================================================
# REMAINING STUBS (kept so URLs resolve)
# ============================================================================

@login_required
def seller_incoming_deals(request):
    deals = Deal.objects.filter(seller=request.user, status='PENDING').order_by('-created_at')
    return render(request, 'transactions/seller_deals.html', {'deals': deals, 'user': request.user})


@login_required
def seller_deal_workflow(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id, seller=request.user)
    return render(request, 'transactions/seller_deal_workflow.html', {'deal': deal, 'user': request.user})


@login_required
def seller_accept_deal(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id, seller=request.user)
    deal.status = 'ACTIVE_NEGOTIATION'
    deal.save()
    messages.success(request, 'Deal accepted.')
    return redirect('transactions:seller_deals')


@login_required
def decline_deal(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id)
    deal.status = 'DECLINED_BY_SELLER' if deal.seller == request.user else 'DECLINED_BY_BUYER'
    deal.save()
    CartItem.objects.filter(user=deal.buyer, listing=deal.listing).delete()
    messages.success(request, 'Deal declined.')
    return redirect('core:dashboard')


@login_required
def report_deal(request, deal_id):
    return redirect('transactions:deal_detail', deal_id=deal_id)


@login_required
def resolution_chat_room(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id)
    return render(request, 'transactions/resolution_chat.html', {'deal': deal, 'user': request.user})


@login_required
def send_resolution_message(request, deal_id):
    return JsonResponse({'success': False, 'error': 'Not implemented'}, status=400)


@login_required
def judicial_report_engine(request, deal_id):
    return redirect('core:dashboard')


@login_required
def escrow_fee_breakdown(request, deal_id):
    deal = get_object_or_404(Deal, id=deal_id)
    return render(request, 'transactions/escrow_breakdown.html', {'deal': deal, 'user': request.user})