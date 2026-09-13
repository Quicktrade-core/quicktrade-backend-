from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.http import JsonResponse
from decimal import Decimal
import time
import os
import random
import math
from .models import Deal, CartItem, TransactionLog, Payment

from core.models import User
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
    ensure_secure_pin_configured
)
from core.email_utils import send_deal_notification_email, send_payment_receipt_email

from .models import Deal, CartItem, TransactionLog, Payment


# ============================================================================
# CART VIEWS
# ============================================================================

@login_required
def cart_view(request):
    """View cart items"""
    user = request.user
    cart_items = CartItem.objects.filter(user=user)
    
    # Calculate total
    total = sum(item.listing.price if item.listing else 0 for item in cart_items)
    
    # Get cart balance
    cart_balance = user.cart_balance or 0
    profile_balance = user.profile_balance or 0
    
    context = {
        'cart_items': cart_items,
        'total': total,
        'cart_balance': cart_balance,
        'profile_balance': profile_balance,
        'user': user,
    }
    return render(request, 'transactions/cart.html', context)


@login_required
def add_to_cart(request, listing_id):
    """Add a listing to cart"""
    listing = get_object_or_404(Listing, id=listing_id)
    user = request.user
    
    # Check if user is a seller
    if user.current_mode == 'Seller':
        messages.error(request, 'Sellers cannot add items to cart. Switch to Hybrid mode.')
        return redirect('marketplace:listing_detail', listing_id=listing.id)
    
    # Check if item already in cart
    if CartItem.objects.filter(user=user, listing=listing).exists():
        messages.warning(request, 'Item already in cart.')
        return redirect('marketplace:listing_detail', listing_id=listing.id)
    
    # Add to cart
    CartItem.objects.create(user=user, listing=listing)
    
    emit_notification(
        user,
        f'Added "{listing.title}" to your cart.',
        'INFO'
    )
    
    messages.success(request, f'Added "{listing.title}" to cart!')
    return redirect('marketplace:listing_detail', listing_id=listing.id)


@login_required
def remove_from_cart(request, item_id):
    """Remove item from cart"""
    cart_item = get_object_or_404(CartItem, id=item_id, user=request.user)
    title = cart_item.listing.title if cart_item.listing else 'Item'
    cart_item.delete()
    
    messages.success(request, f'Removed "{title}" from cart.')
    return redirect('transactions:cart')


@login_required
def clear_cart(request):
    """Clear all cart items"""
    CartItem.objects.filter(user=request.user).delete()
    messages.success(request, 'Cart cleared successfully.')
    return redirect('transactions:cart')


# ============================================================================
# CART BALANCE OPERATIONS
# ============================================================================

@login_required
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
        
        # Check lockout
        is_locked, _ = check_lock_active(user, 'cart_lock_until')
        if is_locked:
            remaining = get_remaining_lock_time(user, 'cart_lock_until')
            messages.error(request, f'Cart is locked. Try again in {format_lock_time(remaining)}.')
            return redirect('transactions:cart')
        
        # Check balance
        if user.profile_balance < amount:
            messages.error(request, 'Insufficient profile balance.')
            return redirect('transactions:cart')
        
        # Verify PIN
        if not run_secure_auth_challenge(user, 'Fund Allocation'):
            messages.error(request, 'Authentication failed.')
            return redirect('transactions:cart')
        
        # Transfer funds
        user.profile_balance -= amount
        user.cart_balance += amount
        user.save()
        
        # Log transaction
        TransactionLog.objects.create(
            user=user,
            action='ALLOCATE_FUNDS',
            amount=amount,
            details={'from': 'profile', 'to': 'cart'}
        )
        
        emit_notification(
            user,
            f'Successfully allocated ₦{amount:,.2f} to cart balance.',
            'FINANCE'
        )
        
        messages.success(request, f'Successfully allocated ₦{amount:,.2f} to cart!')
    
    return redirect('transactions:cart')


