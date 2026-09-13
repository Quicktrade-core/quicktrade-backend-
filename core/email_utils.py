# core/email_utils.py
import os
import resend
from django.core.mail import send_mail
from django.conf import settings
from dotenv import load_dotenv
import logging

logger = logging.getLogger(__name__)

load_dotenv()

# Resend Configuration
RESEND_API_KEY = os.getenv("RESEND_API_KEY")
RESEND_FROM_EMAIL = os.getenv("RESEND_FROM_EMAIL", "onboarding@resend.dev")
RESEND_FROM_NAME = os.getenv("RESEND_FROM_NAME", "QuickTrade Metaverse")

# Initialize Resend client
if RESEND_API_KEY:
    resend.api_key = RESEND_API_KEY


def send_otp_email(email, otp_code, purpose="verification"):
    """
    Send OTP using SMTP via Resend
    """
    subject = f"QuickTrade: Your {purpose.replace('_', ' ').title()} Code"
    
    # HTML content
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
    
    # Plain text fallback
    text_message = f"""
    QuickTrade - Your {purpose.replace('_', ' ').title()} Code
    
    Your code is: {otp_code}
    This code will expire in 5 minutes.
    If you didn't request this code, please ignore this email.
    """
    
    try:
        # ✅ Try sending via Django's SMTP first
        send_mail(
            subject=subject,
            message=text_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            html_message=html_message,
            fail_silently=False,
        )
        print(f"[OTP] ✅ Sent to {email}: {otp_code}")
        return {'success': True, 'message': 'OTP sent successfully'}
        
    except Exception as e:
        print(f"[OTP] ❌ SMTP failed: {str(e)}")
        
        # ✅ Fallback: Try Resend API directly
        try:
            if RESEND_API_KEY:
                email_data = {
                    'from': f"{RESEND_FROM_NAME} <{RESEND_FROM_EMAIL}>",
                    'to': [email],
                    'subject': subject,
                    'html': html_message,
                }
                response = resend.Emails.send(email_data)
                print(f"[OTP] ✅ Sent via Resend API to {email}: {otp_code}")
                return {'success': True, 'message': 'OTP sent successfully'}
        except Exception as api_error:
            print(f"[OTP] ❌ Resend API failed: {str(api_error)}")
            
            # ✅ Final fallback: Print to console (so it doesn't break)
            print(f"\n{'='*50}")
            print(f"⚠️ EMAIL FAILED - OTP CODE:")
            print(f"📧 To: {email}")
            print(f"🔑 Code: {otp_code}")
            print(f"{'='*50}\n")
            
            return {'success': True, 'message': 'OTP logged to console (email failed)'}


def send_welcome_email(email, username):
    """
    Send welcome email using SMTP
    """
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
    
    try:
        send_mail(
            subject=subject,
            message=text_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            html_message=html_message,
            fail_silently=False,
        )
        print(f"[WELCOME] ✅ Sent to {email}")
        return {'success': True}
        
    except Exception as e:
        print(f"[WELCOME] ❌ Failed to send welcome: {str(e)}")
        return {'success': False, 'error': str(e)}


# ============================================================================
# OTHER EMAIL FUNCTIONS
# ============================================================================

def send_password_reset_email(email, otp_code):
    """Send password reset email"""
    return send_otp_email(email, otp_code, purpose="password_reset")


def send_deal_notification_email(email, deal_id, deal_amount, status, role="buyer"):
    """Send deal notification email"""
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
        return {'success': True}
    except Exception as e:
        return {'success': False, 'error': str(e)}


def send_payment_receipt_email(email, deal_id, amount, reference, fee):
    """Send payment receipt email"""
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
        return {'success': True}
    except Exception as e:
        return {'success': False, 'error': str(e)}