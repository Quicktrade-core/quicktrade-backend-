import os
import json
import requests
from decimal import Decimal
from django.conf import settings
from dotenv import load_dotenv

load_dotenv()

# Paystack Configuration
PAYSTACK_SECRET_KEY = os.getenv("PAYSTACK_SECRET_KEY")
PAYSTACK_PUBLIC_KEY = os.getenv("PAYSTACK_PUBLIC_KEY")
PAYSTACK_CALLBACK_URL = os.getenv("PAYSTACK_CALLBACK_URL", "http://localhost:8000/payments/verify/")

# Paystack API URLs
PAYSTACK_INITIALIZE_URL = "https://api.paystack.co/transaction/initialize"
PAYSTACK_VERIFY_URL = "https://api.paystack.co/transaction/verify/"
PAYSTACK_REFUND_URL = "https://api.paystack.co/refund"


# ============================================================================
# TIERED ESCROW FEE CALCULATION
# ============================================================================

def calculate_escrow_fees(base_price):
    """
    Calculate platform fees on a dynamic scale and split 50/50 between buyer and seller.
    
    Args:
        base_price (float/Decimal): The base price of the item
        
    Returns:
        dict: {
            'total_fee': Decimal,
            'buyer_fee': Decimal,
            'seller_fee': Decimal,
            'buyer_pays': Decimal,
            'seller_receives': Decimal,
            'fee_percentage': float,
            'tier': str
        }
    """
    base_price = Decimal(str(base_price))
    
    # Define fee tiers
    if base_price < 2000:
        total_fee = Decimal('40.00')
        fee_percentage = 0.0
        tier = "Under ₦2,000"
    elif base_price < 5000:
        total_fee = base_price * Decimal('0.05')  # 5%
        fee_percentage = 5.0
        tier = "₦2,000 – ₦4,999"
    elif base_price < 10000:
        total_fee = base_price * Decimal('0.04')  # 4%
        fee_percentage = 4.0
        tier = "₦5,000 – ₦9,999"
    elif base_price < 50000:
        total_fee = base_price * Decimal('0.03')  # 3%
        fee_percentage = 3.0
        tier = "₦10,000 – ₦49,999"
    elif base_price < 500000:
        total_fee = base_price * Decimal('0.02')  # 2%
        fee_percentage = 2.0
        tier = "₦50,000 – ₦499,999"
    elif base_price < 10000000:
        total_fee = base_price * Decimal('0.01')  # 1%
        fee_percentage = 1.0
        tier = "₦500,000 – ₦9.9M"
    else:
        total_fee = base_price * Decimal('0.005')  # 0.5%
        fee_percentage = 0.5
        tier = "₦10,000,000+"
    
    # Cap the fee at ₦250,000 max profit
    if total_fee > Decimal('250000.00'):
        total_fee = Decimal('250000.00')
        tier = f"{tier} (Capped at ₦250,000)"
    
    # Split 50/50 between buyer and seller
    buyer_fee = total_fee / Decimal('2')
    seller_fee = total_fee / Decimal('2')
    
    # Calculate final amounts
    buyer_pays = base_price + buyer_fee
    seller_receives = base_price - seller_fee
    
    return {
        'base_price': base_price,
        'total_fee': total_fee,
        'buyer_fee': buyer_fee,
        'seller_fee': seller_fee,
        'buyer_pays': buyer_pays,
        'seller_receives': seller_receives,
        'fee_percentage': fee_percentage,
        'tier': tier
    }


# ============================================================================
# PAYSTACK PAYMENT INTEGRATION
# ============================================================================

def initialize_paystack_payment(email, amount, reference=None, metadata=None):
    """
    Initialize a Paystack payment transaction.
    
    Args:
        email (str): Customer email address
        amount (Decimal/float): Amount to charge (in NGN)
        reference (str): Optional custom reference
        metadata (dict): Optional metadata for the transaction
        
    Returns:
        dict: Paystack response data
    """
    # Convert amount to kobo (Paystack uses kobo)
    amount_kobo = int(float(amount) * 100)
    
    # Generate reference if not provided
    if not reference:
        import time
        reference = f"QT-{int(time.time())}-{hash(email) % 10000:04d}"
    
    # Prepare request data
    data = {
        'email': email,
        'amount': amount_kobo,
        'reference': reference,
        'callback_url': PAYSTACK_CALLBACK_URL,
        'metadata': metadata or {}
    }
    
    # Set headers
    headers = {
        'Authorization': f'Bearer {PAYSTACK_SECRET_KEY}',
        'Content-Type': 'application/json'
    }
    
    try:
        response = requests.post(
            PAYSTACK_INITIALIZE_URL,
            json=data,
            headers=headers,
            timeout=30
        )
        
        if response.status_code == 200:
            result = response.json()
            if result['status']:
                return {
                    'success': True,
                    'data': result['data'],
                    'reference': reference,
                    'authorization_url': result['data']['authorization_url'],
                    'access_code': result['data']['access_code']
                }
            else:
                return {
                    'success': False,
                    'error': result.get('message', 'Payment initialization failed')
                }
        else:
            return {
                'success': False,
                'error': f"Paystack API error: {response.status_code}"
            }
            
    except requests.exceptions.RequestException as e:
        return {
            'success': False,
            'error': f"Connection error: {str(e)}"
        }