@login_required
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
        
        # Check lockout
        is_locked, _ = check_lock_active(user, 'cart_lock_until')
        if is_locked:
            remaining = get_remaining_lock_time(user, 'cart_lock_until')
            messages.error(request, f'Cart is locked. Try again in {format_lock_time(remaining)}.')
            return redirect('transactions:cart')
        
        # Check balance
        if user.cart_balance < amount:
            messages.error(request, 'Insufficient cart balance.')
            return redirect('transactions:cart')
        
        # Verify PIN
        if not run_secure_auth_challenge(user, 'Fund Withdrawal'):
            messages.error(request, 'Authentication failed.')
            return redirect('transactions:cart')
        
        # Transfer funds
        user.cart_balance -= amount
        user.profile_balance += amount
        user.save()
        
        # Log transaction
        TransactionLog.objects.create(
            user=user,
            action='WITHDRAW_FUNDS',
            amount=amount,
            details={'from': 'cart', 'to': 'profile'}
        )
        
        emit_notification(
            user,
            f'Successfully withdrew ₦{amount:,.2f} to profile balance.',
            'FINANCE'
        )
        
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
    
    # Check if user is a seller
    if user.current_mode == 'Seller':
        messages.error(request, 'Sellers cannot create deals. Switch to Hybrid mode.')
        return redirect('marketplace:listing_detail', listing_id=listing.id)
    
    # Check trading hours
    if not check_trading_hours():
        hours_left = get_calculated_hours_to_open()
        messages.error(request, f'Trading closed. Opens in {hours_left} hours (8 AM - 6 PM).')
        return redirect('transactions:cart')
    
    # Check if already in cart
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
    
    # Check if user is part of the deal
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
    
    # Check if user is the buyer
    if deal.buyer != user:
        messages.error(request, 'You are not the buyer for this deal.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    
    # Check if already paid
    if deal.payment_made:
        messages.warning(request, 'Payment already processed.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    
    # Check trading hours
    if not check_trading_hours():
        hours_left = get_calculated_hours_to_open()
        messages.error(request, f'Trading closed. Opens in {hours_left} hours.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    
    # Check cart balance
    if user.cart_balance < deal.amount:
        messages.error(request, 'Insufficient cart balance. Please allocate funds.')
        return redirect('transactions:cart')
    
    # Verify PIN or Face ID
    if deal.amount > 200000:
        # Use Face ID for large transactions
        from core.utils import verify_face_id_biometric
        if not verify_face_id_biometric(user):
            messages.error(request, 'Face ID verification failed.')
            return redirect('transactions:deal_detail', deal_id=deal.id)
    else:
        if not run_secure_auth_challenge(user, f'Payment of ₦{deal.amount:,.2f}'):
            messages.error(request, 'Authentication failed.')
            return redirect('transactions:deal_detail', deal_id=deal.id)
    
    # Process payment
    user.cart_balance -= deal.amount
    user.save()
    
    deal.payment_made = True
    deal.escrow_locked = True
    deal.status = 'ESCROW_LOCKED'
    deal.save()
    
    # Log transaction
    TransactionLog.objects.create(
        user=user,
        deal=deal,
        action='PAYMENT',
        amount=deal.amount,
        details={'status': 'ESCROW_LOCKED'}
    )
    
    # Send receipt email to buyer
    fee_amount = deal.amount * Decimal('0.02')  # Calculate actual fee
    send_payment_receipt_email(
        email=user.email,
        deal_id=deal.id,
        amount=str(deal.amount),
        reference=deal.id,
        fee=str(fee_amount)
    )
    
    # Send deal notification to seller
    send_deal_notification_email(
        email=deal.seller.email,
        deal_id=deal.id,
        deal_amount=str(deal.amount),
        status='PAID',
        role='seller'
    )
    
    # Notify seller (in-app)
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
    
    # Check if user is part of the deal
    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this deal.')
        return redirect('core:dashboard')
    
    if request.method == 'POST':
        reason = request.POST.get('reason', 'No reason provided')
        
        # Update reputation
        if deal.buyer == user:
            update_reputation_ledger(user, None, 'buyer_irrational')
        else:
            penalty_key = get_penalty_key(user)
            update_reputation_ledger(None, user, penalty_key)
        
        deal.status = 'DECLINED_BY_SELLER' if deal.seller == user else 'DECLINED_BY_BUYER'
        deal.save()
        
        # Remove from cart
        CartItem.objects.filter(user=deal.buyer, listing=deal.listing).delete()
        
        # Send notification to other party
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
    
    context = {
        'deal': deal,
        'user': user,
    }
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
        
        # Create report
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
    
    context = {
        'deal': deal,
        'user': user,
    }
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
    
    # Only buyer can release funds
    if deal.buyer != user:
        messages.error(request, 'Only the buyer can release funds.')
        return redirect('transactions:escrow_resolution', deal_id=deal.id)
    
    if not deal.escrow_locked:
        messages.error(request, 'Funds are not locked in escrow.')
        return redirect('transactions:escrow_resolution', deal_id=deal.id)
    
    if deal.escrow_released:
        messages.warning(request, 'Funds already released.')
        return redirect('transactions:escrow_resolution', deal_id=deal.id)
    
    # Release funds to seller
    deal.seller.profile_balance += deal.amount
    deal.seller.save()
    
    deal.escrow_released = True
    deal.status = 'CONCLUDED'
    deal.save()
    
    # Update seller successful trades
    deal.seller.successful_trades = (deal.seller.successful_trades or 0) + 1
    deal.seller.save()
    
    # Update buyer successful trades
    user.successful_trades = (user.successful_trades or 0) + 1
    user.save()
    
    # Update reputation (success)
    update_reputation_ledger(user, deal.seller, 'success')
    
    # Log transaction
    TransactionLog.objects.create(
        user=deal.seller,
        deal=deal,
        action='ESCROW_RELEASE',
        amount=deal.amount,
        details={'status': 'CONCLUDED'}
    )
    
    # Send deal notification to both parties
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
        
        # Create judicial review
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
    
    context = {
        'deal': deal,
        'user': user,
    }
    return render(request, 'transactions/dispute_escrow.html', context)


# ============================================================================
# SELLER VIEWS
# ============================================================================

@login_required
def seller_incoming_deals(request):
    """View incoming deals for seller"""
    user = request.user
    deals = Deal.objects.filter(seller=user, status='PENDING').order_by('-created_at')
    
    context = {
        'deals': deals,
        'user': user,
    }
    return render(request, 'transactions/seller_deals.html', context)


@login_required
def seller_deal_workflow(request, deal_id):
    """Seller deal workflow"""
    deal = get_object_or_404(Deal, id=deal_id, seller=request.user)
    
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'accept':
            deal.status = 'ACTIVE_NEGOTIATION'
            deal.save()
            
            # Send notification to buyer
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
    
    context = {
        'deal': deal,
        'user': request.user,
        'buyer_profile': deal.buyer,
    }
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
    
    # Send notification to buyer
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
    
    context = {
        'transactions': transactions,
        'user': user,
    }
    return render(request, 'transactions/transaction_history.html', context)


@login_required
def transaction_detail(request, deal_id):
    """View transaction detail"""
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user
    
    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this transaction.')
        return redirect('transactions:transaction_history')
    
    context = {
        'deal': deal,
        'user': user,
    }
    return render(request, 'transactions/transaction_detail.html', context)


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
            # Save chat message
            chat_history = deal.chat_history or []
            chat_history.append({
                'sender': user.get_full_name() or user.username,
                'message': message,
                'timestamp': timezone.now().isoformat()
            })
            deal.chat_history = chat_history
            deal.save()
            
            # Notify other party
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
        
        # Determine fault
        is_buyer_serious = len(reason) >= 5 and 'wait' not in reason.lower()
        is_seller_serious = 'dispatch' in reason.lower() or 'arrive' in reason.lower()
        
        if not is_buyer_serious and not is_seller_serious:
            # Both at fault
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
        
        emit_notification(
            deal.buyer,
            f'Judicial review complete. {fault} found at fault.',
            'ALERT'
        )
        
        emit_notification(
            deal.seller,
            f'Judicial review complete. {fault} found at fault.',
            'ALERT'
        )
        
        messages.info(request, f'Judicial review complete. {fault} found at fault.')
        return redirect('core:dashboard')
    
    context = {
        'deal': deal,
        'user': user,
    }
    return render(request, 'transactions/judicial_review.html', context)


# ============================================================================
# PAYMENT VIEWS (Paystack Integration)
# ============================================================================

@login_required
def initiate_payment(request, deal_id):
    """
    Initiate a payment for a deal using Paystack
    """
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user
    
    # Check if user is the buyer
    if deal.buyer != user:
        messages.error(request, 'You are not the buyer for this deal.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    
    # Check if deal is in correct state
    if deal.status not in ['PENDING', 'ACTIVE_NEGOTIATION']:
        messages.error(request, f'Deal is already {deal.status}. Cannot initiate payment.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    
    # Check if payment already exists
    existing_payment = Payment.objects.filter(deal=deal, status__in=['INITIATED', 'SUCCESS']).first()
    if existing_payment and existing_payment.status == 'SUCCESS':
        messages.warning(request, 'Payment already completed for this deal.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    
    # Calculate amount to pay (including fees)
    from core.paystack_utils import calculate_deal_escrow_fees, initialize_paystack_payment
    fee_data = calculate_deal_escrow_fees(deal.amount, 'buyer')
    amount_to_pay = fee_data['amount_to_pay']
    
    # Generate unique reference
    import time
    reference = f"QT-{int(time.time())}-{random.randint(1000, 9999)}"
    
    # Initialize Paystack payment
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
        # Create payment record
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
        
        # Store in session for callback
        request.session['pending_payment_reference'] = reference
        request.session['pending_deal_id'] = deal.id
        
        # Log transaction
        TransactionLog.objects.create(
            user=user,
            deal=deal,
            action='PAYMENT_INITIATED',
            amount=amount_to_pay,
            details={'reference': reference, 'authorization_url': result['authorization_url']}
        )
        
        messages.info(request, f'Redirecting to payment gateway...')
        return redirect(result['authorization_url'])
    else:
        messages.error(request, f'Payment initialization failed: {result.get("error", "Unknown error")}')
        return redirect('transactions:deal_detail', deal_id=deal.id)


@login_required
def verify_payment(request):
    """
    Verify payment after Paystack callback
    """
    reference = request.GET.get('reference')
    
    if not reference:
        messages.error(request, 'No payment reference provided.')
        return redirect('core:dashboard')
    
    # Get payment record
    try:
        payment = Payment.objects.get(reference=reference)
    except Payment.DoesNotExist:
        messages.error(request, 'Payment record not found.')
        return redirect('core:dashboard')
    
    # Verify with Paystack
    from core.paystack_utils import verify_paystack_payment
    result = verify_paystack_payment(reference)
    
    if result['success'] and result['status'] == 'success':
        # Update payment record
        payment.mark_success(result)
        
        # Get deal
        deal = payment.deal
        
        # Update deal status
        deal.payment_made = True
        deal.escrow_locked = True
        deal.status = 'ESCROW_LOCKED'
        deal.save()
        
        # Update buyer's cart balance (deduct amount)
        user = payment.user
        user.cart_balance -= payment.amount
        user.save()
        
        # Log transaction
        TransactionLog.objects.create(
            user=user,
            deal=deal,
            action='PAYMENT_SUCCESS',
            amount=payment.amount,
            details={'reference': reference, 'status': 'ESCROW_LOCKED'}
        )
        
        # Send receipt email to buyer
        from core.email_utils import send_payment_receipt_email, send_deal_notification_email
        send_payment_receipt_email(
            email=user.email,
            deal_id=deal.id,
            amount=str(payment.amount),
            reference=reference,
            fee=str(payment.buyer_fee or 0)
        )
        
        # Send deal notification to seller
        send_deal_notification_email(
            email=deal.seller.email,
            deal_id=deal.id,
            deal_amount=str(deal.amount),
            status='PAID',
            role='seller'
        )
        
        # Notify seller (in-app)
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
        
        # Clear session
        request.session.pop('pending_payment_reference', None)
        request.session.pop('pending_deal_id', None)
        
        messages.success(request, f'Payment of ₦{payment.amount:,.2f} successful! Funds locked in escrow.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    else:
        # Update payment as failed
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
    """
    Request a refund for a deal
    """
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user
    
    # Only buyer can request refund
    if deal.buyer != user:
        messages.error(request, 'Only the buyer can request a refund.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    
    # Check if deal is in correct state
    if deal.status != 'ESCROW_LOCKED':
        messages.error(request, f'Cannot refund deal with status: {deal.status}')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    
    # Check if payment exists
    payment = Payment.objects.filter(deal=deal, status='SUCCESS').first()
    if not payment:
        messages.error(request, 'No successful payment found for this deal.')
        return redirect('transactions:deal_detail', deal_id=deal.id)
    
    if request.method == 'POST':
        reason = request.POST.get('reason')
        
        if not reason:
            messages.error(request, 'Please provide a reason for the refund.')
            return render(request, 'transactions/request_refund.html', {'deal': deal})
        
        # Process refund via Paystack
        from core.paystack_utils import process_refund
        refund_result = process_refund(payment.reference)
        
        if refund_result['success']:
            # Update payment status
            payment.mark_refunded()
            
            # Update deal status
            deal.status = 'REFUNDED'
            deal.save()
            
            # Refund to buyer's cart balance
            user.cart_balance += payment.amount
            user.save()
            
            # Log transaction
            TransactionLog.objects.create(
                user=user,
                deal=deal,
                action='REFUND_PROCESSED',
                amount=payment.amount,
                details={'reference': payment.reference, 'reason': reason}
            )
            
            # Notify both parties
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
    
    context = {
        'deal': deal,
        'payment': payment,
        'user': user,
    }
    return render(request, 'transactions/request_refund.html', context)


@login_required
def escrow_fee_breakdown(request, deal_id):
    """
    Display escrow fee breakdown for a deal
    """
    deal = get_object_or_404(Deal, id=deal_id)
    user = request.user
    
    # Check if user is involved
    if deal.buyer != user and deal.seller != user:
        messages.error(request, 'You are not part of this deal.')
        return redirect('core:dashboard')
    
    from core.paystack_utils import calculate_escrow_fees, format_escrow_breakdown
    
    fee_data = calculate_escrow_fees(deal.amount)
    formatted_data = format_escrow_breakdown(deal.amount)
    
    # Get payment if exists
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
    """
    Paystack webhook endpoint for payment notifications
    """
    import json
    import hmac
    import hashlib
    from django.http import HttpResponse
    from django.views.decorators.csrf import csrf_exempt
    
    @csrf_exempt
    def webhook_handler(request):
        if request.method != 'POST':
            return HttpResponse('Method not allowed', status=405)
        
        # Verify webhook signature
        paystack_signature = request.headers.get('x-paystack-signature')
        
        if not paystack_signature:
            return HttpResponse('Missing signature', status=400)
        
        # Verify signature
        secret_key = os.getenv('PAYSTACK_SECRET_KEY')
        computed_signature = hmac.new(
            secret_key.encode('utf-8'),
            request.body,
            hashlib.sha512
        ).hexdigest()
        
        if not hmac.compare_digest(computed_signature, paystack_signature):
            return HttpResponse('Invalid signature', status=400)
        
        # Parse webhook data
        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return HttpResponse('Invalid JSON', status=400)
        
        event = data.get('event')
        event_data = data.get('data', {})
        
        if event == 'charge.success':
            # Handle successful charge
            reference = event_data.get('reference')
            if reference:
                try:
                    payment = Payment.objects.get(reference=reference)
                    if payment.status != 'SUCCESS':
                        # Verify payment
                        from core.paystack_utils import verify_paystack_payment
                        verify_result = verify_paystack_payment(reference)
                        
                        if verify_result['success']:
                            payment.mark_success(verify_result)
                            
                            # Update deal
                            deal = payment.deal
                            deal.payment_made = True
                            deal.escrow_locked = True
                            deal.status = 'ESCROW_LOCKED'
                            deal.save()
                            
                            # Update buyer's cart balance
                            user = payment.user
                            user.cart_balance -= payment.amount
                            user.save()
                            
                            # Log transaction
                            TransactionLog.objects.create(
                                user=user,
                                deal=deal,
                                action='PAYMENT_SUCCESS_WEBHOOK',
                                amount=payment.amount,
                                details={'reference': reference}
                            )
                            
                            # Send notifications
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
            # Handle failed charge
            reference = event_data.get('reference')
            if reference:
                try:
                    payment = Payment.objects.get(reference=reference)
                    if payment.status == 'INITIATED':
                        payment.mark_failed(event_data)
                except Payment.DoesNotExist:
                    pass
        
        elif event == 'refund.processed':
            # Handle refund
            reference = event_data.get('reference')
            if reference:
                try:
                    payment = Payment.objects.get(reference=reference)
                    if payment.status != 'REFUNDED':
                        payment.mark_refunded()
                        
                        # Update deal
                        deal = payment.deal
                        deal.status = 'REFUNDED'
                        deal.save()
                        
                        # Refund to buyer's cart balance
                        user = payment.user
                        user.cart_balance += payment.amount
                        user.save()
                except Payment.DoesNotExist:
                    pass
        
        return HttpResponse('Webhook received', status=200)
    
    return webhook_handler(request)