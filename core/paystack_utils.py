# core/paystack_utils.py
import os
import json
import requests
from decimal import Decimal, ROUND_HALF_UP
from django.conf import settings
from dotenv import load_dotenv

load_dotenv()

PAYSTACK_SECRET_KEY = os.getenv("PAYSTACK_SECRET_KEY")
PAYSTACK_PUBLIC_KEY = os.getenv("PAYSTACK_PUBLIC_KEY")
PAYSTACK_CALLBACK_URL = os.getenv(
    "PAYSTACK_CALLBACK_URL",
    "http://localhost:8000/transactions/payment/verify/",
)

PAYSTACK_INITIALIZE_URL = "https://api.paystack.co/transaction/initialize"
PAYSTACK_VERIFY_URL = "https://api.paystack.co/transaction/verify/"
PAYSTACK_REFUND_URL = "https://api.paystack.co/refund"
PAYSTACK_RESOLVE_URL = "https://api.paystack.co/bank/resolve"
PAYSTACK_RECIPIENT_URL = "https://api.paystack.co/transferrecipient"
PAYSTACK_TRANSFER_URL = "https://api.paystack.co/transfer"
PAYSTACK_BANKS_URL = "https://api.paystack.co/bank"


# ============================================================================
# CONSTANTS (imported by core.utils)
# ============================================================================

WITHDRAWAL_FEE = Decimal('150.00')     # flat, pass-through to Paystack
FEE_CAP = Decimal('250000.00')          # max total escrow fee per item
DELIVERY_FEE = Decimal('500.00')        # flat delivery added to buyer total


# ============================================================================
# HELPERS
# ============================================================================

def _round2(value: Decimal) -> Decimal:
    return value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


# ============================================================================
# TIERED ESCROW FEE
# ============================================================================

def calculate_escrow_fees(base_price):
    """
    Given a base (list) price, return the full escrow breakdown.
    Total fee tiers, split 50/50 between buyer and seller:

      < 2,000              -> flat ₦40
      2,000 - 4,999        -> 5.0%
      5,000 - 9,999        -> 4.0%
      10,000 - 49,999      -> 3.0%
      50,000 - 499,999     -> 2.0%
      500,000 - 9,900,000  -> 1.0%
      10,000,000+          -> 0.5%
      Cap: ₦250,000 total fee.
    """
    base_price = Decimal(str(base_price))
    if base_price <= 0:
        base_price = Decimal('0.00')

    if base_price < Decimal('2000'):
        total_fee = Decimal('40.00')
        fee_percentage = 0.0
        tier = "Under ₦2,000"
    elif base_price < Decimal('5000'):
        total_fee = base_price * Decimal('0.05')
        fee_percentage = 5.0
        tier = "₦2,000 – ₦4,999"
    elif base_price < Decimal('10000'):
        total_fee = base_price * Decimal('0.04')
        fee_percentage = 4.0
        tier = "₦5,000 – ₦9,999"
    elif base_price < Decimal('50000'):
        total_fee = base_price * Decimal('0.03')
        fee_percentage = 3.0
        tier = "₦10,000 – ₦49,999"
    elif base_price < Decimal('500000'):
        total_fee = base_price * Decimal('0.02')
        fee_percentage = 2.0
        tier = "₦50,000 – ₦499,999"
    elif base_price < Decimal('10000000'):
        total_fee = base_price * Decimal('0.01')
        fee_percentage = 1.0
        tier = "₦500,000 – ₦9.9M"
    else:
        total_fee = base_price * Decimal('0.005')
        fee_percentage = 0.5
        tier = "₦10,000,000+"

    if total_fee > FEE_CAP:
        total_fee = FEE_CAP
        tier = f"{tier} (capped at ₦250,000)"

    total_fee = _round2(total_fee)
    buyer_fee = _round2(total_fee / Decimal('2'))
    seller_fee = _round2(total_fee / Decimal('2'))

    delta = total_fee - (buyer_fee + seller_fee)
    if delta != 0:
        buyer_fee = _round2(buyer_fee + delta)

    buyer_pays = _round2(base_price + buyer_fee)
    seller_receives = _round2(base_price - seller_fee)

    return {
        'base_price': base_price,
        'total_fee': total_fee,
        'buyer_fee': buyer_fee,
        'seller_fee': seller_fee,
        'buyer_pays': buyer_pays,
        'seller_receives': seller_receives,
        'fee_percentage': fee_percentage,
        'tier': tier,
    }


def calculate_deal_escrow_fees(deal_amount, user_role='buyer'):
    data = calculate_escrow_fees(deal_amount)
    if user_role == 'buyer':
        return {
            'amount_to_pay': data['buyer_pays'],
            'fee_amount': data['buyer_fee'],
            'base_price': data['base_price'],
            'fee_percentage': data['fee_percentage'],
            'tier': data['tier'],
        }
    return {
        'amount_to_receive': data['seller_receives'],
        'fee_amount': data['seller_fee'],
        'base_price': data['base_price'],
        'fee_percentage': data['fee_percentage'],
        'tier': data['tier'],
    }


