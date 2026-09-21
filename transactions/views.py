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

from .models import Deal, CartItem, TransactionLog, Payment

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
from core.email_utils import send_deal_notification_email, send_payment_receipt_email


# ============================================================================
# CART VIEWS
# ============================================================================
# ============================================================================
# CART VIEWS
# ============================================================================

@csrf_exempt
@api_login_required
def cart_view(request):
    """
    GET /transactions/cart/
    Returns each item with base price, buyer price, and buyer fee.
    Cart-level: subtotal (base), buyer_fees_total, delivery, grand_total.
    """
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

    delivery = DELIVERY_FEE if data else Decimal('0.00')
    grand_total = buyer_total + delivery

    return JsonResponse({
        'success': True,
        'count': len(data),
        'subtotal': str(subtotal),                 # sum of base prices
        'buyer_fees_total': str(buyer_fees_total), # sum of buyer-side fees
        'delivery': str(delivery),
        'grand_total': str(grand_total),
        'items': data,
    })


@csrf_exempt
@api_login_required
def cart_count(request):
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'GET required'}, status=405)
    items = CartItem.objects.filter(user=request.user)
    total_qty = sum(i.quantity for i in items)
    return JsonResponse({
        'success': True,
        'data': {'distinct_items': items.count(), 'total_quantity': total_qty},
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
    qty = max(1, min(qty, 99))

    with db_transaction.atomic():
        item, created = CartItem.objects.get_or_create(
            user=request.user, listing=listing,
            defaults={'quantity': qty},
        )
        if not created:
            item.quantity = min(item.quantity + qty, 99)
            item.save(update_fields=['quantity'])

    return JsonResponse({
        'success': True,
        'message': 'Added to cart',
        'data': {
            'cart_item_id': item.id,
            'quantity': item.quantity,
            'created': created,
        },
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

    item.quantity = min(qty, 99)
    item.save(update_fields=['quantity'])
    return JsonResponse({
        'success': True,
        'message': 'Quantity updated',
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
# CART BALANCE OPERATIONS
# ============================================================================

@csrf_exempt
@api_login_required
def allocate_funds(request):
    """Allocate funds from profile to cart"""
    user = request.user

    if request.method == 'POST':
        amount_str = request.POST.get('amount')

        try:
            amount = float(amount_str)
        except (ValueError, TypeError):
            messages.error(request, 'Invalid amount format.')
            return redirect('transactions:cart')

        if amount <= 0:
            messages.error(request, 'Amount must be greater than 0.')
            return redirect('transactions:cart')

        is_locked, _ = check_lock_active(user, 'cart_lock_until')
        if is_locked:
            remaining = get_remaining_lock_time(user, 'cart_lock_until')
            messages.error(request, f'Cart is locked. Try again in {format_lock_time(remaining)}.')
            return redirect('transactions:cart')

        if user.profile_balance < amount:
            messages.error(request, 'Insufficient profile balance.')
            return redirect('transactions:cart')

        if not run_secure_auth_challenge(user, 'Fund Allocation'):
            messages.error(request, 'Authentication failed.')
            return redirect('transactions:cart')

        user.profile_balance -= amount
        user.cart_balance += amount
        user.save()

        TransactionLog.objects.create(
            user=user,
            action='ALLOCATE_FUNDS',
            amount=amount,
            details={'from': 'profile', 'to': 'cart'}
        )

        emit_notification(user, f'Successfully allocated ₦{amount:,.2f} to cart balance.', 'FINANCE')

        messages.success(request, f'Successfully allocated ₦{amount:,.2f} to cart!')

    return redirect('transactions:cart')


@csrf_exempt
@api_login_required
def withdraw_funds(request):
    """Withdraw funds from cart to profile"""
    user = request.user

    if request.method == 'POST':
        amount_str = request.POST.get('amount')

        try:
            amount = float(amount_str)
        except (ValueError, TypeError):
            messages.error(request, 'Invalid amount format.')
            return redirect('transactions:cart')

        if amount <= 0:
            messages.error(request, 'Amount must be greater than 0.')
            return redirect('transactions:cart')

        is_locked, _ = check_lock_active(user, 'cart_lock_until')
        if is_locked:
            remaining = get_remaining_lock_time(user, 'cart_lock_until')
            messages.error(request, f'Cart is locked. Try again in {format_lock_time(remaining)}.')
            return redirect('transactions:cart')

        if user.cart_balance < amount:
            messages.error(request, 'Insufficient cart balance.')
            return redirect('transactions:cart')

        if not run_secure_auth_challenge(user, 'Fund Withdrawal'):
            messages.error(request, 'Authentication failed.')
            return redirect('transactions:cart')

        user.cart_balance -= amount
        user.profile_balance += amount
        user.save()

        TransactionLog.objects.create(
            user=user,
            action='WITHDRAW_FUNDS',
            amount=amount,
            details={'from': 'cart', 'to': 'profile'}
        )

        emit_notification(user, f'Successfully withdrew ₦{amount:,.2f} to profile balance.', 'FINANCE')

        messages.success(request, f'Successfully withdrew ₦{amount:,.2f} to profile!')

    return redirect('transactions:cart')


# ============================================================================
# DEAL VIEWS
# ============================================================================

@login_required
def create_deal(request, listing_id):
    """Create a deal from a listing"""
    listing = get_object_or_404(Listing, id=listing_id)
    user = request.user

    if user.current_mode == 'Seller':
        messages.error(request, 'Sellers cannot create deals. Switch to Hybrid mode.')
        return redirect('marketplace:listing_detail', listing_id=listing.id)

    if not check_trading_hours():
        hours_left = get_calculated_hours_to_open()
        messages.error(request, f'Trading closed. Opens in {hours_left} hours (8 AM - 6 PM).')
        return redirect('transactions:cart')

    cart_item, created = CartItem.objects.get_or_create(
        user=user,
        listing=listing
    )

    if created:
        messages.success(request, f'Added "{listing.title}" to cart. Proceed to checkout.')

    return redirect('transactions:cart')


@login_required
def deal_detail(request, deal_id):
    """View deal details"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this deal.')
        return redirect('core:dashboard')

    context = {
        'deal': deal,
        'user': user,
        'is_buyer': deal.buyer == user,
        'is_seller': deal.seller == user,
    }
    return render(request, 'transactions/deal_detail.html', context)


@login_required
def process_payment(request, deal_id):
    """Process payment for a deal"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user:
        messages.error(request, 'You are not the buyer for this deal.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    if deal.payment_made:
        messages.warning(request, 'Payment already processed.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    if not check_trading_hours():
        hours_left = get_calculated_hours_to_open()
        messages.error(request, f'Trading closed. Opens in {hours_left} hours.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    if user.cart_balance < deal.amount:
        messages.error(request, 'Insufficient cart balance. Please allocate funds.')
        return redirect('transactions:cart')

    if deal.amount > 200000:
        from core.utils import verify_face_id_biometric
        if not verify_face_id_biometric(user):
            messages.error(request, 'Face ID verification failed.')
            return redirect('transactions:deal_detail', deal_id=deal.id)
    else:
        if not run_secure_auth_challenge(user, f'Payment of ₦{deal.amount:,.2f}'):
            messages.error(request, 'Authentication failed.')
            return redirect('transactions:deal_detail', deal_id=deal.id)

    user.cart_balance -= deal.amount
    user.save()

    deal.payment_made = True
    deal.escrow_locked = True
    deal.status = 'ESCROW_LOCKED'
    deal.save()

    TransactionLog.objects.create(
        user=user,
        deal=deal,
        action='PAYMENT',
        amount=deal.amount,
        details={'status': 'ESCROW_LOCKED'}
    )

    fee_amount = deal.amount * Decimal('0.02')
    send_payment_receipt_email(
        email=user.email,
        deal_id=deal.id,
        amount=str(deal.amount),
        reference=deal.id,
        fee=str(fee_amount)
    )

    send_deal_notification_email(
        email=deal.seller.email,
        deal_id=deal.id,
        deal_amount=str(deal.amount),
        status='PAID',
        role='seller'
    )

    emit_notification(
        deal.seller,
        f'Payment received for deal {deal.id}. Amount: ₦{deal.amount:,.2f}',
        'DEAL',
        source_user=user
    )

    emit_notification(
        user,
        f'Payment successful for deal {deal.id}. Funds locked in escrow.',
        'DEAL'
    )

    messages.success(request, f'Payment of ₦{deal.amount:,.2f} successful! Funds locked in escrow.')
    return redirect('transactions:deal_detail', deal_id=deal.id)


@login_required
def decline_deal(request, deal_id):
    """Decline a deal"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this deal.')
        return redirect('core:dashboard')

    if request.method == 'POST':
        reason = request.POST.get('reason', 'No reason provided')

        if deal.buyer == user:
            update_reputation_ledger(user, None, 'buyer_irrational')
        else:
            penalty_key = get_penalty_key(user)
            update_reputation_ledger(None, user, penalty_key)

        deal.status = 'DECLINED_BY_SELLER' if deal.seller == user else 'DECLINED_BY_BUYER'
        deal.save()

        CartItem.objects.filter(user=deal.buyer, listing=deal.listing).delete()

        recipient = deal.buyer if deal.seller == user else deal.seller
        send_deal_notification_email(
            email=recipient.email,
            deal_id=deal.id,
            deal_amount=str(deal.amount),
            status='DECLINED',
            role='buyer' if recipient == deal.buyer else 'seller'
        )

        emit_notification(
            deal.buyer if deal.seller == user else deal.seller,
            f'Deal {deal.id} was declined. Reason: {reason}',
            'DEAL'
        )

        messages.success(request, 'Deal declined successfully.')
        return redirect('core:dashboard')

    context = {'deal': deal, 'user': user}
    return render(request, 'transactions/decline_deal.html', context)


@login_required
def report_deal(request, deal_id):
    """Report a deal"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if request.method == 'POST':
        reason = request.POST.get('reason')

        if not reason:
            messages.error(request, 'Please provide a reason for reporting.')
            return render(request, 'transactions/report_deal.html', {'deal': deal})

        deal.status = 'REPORTED'
        deal.save()

        from social.models import Report
        Report.objects.create(
            reporter=user,
            target=deal.seller if deal.buyer == user else deal.buyer,
            reason=f"Deal {deal.id} reported: {reason}",
            ticket_id=f"REP-{random.randint(100000, 999999)}"
        )

        emit_notification(
            deal.seller if deal.buyer == user else deal.buyer,
            f'Deal {deal.id} has been reported. SecOps team notified.',
            'ALERT'
        )

        messages.success(request, 'Deal reported successfully. SecOps team will investigate.')
        return redirect('core:dashboard')

    context = {'deal': deal, 'user': user}
    return render(request, 'transactions/report_deal.html', context)


# ============================================================================
# ESCROW VIEWS
# ============================================================================

@login_required
def escrow_resolution(request, deal_id):
    """Escrow resolution view"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this deal.')
        return redirect('core:dashboard')

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'release_funds' and deal.buyer == user:
            return release_funds(request, deal_id)
        elif action == 'dispute':
            return dispute_escrow(request, deal_id)

    context = {
        'deal': deal,
        'user': user,
        'is_buyer': deal.buyer == user,
        'is_seller': deal.seller == user,
    }
    return render(request, 'transactions/escrow_resolution.html', context)


@login_required
def release_funds(request, deal_id):
    """Release escrow funds to seller"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user:
        messages.error(request, 'Only the buyer can release funds.')
        return redirect('transactions:escrow_resolution', deal_id=deal.id)

    if not deal.escrow_locked:
        messages.error(request, 'Funds are not locked in escrow.')
        return redirect('transactions:escrow_resolution', deal_id=deal.id)

    if deal.escrow_released:
        messages.warning(request, 'Funds already released.')
        return redirect('transactions:escrow_resolution', deal_id=deal.id)

    deal.seller.profile_balance += deal.amount
    deal.seller.save()

    deal.escrow_released = True
    deal.status = 'CONCLUDED'
    deal.save()

    deal.seller.successful_trades = (deal.seller.successful_trades or 0) + 1
    deal.seller.save()

    user.successful_trades = (user.successful_trades or 0) + 1
    user.save()

    update_reputation_ledger(user, deal.seller, 'success')

    TransactionLog.objects.create(
        user=deal.seller,
        deal=deal,
        action='ESCROW_RELEASE',
        amount=deal.amount,
        details={'status': 'CONCLUDED'}
    )

    send_deal_notification_email(
        email=deal.seller.email,
        deal_id=deal.id,
        deal_amount=str(deal.amount),
        status='COMPLETED',
        role='seller'
    )

    send_deal_notification_email(
        email=deal.buyer.email,
        deal_id=deal.id,
        deal_amount=str(deal.amount),
        status='COMPLETED',
        role='buyer'
    )

    emit_notification(
        deal.seller,
        f'Funds released for deal {deal.id}. ₦{deal.amount:,.2f} added to your profile balance.',
        'FINANCE'
    )

    emit_notification(
        user,
        f'Funds released successfully for deal {deal.id}.',
        'DEAL'
    )

    messages.success(request, f'Funds released successfully! ₦{deal.amount:,.2f} sent to seller.')
    return redirect('transactions:deal_detail', deal_id=deal.id)


@login_required
def dispute_escrow(request, deal_id):
    """Dispute escrow funds"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if request.method == 'POST':
        reason = request.POST.get('reason')

        if not reason:
            messages.error(request, 'Please provide a reason for the dispute.')
            return render(request, 'transactions/dispute_escrow.html', {'deal': deal})

        deal.status = 'ESCALATED'
        deal.save()

        from social.models import Report
        Report.objects.create(
            reporter=user,
            target=deal.seller if deal.buyer == user else deal.buyer,
            reason=f"Escrow dispute for deal {deal.id}: {reason}",
            ticket_id=f"DIS-{random.randint(100000, 999999)}"
        )

        emit_notification(
            deal.seller if deal.buyer == user else deal.buyer,
            f'Deal {deal.id} has been disputed. Judicial review initiated.',
            'ALERT'
        )

        messages.success(request, 'Dispute filed. Judicial review will be initiated.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    context = {'deal': deal, 'user': user}
    return render(request, 'transactions/dispute_escrow.html', context)


# ============================================================================
# SELLER VIEWS
# ============================================================================

@login_required
def seller_incoming_deals(request):
    """View incoming deals for seller"""
    user = request.user
    deals = Deal.objects.filter(seller=user, status='PENDING').order_by('-created_at')
    return render(request, 'transactions/seller_deals.html', {'deals': deals, 'user': user})


@login_required
def seller_deal_workflow(request, deal_id):
    """Seller deal workflow"""
    deal = get_object_or_404(Deal, id=deal_id, seller=request.user)

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'accept':
            deal.status = 'ACTIVE_NEGOTIATION'
            deal.save()

            send_deal_notification_email(
                email=deal.buyer.email,
                deal_id=deal.id,
                deal_amount=str(deal.amount),
                status='ACCEPTED',
                role='buyer'
            )

            emit_notification(
                deal.buyer,
                f'Seller accepted deal {deal.id}. Proceed to payment.',
                'DEAL'
            )

            messages.success(request, 'Deal accepted. Buyer can now make payment.')
            return redirect('transactions:seller_deals')

        elif action == 'decline':
            return decline_deal(request, deal_id)

    context = {'deal': deal, 'user': request.user, 'buyer_profile': deal.buyer}
    return render(request, 'transactions/seller_deal_workflow.html', context)


@login_required
def seller_accept_deal(request, deal_id):
    """Accept a deal as seller"""
    deal = get_object_or_404(Deal, id=deal_id, seller=request.user)

    if deal.status != 'PENDING':
        messages.error(request, 'This deal is no longer pending.')
        return redirect('transactions:seller_deals')

    deal.status = 'ACTIVE_NEGOTIATION'
    deal.save()

    send_deal_notification_email(
        email=deal.buyer.email,
        deal_id=deal.id,
        deal_amount=str(deal.amount),
        status='ACCEPTED',
        role='buyer'
    )

    emit_notification(
        deal.buyer,
        f'Seller accepted deal {deal.id}. You can now make payment.',
        'DEAL'
    )

    messages.success(request, 'Deal accepted successfully.')
    return redirect('transactions:seller_deals')


# ============================================================================
# TRANSACTION HISTORY
# ============================================================================

@login_required
def transaction_history(request):
    """View transaction history"""
    user = request.user
    transactions = TransactionLog.objects.filter(user=user).order_by('-created_at')
    return render(request, 'transactions/transaction_history.html', {'transactions': transactions, 'user': user})


@login_required
def transaction_detail(request, deal_id):
    """View transaction detail"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this transaction.')
        return redirect('transactions:transaction_history')

    return render(request, 'transactions/transaction_detail.html', {'deal': deal, 'user': user})


# ============================================================================
# RESOLUTION CHAT
# ============================================================================

@login_required
def resolution_chat_room(request, deal_id):
    """Resolution chat room for deal disputes"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this deal.')
        return redirect('core:dashboard')

    if request.method == 'POST':
        message = request.POST.get('message')

        if message:
            chat_history = deal.chat_history or []
            chat_history.append({
                'sender': user.get_full_name() or user.username,
                'message': message,
                'timestamp': timezone.now().isoformat()
            })
            deal.chat_history = chat_history
            deal.save()

            recipient = deal.seller if deal.buyer == user else deal.buyer
            emit_notification(
                recipient,
                f'New message in resolution chat for deal {deal.id}',
                'DEAL',
                source_user=user
            )

            messages.success(request, 'Message sent.')

    context = {
        'deal': deal,
        'user': user,
        'chat_history': deal.chat_history or [],
    }
    return render(request, 'transactions/resolution_chat.html', context)


@login_required
def send_resolution_message(request, deal_id):
    """Send message in resolution chat"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user and deal.seller != user:
        return JsonResponse({'error': 'Unauthorized'}, status=403)

    if request.method == 'POST':
        message = request.POST.get('message')

        if message:
            chat_history = deal.chat_history or []
            chat_history.append({
                'sender': user.get_full_name() or user.username,
                'message': message,
                'timestamp': timezone.now().isoformat()
            })
            deal.chat_history = chat_history
            deal.save()
            return JsonResponse({'success': True})

    return JsonResponse({'error': 'Invalid request'}, status=400)


# ============================================================================
# JUDICIAL REVIEW
# ============================================================================

@login_required
def judicial_report_engine(request, deal_id):
    """Judicial review engine for disputes"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this deal.')
        return redirect('core:dashboard')

    if request.method == 'POST':
        reason = request.POST.get('reason')
        image = request.FILES.get('evidence')

        if not reason:
            messages.error(request, 'Please provide a reason.')
            return render(request, 'transactions/judicial_review.html', {'deal': deal})

        is_buyer_serious = len(reason) >= 5 and 'wait' not in reason.lower()
        is_seller_serious = 'dispatch' in reason.lower() or 'arrive' in reason.lower()

        if not is_buyer_serious and not is_seller_serious:
            update_reputation_ledger(deal.buyer, None, 'buyer_irrational')
            penalty_key = get_penalty_key(deal.seller)
            update_reputation_ledger(None, deal.seller, penalty_key)
            fault = 'Both parties'
        elif not is_buyer_serious:
            update_reputation_ledger(deal.buyer, None, 'buyer_irrational')
            fault = 'Buyer'
        else:
            penalty_key = get_penalty_key(deal.seller)
            update_reputation_ledger(None, deal.seller, penalty_key)
            fault = 'Seller'

        deal.status = 'ESCALATED'
        deal.save()

        emit_notification(deal.buyer, f'Judicial review complete. {fault} found at fault.', 'ALERT')
        emit_notification(deal.seller, f'Judicial review complete. {fault} found at fault.', 'ALERT')

        messages.info(request, f'Judicial review complete. {fault} found at fault.')
        return redirect('core:dashboard')

    return render(request, 'transactions/judicial_review.html', {'deal': deal, 'user': user})


# ============================================================================
# PAYMENT VIEWS (Paystack Integration)
# ============================================================================

@login_required
def initiate_payment(request, deal_id):
    """Initiate a payment for a deal using Paystack"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user:
        messages.error(request, 'You are not the buyer for this deal.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    if deal.status not in ['PENDING', 'ACTIVE_NEGOTIATION']:
        messages.error(request, f'Deal is already {deal.status}. Cannot initiate payment.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    existing_payment = Payment.objects.filter(deal=deal, status__in=['INITIATED', 'SUCCESS']).first()
    if existing_payment and existing_payment.status == 'SUCCESS':
        messages.warning(request, 'Payment already completed for this deal.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    from core.paystack_utils import calculate_deal_escrow_fees, initialize_paystack_payment
    fee_data = calculate_deal_escrow_fees(deal.amount, 'buyer')
    amount_to_pay = fee_data['amount_to_pay']

    reference = f"QT-{int(time.time())}-{random.randint(1000, 9999)}"

    result = initialize_paystack_payment(
        email=user.email,
        amount=amount_to_pay,
        reference=reference,
        metadata={
            'deal_id': deal.id,
            'user_id': user.id,
            'type': 'escrow_payment',
            'fee_data': {
                'total_fee': str(fee_data.get('total_fee', 0)),
                'buyer_fee': str(fee_data.get('buyer_fee', 0)),
                'seller_fee': str(fee_data.get('seller_fee', 0)),
                'fee_percentage': fee_data.get('fee_percentage', 0),
                'tier': fee_data.get('tier', '')
            }
        }
    )

    if result['success']:
        payment = Payment.objects.create(
            deal=deal,
            user=user,
            reference=reference,
            amount=amount_to_pay,
            status='INITIATED',
            buyer_fee=fee_data.get('buyer_fee', 0),
            seller_fee=fee_data.get('seller_fee', 0),
            fee_percentage=fee_data.get('fee_percentage', 0),
            fee_tier=fee_data.get('tier', '')
        )

        request.session['pending_payment_reference'] = reference
        request.session['pending_deal_id'] = deal.id

        TransactionLog.objects.create(
            user=user,
            deal=deal,
            action='PAYMENT_INITIATED',
            amount=amount_to_pay,
            details={'reference': reference, 'authorization_url': result['authorization_url']}
        )

        messages.info(request, 'Redirecting to payment gateway...')
        return redirect(result['authorization_url'])
    else:
        messages.error(request, f'Payment initialization failed: {result.get("error", "Unknown error")}')
        return redirect('transactions:deal_detail', deal_id=deal.id)


@login_required
def verify_payment(request):
    """Verify payment after Paystack callback"""
    reference = request.GET.get('reference')

    if not reference:
        messages.error(request, 'No payment reference provided.')
        return redirect('core:dashboard')

    try:
        payment = Payment.objects.get(reference=reference)
    except Payment.DoesNotExist:
        messages.error(request, 'Payment record not found.')
        return redirect('core:dashboard')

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
        user.cart_balance -= payment.amount
        user.save()

        TransactionLog.objects.create(
            user=user,
            deal=deal,
            action='PAYMENT_SUCCESS',
            amount=payment.amount,
            details={'reference': reference, 'status': 'ESCROW_LOCKED'}
        )

        from core.email_utils import send_payment_receipt_email, send_deal_notification_email
        send_payment_receipt_email(
            email=user.email,
            deal_id=deal.id,
            amount=str(payment.amount),
            reference=reference,
            fee=str(payment.buyer_fee or 0)
        )

        send_deal_notification_email(
            email=deal.seller.email,
            deal_id=deal.id,
            deal_amount=str(deal.amount),
            status='PAID',
            role='seller'
        )

        emit_notification(
            deal.seller,
            f'Payment received for deal {deal.id}. Amount: ₦{deal.amount:,.2f}',
            'DEAL',
            source_user=user
        )

        emit_notification(
            user,
            f'Payment successful for deal {deal.id}. Funds locked in escrow.',
            'DEAL'
        )

        request.session.pop('pending_payment_reference', None)
        request.session.pop('pending_deal_id', None)

        messages.success(request, f'Payment of ₦{payment.amount:,.2f} successful! Funds locked in escrow.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    else:
        payment.mark_failed(result)

        TransactionLog.objects.create(
            user=payment.user,
            deal=payment.deal,
            action='PAYMENT_FAILED',
            amount=payment.amount,
            details={'reference': reference, 'error': result.get('error', 'Unknown error')}
        )

        messages.error(request, f'Payment verification failed: {result.get("error", "Unknown error")}')
        return redirect('transactions:deal_detail', deal_id=payment.deal.id)


@login_required
def request_refund(request, deal_id):
    """Request a refund for a deal"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user:
        messages.error(request, 'Only the buyer can request a refund.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    if deal.status != 'ESCROW_LOCKED':
        messages.error(request, f'Cannot refund deal with status: {deal.status}')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    payment = Payment.objects.filter(deal=deal, status='SUCCESS').first()
    if not payment:
        messages.error(request, 'No successful payment found for this deal.')
        return redirect('transactions:deal_detail', deal_id=deal.id)

    if request.method == 'POST':
        reason = request.POST.get('reason')

        if not reason:
            messages.error(request, 'Please provide a reason for the refund.')
            return render(request, 'transactions/request_refund.html', {'deal': deal})

        from core.paystack_utils import process_refund
        refund_result = process_refund(payment.reference)

        if refund_result['success']:
            payment.mark_refunded()

            deal.status = 'REFUNDED'
            deal.save()

            user.cart_balance += payment.amount
            user.save()

            TransactionLog.objects.create(
                user=user,
                deal=deal,
                action='REFUND_PROCESSED',
                amount=payment.amount,
                details={'reference': payment.reference, 'reason': reason}
            )

            emit_notification(
                user,
                f'Refund of ₦{payment.amount:,.2f} processed for deal {deal.id}.',
                'FINANCE'
            )

            emit_notification(
                deal.seller,
                f'Refund processed for deal {deal.id}.',
                'FINANCE'
            )

            messages.success(request, f'Refund of ₦{payment.amount:,.2f} processed successfully!')
            return redirect('transactions:deal_detail', deal_id=deal.id)
        else:
            messages.error(request, f'Refund failed: {refund_result.get("error", "Unknown error")}')

    context = {'deal': deal, 'payment': payment, 'user': user}
    return render(request, 'transactions/request_refund.html', context)


@login_required
def escrow_fee_breakdown(request, deal_id):
    """Display escrow fee breakdown for a deal"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user

    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this deal.')
        return redirect('core:dashboard')

    from core.paystack_utils import calculate_escrow_fees, format_escrow_breakdown

    fee_data = calculate_escrow_fees(deal.amount)
    formatted_data = format_escrow_breakdown(deal.amount)
    payment = Payment.objects.filter(deal=deal).first()

    context = {
        'deal': deal,
        'user': user,
        'fee_data': fee_data,
        'formatted_data': formatted_data,
        'payment': payment,
        'is_buyer': deal.buyer == user,
        'is_seller': deal.seller == user,
    }
    return render(request, 'transactions/escrow_breakdown.html', context)


def paystack_webhook(request):
    """Paystack webhook endpoint for payment notifications"""
    import hmac
    import hashlib
    from django.http import HttpResponse
    from django.views.decorators.csrf import csrf_exempt

    @csrf_exempt
    def webhook_handler(request):
        if request.method != 'POST':
            return HttpResponse('Method not allowed', status=405)

        paystack_signature = request.headers.get('x-paystack-signature')

        if not paystack_signature:
            return HttpResponse('Missing signature', status=400)

        secret_key = os.getenv('PAYSTACK_SECRET_KEY')
        computed_signature = hmac.new(
            secret_key.encode('utf-8'),
            request.body,
            hashlib.sha512
        ).hexdigest()

        if not hmac.compare_digest(computed_signature, paystack_signature):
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
                        verify_result = verify_paystack_payment(reference)

                        if verify_result['success']:
                            payment.mark_success(verify_result)

                            deal = payment.deal
                            deal.payment_made = True
                            deal.escrow_locked = True
                            deal.status = 'ESCROW_LOCKED'
                            deal.save()

                            user = payment.user
                            user.cart_balance -= payment.amount
                            user.save()

                            TransactionLog.objects.create(
                                user=user,
                                deal=deal,
                                action='PAYMENT_SUCCESS_WEBHOOK',
                                amount=payment.amount,
                                details={'reference': reference}
                            )

                            from core.email_utils import send_deal_notification_email
                            send_deal_notification_email(
                                email=deal.seller.email,
                                deal_id=deal.id,
                                deal_amount=str(deal.amount),
                                status='PAID',
                                role='seller'
                            )

                            emit_notification(
                                deal.seller,
                                f'Payment received for deal {deal.id} via webhook.',
                                'DEAL'
                            )
                except Payment.DoesNotExist:
                    pass

        elif event == 'charge.failed':
            reference = event_data.get('reference')
            if reference:
                try:
                    payment = Payment.objects.get(reference=reference)
                    if payment.status == 'INITIATED':
                        payment.mark_failed(event_data)
                except Payment.DoesNotExist:
                    pass

        elif event == 'refund.processed':
            reference = event_data.get('reference')
            if reference:
                try:
                    payment = Payment.objects.get(reference=reference)
                    if payment.status != 'REFUNDED':
                        payment.mark_refunded()

                        deal = payment.deal
                        deal.status = 'REFUNDED'
                        deal.save()

                        user = payment.user
                        user.cart_balance += payment.amount
                        user.save()
                except Payment.DoesNotExist:
                    pass

        return HttpResponse('Webhook received', status=200)

    return webhook_handler(request)