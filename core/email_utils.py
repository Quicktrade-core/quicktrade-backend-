# core/email_utils.py
import logging

from django.core.mail import send_mail
from django.conf import settings

logger = logging.getLogger(__name__)


def _send(subject, text_body, html_body, recipient):
    """
    Send an email via the configured backend (Brevo via Anymail).
    Returns { success: bool, error: str|None }
    """
    try:
        send_mail(
            subject=subject,
            message=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient],
            html_message=html_body,
            fail_silently=False,
        )
        print(f"[EMAIL] ✅ Sent to {recipient}: {subject}")
        return {"success": True}
    except Exception as e:
        print(f"[EMAIL] ❌ Failed to send to {recipient}: {e}")
        logger.exception("Email send failed")
        return {"success": False, "error": str(e)}


# ============================================================================
# PUBLIC FUNCTIONS — same signatures as before, so nothing else needs to change
# ============================================================================

def send_otp_email(email, otp_code, purpose="verification"):
    subject = f"QuickTrade: Your {purpose.replace('_', ' ').title()} Code"

    html_message = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <style>
            body {{ font-family: Arial, sans-serif; background-color: #f4f4f4; padding: 20px; }}
            .container {{ max-width: 600px; margin: 0 auto; background: white; padding: 30px; border-radius: 10px; }}
            .code {{ font-size: 48px; font-weight: bold; color: #f97316; text-align: center; padding: 20px; }}
            .header {{ text-align: center; border-bottom: 2px solid #f97316; padding-bottom: 20px; }}
            .footer {{ text-align: center; color: #6c757d; font-size: 12px; margin-top: 30px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h2 style="color: #f97316;">⚡ QuickTrade</h2>
            </div>
            <h2>Your {purpose.replace('_', ' ').title()} Code</h2>
            <p>Use the code below to complete your {purpose.replace('_', ' ')}:</p>
            <div class="code">{otp_code}</div>
            <p>This code will expire in <strong>5 minutes</strong>.</p>
            <p>If you didn't request this code, please ignore this email.</p>
            <div class="footer">
                <p>&copy; 2026 QuickTrade. All rights reserved.</p>
            </div>
        </div>
    </body>
    </html>
    """

    text_message = f"""
    QuickTrade - Your {purpose.replace('_', ' ').title()} Code

    Your code is: {otp_code}
    This code will expire in 5 minutes.
    If you didn't request this code, please ignore this email.
    """

    return _send(subject, text_message, html_message, email)


def send_welcome_email(email, username):
    subject = "Welcome to QuickTrade!"

    html_message = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <style>
            body {{ font-family: Arial, sans-serif; background-color: #f4f4f4; padding: 20px; }}
            .container {{ max-width: 600px; margin: 0 auto; background: white; padding: 30px; border-radius: 10px; }}
            .header {{ text-align: center; border-bottom: 2px solid #f97316; padding-bottom: 20px; }}
            .footer {{ text-align: center; color: #6c757d; font-size: 12px; margin-top: 30px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h2 style="color: #f97316;">⚡ QuickTrade</h2>
            </div>
            <h2>Welcome, {username}! 🎉</h2>
            <p>You've successfully joined QuickTrade.</p>
            <p>Start exploring and discover amazing products!</p>
            <div class="footer">
                <p>&copy; 2026 QuickTrade. All rights reserved.</p>
            </div>
        </div>
    </body>
    </html>
    """

    text_message = f"""
    Welcome to QuickTrade, {username}!

    You've successfully joined QuickTrade.
    Start exploring and discover amazing products!
    """

    return _send(subject, text_message, html_message, email)


def send_password_reset_email(email, otp_code):
    return send_otp_email(email, otp_code, purpose="password_reset")


def send_deal_notification_email(email, deal_id, deal_amount, status, role="buyer"):
    subject = f"QuickTrade: Deal {deal_id} - {status.replace('_', ' ').title()}"
    message = f"""
    Deal {deal_id} Update

    Dear {role.title()},

    Your deal {deal_id} has been {status.replace('_', ' ')}.
    Deal Amount: ₦{deal_amount}
    """
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


def send_payment_receipt_email(email, deal_id, amount, reference, fee):
    subject = f"QuickTrade: Payment Receipt for Deal {deal_id}"
    message = f"""
    Payment Receipt for Deal {deal_id}

    Deal ID: {deal_id}
    Reference: {reference}
    Amount Paid: ₦{amount}
    Platform Fee: ₦{fee}
    Total: ₦{amount}

    Thank you for using QuickTrade!
    """
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}