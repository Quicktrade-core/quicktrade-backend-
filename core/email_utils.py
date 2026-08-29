import os
import resend
from django.conf import settings
from dotenv import load_dotenv
from typing import List, Optional
import logging

logger = logging.getLogger(__name__)

load_dotenv()

# Resend Configuration
RESEND_API_KEY = os.getenv("RESEND_API_KEY")
RESEND_FROM_EMAIL = os.getenv("RESEND_FROM_EMAIL", "noreply@your-domain.com")
RESEND_FROM_NAME = os.getenv("RESEND_FROM_NAME", "QuickTrade Metaverse")

# Initialize Resend client
resend.api_key = RESEND_API_KEY


def send_email(
    to: List[str],
    subject: str,
    html_content: str,
    text_content: Optional[str] = None,
    from_email: Optional[str] = None,
    from_name: Optional[str] = None,
    reply_to: Optional[List[str]] = None,
    cc: Optional[List[str]] = None,
    bcc: Optional[List[str]] = None,
    attachments: Optional[List[dict]] = None,
):
    """
    Send an email using Resend API.
    
    Args:
        to (List[str]): List of recipient email addresses
        subject (str): Email subject
        html_content (str): HTML content of the email
        text_content (str, optional): Plain text content of the email
        from_email (str, optional): Sender email address
        from_name (str, optional): Sender name
        reply_to (List[str], optional): Reply-to email addresses
        cc (List[str], optional): CC recipients
        bcc (List[str], optional): BCC recipients
        attachments (List[dict], optional): List of attachments
        
    Returns:
        dict: Response from Resend API
    """
    try:
        # Prepare email data
        email_data = {
            'from': f"{from_name or RESEND_FROM_NAME} <{from_email or RESEND_FROM_EMAIL}>",
            'to': to,
            'subject': subject,
            'html': html_content,
        }
        
        # Add plain text content if provided
        if text_content:
            email_data['text'] = text_content
        
        # Add reply-to if provided
        if reply_to:
            email_data['reply_to'] = reply_to
        
        # Add CC if provided
        if cc:
            email_data['cc'] = cc
        
        # Add BCC if provided
        if bcc:
            email_data['bcc'] = bcc
        
        # Add attachments if provided
        if attachments:
            email_data['attachments'] = attachments
        
        # Send email using Resend
        response = resend.Emails.send(email_data)
        
        logger.info(f"Email sent successfully to {to}: {response}")
        return {
            'success': True,
            'id': response.get('id'),
            'message': 'Email sent successfully'
        }
        
    except Exception as e:
        logger.error(f"Failed to send email to {to}: {str(e)}")
        return {
            'success': False,
            'error': str(e),
            'message': 'Failed to send email'
        }