def verify_paystack_payment(reference):
    """
    Verify a Paystack payment transaction.
    
    Args:
        reference (str): Transaction reference
        
    Returns:
        dict: Verification result
    """
    headers = {
        'Authorization': f'Bearer {PAYSTACK_SECRET_KEY}',
        'Content-Type': 'application/json'
    }
    
    try:
        response = requests.get(
            f"{PAYSTACK_VERIFY_URL}{reference}",
            headers=headers,
            timeout=30
        )
        
        if response.status_code == 200:
            result = response.json()
            
            if result['status']:
                data = result['data']
                return {
                    'success': True,
                    'status': data.get('status'),
                    'amount': Decimal(str(data.get('amount', 0))) / 100,
                    'reference': data.get('reference'),
                    'customer': data.get('customer', {}),
                    'metadata': data.get('metadata', {}),
                    'transaction_date': data.get('transaction_date'),
                    'gateway_response': data.get('gateway_response')
                }
            else:
                return {
                    'success': False,
                    'error': result.get('message', 'Verification failed')
                }
        else:
            return {
                'success': False,
                'error': f"Paystack API error: {response.status_code}"
            }
            
    except requests.exceptions.RequestException as e:
        return {
            'success': False,
            'error': f"Connection error: {str(e)}"
        }


def process_refund(transaction_reference, amount=None):
    """
    Process a refund for a transaction.
    
    Args:
        transaction_reference (str): Original transaction reference
        amount (Decimal/float): Amount to refund (None for full refund)
        
    Returns:
        dict: Refund result
    """
    headers = {
        'Authorization': f'Bearer {PAYSTACK_SECRET_KEY}',
        'Content-Type': 'application/json'
    }
    
    data = {
        'transaction': transaction_reference
    }
    
    if amount:
        data['amount'] = int(float(amount) * 100)
    
    try:
        response = requests.post(
            PAYSTACK_REFUND_URL,
            json=data,
            headers=headers,
            timeout=30
        )
        
        if response.status_code == 200:
            result = response.json()
            return {
                'success': result.get('status', False),
                'data': result.get('data'),
                'message': result.get('message')
            }
        else:
            return {
                'success': False,
                'error': f"Refund failed: {response.status_code}"
            }
            
    except requests.exceptions.RequestException as e:
        return {
            'success': False,
            'error': f"Connection error: {str(e)}"
        }


def get_transaction_status(reference):
    """
    Get the status of a transaction.
    
    Args:
        reference (str): Transaction reference
        
    Returns:
        dict: Transaction status
    """
    result = verify_paystack_payment(reference)
    
    if result['success']:
        return {
            'success': True,
            'status': result.get('status'),
            'amount': result.get('amount'),
            'reference': result.get('reference')
        }
    
    return result


# ============================================================================
# ESCROW FEE CALCULATION FOR DEALS
# ============================================================================

def calculate_deal_escrow_fees(deal_amount, user_role='buyer'):
    """
    Calculate escrow fees for a deal based on the tiered structure.
    
    Args:
        deal_amount (Decimal/float): The deal amount
        user_role (str): 'buyer' or 'seller'
        
    Returns:
        dict: Fee breakdown
    """
    fee_data = calculate_escrow_fees(deal_amount)
    
    if user_role == 'buyer':
        return {
            'amount_to_pay': fee_data['buyer_pays'],
            'fee_amount': fee_data['buyer_fee'],
            'base_price': fee_data['base_price'],
            'fee_percentage': fee_data['fee_percentage'],
            'tier': fee_data['tier']
        }
    else:  # seller
        return {
            'amount_to_receive': fee_data['seller_receives'],
            'fee_amount': fee_data['seller_fee'],
            'base_price': fee_data['base_price'],
            'fee_percentage': fee_data['fee_percentage'],
            'tier': fee_data['tier']
        }


def format_escrow_breakdown(base_price):
    """
    Format escrow breakdown for display.
    
    Args:
        base_price (Decimal/float): The base price
        
    Returns:
        dict: Formatted breakdown for display
    """
    fee_data = calculate_escrow_fees(base_price)
    
    return {
        'item_price': f"₦{fee_data['base_price']:,.2f}",
        'platform_fee': f"₦{fee_data['total_fee']:,.2f}",
        'buyer_pays': f"₦{fee_data['buyer_pays']:,.2f}",
        'seller_receives': f"₦{fee_data['seller_receives']:,.2f}",
        'fee_percentage': f"{fee_data['fee_percentage']:.1f}%",
        'tier': fee_data['tier'],
        'split': "50/50"
    }