def format_escrow_breakdown(base_price):
    data = calculate_escrow_fees(base_price)
    return {
        'item_price': f"₦{data['base_price']:,.2f}",
        'platform_fee': f"₦{data['total_fee']:,.2f}",
        'buyer_fee': f"₦{data['buyer_fee']:,.2f}",
        'seller_fee': f"₦{data['seller_fee']:,.2f}",
        'buyer_pays': f"₦{data['buyer_pays']:,.2f}",
        'seller_receives': f"₦{data['seller_receives']:,.2f}",
        'fee_percentage': f"{data['fee_percentage']:.1f}%",
        'tier': data['tier'],
        'split': "50/50",
    }


# ============================================================================
# PAYSTACK - PAYMENT INTEGRATION
# ============================================================================

def _paystack_headers():
    return {
        'Authorization': f'Bearer {PAYSTACK_SECRET_KEY}',
        'Content-Type': 'application/json',
    }


def initialize_paystack_payment(email, amount, reference=None, metadata=None):
    amount_kobo = int(float(amount) * 100)

    if not reference:
        import time
        reference = f"QT-{int(time.time())}-{abs(hash(email)) % 10000:04d}"

    data = {
        'email': email,
        'amount': amount_kobo,
        'reference': reference,
        'callback_url': PAYSTACK_CALLBACK_URL,
        'metadata': metadata or {},
    }

    try:
        response = requests.post(
            PAYSTACK_INITIALIZE_URL, json=data,
            headers=_paystack_headers(), timeout=30,
        )
        if response.status_code == 200:
            result = response.json()
            if result['status']:
                return {
                    'success': True,
                    'data': result['data'],
                    'reference': reference,
                    'authorization_url': result['data']['authorization_url'],
                    'access_code': result['data']['access_code'],
                }
            return {'success': False, 'error': result.get('message', 'Init failed')}
        return {'success': False, 'error': f"Paystack error: {response.status_code}"}
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': f"Connection error: {e}"}


def verify_paystack_payment(reference):
    try:
        response = requests.get(
            f"{PAYSTACK_VERIFY_URL}{reference}",
            headers=_paystack_headers(), timeout=30,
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
                    'gateway_response': data.get('gateway_response'),
                }
            return {'success': False, 'error': result.get('message', 'Verify failed')}
        return {'success': False, 'error': f"Paystack error: {response.status_code}"}
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': f"Connection error: {e}"}


def process_refund(transaction_reference, amount=None):
    data = {'transaction': transaction_reference}
    if amount:
        data['amount'] = int(float(amount) * 100)

    try:
        response = requests.post(
            PAYSTACK_REFUND_URL, json=data,
            headers=_paystack_headers(), timeout=30,
        )
        if response.status_code == 200:
            result = response.json()
            return {
                'success': result.get('status', False),
                'data': result.get('data'),
                'message': result.get('message'),
            }
        return {'success': False, 'error': f"Refund failed: {response.status_code}"}
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': f"Connection error: {e}"}


def get_transaction_status(reference):
    return verify_paystack_payment(reference)


# ============================================================================
# PAYSTACK - BANKS + TRANSFERS
# ============================================================================

def list_banks(country="nigeria"):
    try:
        response = requests.get(
            f"{PAYSTACK_BANKS_URL}?country={country}",
            headers=_paystack_headers(), timeout=30,
        )
        if response.status_code == 200:
            result = response.json()
            if result['status']:
                return {'success': True, 'banks': result['data']}
        return {'success': False, 'error': 'Could not fetch banks'}
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': str(e)}


def resolve_bank_account(account_number, bank_code):
    try:
        response = requests.get(
            f"{PAYSTACK_RESOLVE_URL}?account_number={account_number}&bank_code={bank_code}",
            headers=_paystack_headers(), timeout=30,
        )
        result = response.json()
        if response.status_code == 200 and result.get('status'):
            data = result['data']
            return {
                'success': True,
                'account_name': data.get('account_name'),
                'account_number': data.get('account_number'),
                'bank_id': data.get('bank_id'),
            }
        return {
            'success': False,
            'error': result.get('message', 'Could not resolve account'),
        }
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': str(e)}


def create_transfer_recipient(name, account_number, bank_code, currency="NGN"):
    payload = {
        'type': 'nuban',
        'name': name,
        'account_number': account_number,
        'bank_code': bank_code,
        'currency': currency,
    }
    try:
        response = requests.post(
            PAYSTACK_RECIPIENT_URL, json=payload,
            headers=_paystack_headers(), timeout=30,
        )
        result = response.json()
        if response.status_code in (200, 201) and result.get('status'):
            data = result['data']
            return {
                'success': True,
                'recipient_code': data.get('recipient_code'),
                'details': data.get('details', {}),
            }
        return {
            'success': False,
            'error': result.get('message', 'Could not create recipient'),
        }
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': str(e)}


def initiate_transfer(recipient_code, amount, reason="QuickTrade withdrawal"):
    payload = {
        'source': 'balance',
        'amount': int(float(amount) * 100),
        'recipient': recipient_code,
        'reason': reason,
    }
    try:
        response = requests.post(
            PAYSTACK_TRANSFER_URL, json=payload,
            headers=_paystack_headers(), timeout=30,
        )
        result = response.json()
        if response.status_code in (200, 201) and result.get('status'):
            data = result['data']
            return {
                'success': True,
                'transfer_code': data.get('transfer_code'),
                'reference': data.get('reference'),
                'status': data.get('status'),
            }
        return {
            'success': False,
            'error': result.get('message', 'Transfer failed'),
        }
    except requests.exceptions.RequestException as e:
        return {'success': False, 'error': str(e)}