def send_otp_email(email: str, otp_code: str, purpose: str = "verification"):
    """
    Send OTP verification email.
    
    Args:
        email (str): Recipient email address
        otp_code (str): OTP code
        purpose (str): Purpose of OTP (verification, password_reset, etc.)
        
    Returns:
        dict: Response from Resend API
    """
    subject = f"QuickTrade: Your {purpose.replace('_', ' ').title()} Code"
    
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{subject}</title>
        <style>
            body {{
                font-family: 'Courier New', monospace;
                background-color: #0a0a0f;
                margin: 0;
                padding: 0;
            }}
            .container {{
                max-width: 600px;
                margin: 0 auto;
                padding: 40px 20px;
                background-color: #1a1a2e;
                border: 1px solid #00ff00;
                border-radius: 10px;
                margin-top: 40px;
            }}
            .header {{
                text-align: center;
                border-bottom: 2px solid #00ff00;
                padding-bottom: 20px;
                margin-bottom: 30px;
            }}
            .logo {{
                color: #00ff00;
                font-size: 24px;
                font-weight: 700;
                text-shadow: 0 0 10px #00ff00;
            }}
            .code {{
                font-size: 48px;
                font-weight: 700;
                color: #00ff00;
                text-align: center;
                padding: 30px;
                margin: 20px 0;
                background-color: #0a0a0f;
                border: 2px solid #00ff00;
                border-radius: 8px;
                letter-spacing: 10px;
                text-shadow: 0 0 20px #00ff00;
            }}
            .message {{
                color: #ffffff;
                font-size: 16px;
                line-height: 1.6;
                text-align: center;
                margin: 20px 0;
            }}
            .footer {{
                text-align: center;
                color: #6c757d;
                font-size: 12px;
                border-top: 1px solid #2a2a4e;
                padding-top: 20px;
                margin-top: 30px;
            }}
            .warning {{
                color: #ff6b6b;
                font-size: 14px;
                text-align: center;
                margin: 10px 0;
            }}
            .button {{
                display: inline-block;
                padding: 12px 30px;
                background-color: #00ff00;
                color: #0a0a0f;
                text-decoration: none;
                border-radius: 6px;
                font-weight: 600;
                margin: 10px 0;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div class="logo">⚡ QuickTrade Metaverse</div>
            </div>
            
            <div class="message">
                <h2 style="color: #00ff00;">Your {purpose.replace('_', ' ').title()} Code</h2>
                <p>Use the code below to complete your {purpose.replace('_', ' ')}:</p>
            </div>
            
            <div class="code">{otp_code}</div>
            
            <div class="message">
                <p>This code will expire in <strong style="color: #00ff00;">5 minutes</strong>.</p>
                <p>If you didn't request this code, please ignore this email.</p>
            </div>
            
            <div class="warning">
                ⚠️ Never share this code with anyone. QuickTrade will never ask for this code.
            </div>
            
            <div class="footer">
                <p>&copy; 2026 QuickTrade Metaverse. All rights reserved.</p>
                <p>Commerce. Persistence. Proximity.</p>
            </div>
        </div>
    </body>
    </html>
    """
    
    text_content = f"""
    QuickTrade Metaverse - {purpose.replace('_', ' ').title()} Code
    
    Your {purpose.replace('_', ' ')} code is: {otp_code}
    
    This code will expire in 5 minutes.
    
    If you didn't request this code, please ignore this email.
    
    ⚠️ Never share this code with anyone.
    
    ---
    QuickTrade Metaverse
    Commerce. Persistence. Proximity.
    """
    
    return send_email(
        to=[email],
        subject=subject,
        html_content=html_content,
        text_content=text_content
    )


def send_welcome_email(email: str, username: str):
    """
    Send welcome email to new users.
    
    Args:
        email (str): Recipient email address
        username (str): User's name
        
    Returns:
        dict: Response from Resend API
    """
    subject = "Welcome to QuickTrade Metaverse!"
    
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{subject}</title>
        <style>
            body {{
                font-family: 'Courier New', monospace;
                background-color: #0a0a0f;
                margin: 0;
                padding: 0;
            }}
            .container {{
                max-width: 600px;
                margin: 0 auto;
                padding: 40px 20px;
                background-color: #1a1a2e;
                border: 1px solid #00ff00;
                border-radius: 10px;
                margin-top: 40px;
            }}
            .header {{
                text-align: center;
                border-bottom: 2px solid #00ff00;
                padding-bottom: 20px;
                margin-bottom: 30px;
            }}
            .logo {{
                color: #00ff00;
                font-size: 24px;
                font-weight: 700;
                text-shadow: 0 0 10px #00ff00;
            }}
            .message {{
                color: #ffffff;
                font-size: 16px;
                line-height: 1.8;
                margin: 20px 0;
            }}
            .features {{
                display: grid;
                grid-template-columns: 1fr 1fr;
                gap: 15px;
                margin: 20px 0;
            }}
            .feature {{
                background-color: #0a0a0f;
                padding: 15px;
                border-radius: 8px;
                border: 1px solid #00ff00;
                text-align: center;
                color: #00ff00;
            }}
            .button {{
                display: inline-block;
                padding: 12px 30px;
                background-color: #00ff00;
                color: #0a0a0f;
                text-decoration: none;
                border-radius: 6px;
                font-weight: 600;
                margin: 10px 0;
            }}
            .footer {{
                text-align: center;
                color: #6c757d;
                font-size: 12px;
                border-top: 1px solid #2a2a4e;
                padding-top: 20px;
                margin-top: 30px;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div class="logo">⚡ QuickTrade Metaverse</div>
            </div>
            
            <div class="message">
                <h2 style="color: #00ff00;">Welcome, {username}! 🎉</h2>
                <p>You've successfully joined the QuickTrade Metaverse. Here's what you can do:</p>
            </div>
            
            <div class="features">
                <div class="feature">🛍️ Buy & Sell</div>
                <div class="feature">🔒 Secure Escrow</div>
                <div class="feature">📦 Marketplace</div>
                <div class="feature">👥 Social Trading</div>
            </div>
            
            <div class="message" style="text-align: center;">
                <a href="http://localhost:8000" class="button">Start Trading Now</a>
            </div>
            
            <div class="footer">
                <p>&copy; 2026 QuickTrade Metaverse. All rights reserved.</p>
                <p>Commerce. Persistence. Proximity.</p>
            </div>
        </div>
    </body>
    </html>
    """
    
    text_content = f"""
    Welcome to QuickTrade Metaverse, {username}!
    
    You've successfully joined the QuickTrade Metaverse.
    
    Here's what you can do:
    - 🛍️ Buy & Sell items
    - 🔒 Secure Escrow transactions
    - 📦 Browse the Marketplace
    - 👥 Social Trading
    
    Start trading now at: http://localhost:8000
    
    ---
    QuickTrade Metaverse
    Commerce. Persistence. Proximity.
    """
    
    return send_email(
        to=[email],
        subject=subject,
        html_content=html_content,
        text_content=text_content
    )


def send_password_reset_email(email: str, otp_code: str):
    """
    Send password reset email.
    
    Args:
        email (str): Recipient email address
        otp_code (str): OTP code for password reset
        
    Returns:
        dict: Response from Resend API
    """
    return send_otp_email(email, otp_code, purpose="password_reset")


def send_deal_notification_email(email: str, deal_id: str, deal_amount: str, status: str, role: str = "buyer"):
    """
    Send deal notification email.
    
    Args:
        email (str): Recipient email address
        deal_id (str): Deal ID
        deal_amount (str): Deal amount
        status (str): Deal status
        role (str): 'buyer' or 'seller'
        
    Returns:
        dict: Response from Resend API
    """
    subject = f"QuickTrade: Deal {deal_id} - {status.replace('_', ' ').title()}"
    
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{subject}</title>
        <style>
            body {{
                font-family: 'Courier New', monospace;
                background-color: #0a0a0f;
                margin: 0;
                padding: 0;
            }}
            .container {{
                max-width: 600px;
                margin: 0 auto;
                padding: 40px 20px;
                background-color: #1a1a2e;
                border: 1px solid #00ff00;
                border-radius: 10px;
                margin-top: 40px;
            }}
            .header {{
                text-align: center;
                border-bottom: 2px solid #00ff00;
                padding-bottom: 20px;
                margin-bottom: 30px;
            }}
            .logo {{
                color: #00ff00;
                font-size: 24px;
                font-weight: 700;
                text-shadow: 0 0 10px #00ff00;
            }}
            .message {{
                color: #ffffff;
                font-size: 16px;
                line-height: 1.8;
                margin: 20px 0;
            }}
            .status {{
                font-size: 24px;
                font-weight: 700;
                color: #00ff00;
                text-align: center;
                padding: 15px;
                margin: 20px 0;
                background-color: #0a0a0f;
                border: 2px solid #00ff00;
                border-radius: 8px;
            }}
            .button {{
                display: inline-block;
                padding: 12px 30px;
                background-color: #00ff00;
                color: #0a0a0f;
                text-decoration: none;
                border-radius: 6px;
                font-weight: 600;
                margin: 10px 0;
            }}
            .footer {{
                text-align: center;
                color: #6c757d;
                font-size: 12px;
                border-top: 1px solid #2a2a4e;
                padding-top: 20px;
                margin-top: 30px;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div class="logo">⚡ QuickTrade Metaverse</div>
            </div>
            
            <div class="message">
                <h2 style="color: #00ff00;">Deal {deal_id} Update</h2>
                <p>Dear {role.title()},</p>
                <p>Your deal <strong>{deal_id}</strong> has been <strong style="color: #00ff00;">{status.replace('_', ' ')}</strong>.</p>
            </div>
            
            <div class="status">
                Deal Amount: ₦{deal_amount}
            </div>
            
            <div class="message" style="text-align: center;">
                <a href="http://localhost:8000/transactions/deal/{deal_id}/" class="button">View Deal</a>
            </div>
            
            <div class="footer">
                <p>&copy; 2026 QuickTrade Metaverse. All rights reserved.</p>
            </div>
        </div>
    </body>
    </html>
    """
    
    text_content = f"""
    QuickTrade Metaverse - Deal {deal_id} Update
    
    Dear {role.title()},
    
    Your deal {deal_id} has been {status.replace('_', ' ')}.
    
    Deal Amount: ₦{deal_amount}
    
    View deal: http://localhost:8000/transactions/deal/{deal_id}/
    
    ---
    QuickTrade Metaverse
    Commerce. Persistence. Proximity.
    """
    
    return send_email(
        to=[email],
        subject=subject,
        html_content=html_content,
        text_content=text_content
    )


def send_payment_receipt_email(email: str, deal_id: str, amount: str, reference: str, fee: str):
    """
    Send payment receipt email.
    
    Args:
        email (str): Recipient email address
        deal_id (str): Deal ID
        amount (str): Amount paid
        reference (str): Payment reference
        fee (str): Platform fee
        
    Returns:
        dict: Response from Resend API
    """
    subject = f"QuickTrade: Payment Receipt for Deal {deal_id}"
    
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{subject}</title>
        <style>
            body {{
                font-family: 'Courier New', monospace;
                background-color: #0a0a0f;
                margin: 0;
                padding: 0;
            }}
            .container {{
                max-width: 600px;
                margin: 0 auto;
                padding: 40px 20px;
                background-color: #1a1a2e;
                border: 1px solid #00ff00;
                border-radius: 10px;
                margin-top: 40px;
            }}
            .header {{
                text-align: center;
                border-bottom: 2px solid #00ff00;
                padding-bottom: 20px;
                margin-bottom: 30px;
            }}
            .logo {{
                color: #00ff00;
                font-size: 24px;
                font-weight: 700;
                text-shadow: 0 0 10px #00ff00;
            }}
            .receipt {{
                background-color: #0a0a0f;
                padding: 20px;
                border-radius: 8px;
                border: 1px solid #00ff00;
                margin: 20px 0;
            }}
            .receipt-item {{
                display: flex;
                justify-content: space-between;
                padding: 8px 0;
                border-bottom: 1px solid #2a2a4e;
                color: #ffffff;
            }}
            .total {{
                font-size: 20px;
                font-weight: 700;
                color: #00ff00;
                padding-top: 10px;
                border-top: 2px solid #00ff00;
            }}
            .button {{
                display: inline-block;
                padding: 12px 30px;
                background-color: #00ff00;
                color: #0a0a0f;
                text-decoration: none;
                border-radius: 6px;
                font-weight: 600;
                margin: 10px 0;
            }}
            .footer {{
                text-align: center;
                color: #6c757d;
                font-size: 12px;
                border-top: 1px solid #2a2a4e;
                padding-top: 20px;
                margin-top: 30px;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div class="logo">⚡ QuickTrade Metaverse</div>
            </div>
            
            <h2 style="color: #00ff00; text-align: center;">Payment Receipt</h2>
            
            <div class="receipt">
                <div class="receipt-item">
                    <span>Deal ID</span>
                    <span>{deal_id}</span>
                </div>
                <div class="receipt-item">
                    <span>Reference</span>
                    <span>{reference}</span>
                </div>
                <div class="receipt-item">
                    <span>Amount Paid</span>
                    <span>₦{amount}</span>
                </div>
                <div class="receipt-item">
                    <span>Platform Fee</span>
                    <span>₦{fee}</span>
                </div>
                <div class="receipt-item total">
                    <span>Total</span>
                    <span>₦{amount}</span>
                </div>
            </div>
            
            <div class="message" style="text-align: center; color: #ffffff;">
                <p>Thank you for using QuickTrade Metaverse!</p>
                <a href="http://localhost:8000/transactions/deal/{deal_id}/" class="button">View Deal</a>
            </div>
            
            <div class="footer">
                <p>&copy; 2026 QuickTrade Metaverse. All rights reserved.</p>
            </div>
        </div>
    </body>
    </html>
    """
    
    text_content = f"""
    QuickTrade Metaverse - Payment Receipt for Deal {deal_id}
    
    Deal ID: {deal_id}
    Reference: {reference}
    Amount Paid: ₦{amount}
    Platform Fee: ₦{fee}
    Total: ₦{amount}
    
    View deal: http://localhost:8000/transactions/deal/{deal_id}/
    
    Thank you for using QuickTrade Metaverse!
    
    ---
    QuickTrade Metaverse
    Commerce. Persistence. Proximity.
    """
    
    return send_email(
        to=[email],
        subject=subject,
        html_content=html_content,
        text_content=text_content
    )