import base64
import hashlib
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from cryptography.fernet import Fernet
from flask import current_app
from app.models import EmailSetting

def get_fernet_key(secret_key):
    # Derive a 32-byte key from the SECRET_KEY using SHA-256
    key_hash = hashlib.sha256(secret_key.encode()).digest()
    return base64.urlsafe_b64encode(key_hash)

def encrypt_password(password, secret_key):
    if not password:
        return ""
    key = get_fernet_key(secret_key)
    f = Fernet(key)
    return f.encrypt(password.encode()).decode()

def decrypt_password(encrypted_password, secret_key):
    if not encrypted_password:
        return ""
    key = get_fernet_key(secret_key)
    f = Fernet(key)
    return f.decrypt(encrypted_password.encode()).decode()

def send_email_via_smtp(host, port, security, username, password, from_email, recipient_email, msg_string):
    host = host or 'smtp.gmail.com'
    port = port or 587
    security = security or 'STARTTLS'
    
    if security == 'SSL/TLS':
        server = smtplib.SMTP_SSL(host, port, timeout=15)
    else:
        server = smtplib.SMTP(host, port, timeout=15)
        if security == 'STARTTLS':
            server.starttls()
            
    if username and password:
        server.login(username, password)
        
    server.sendmail(from_email or username, recipient_email, msg_string)
    server.quit()

import threading

def _send_email_async(host, port, security, username, password, from_email, recipient_email, msg_string):
    try:
        send_email_via_smtp(host, port, security, username, password, from_email, recipient_email, msg_string)
    except Exception as e:
        print(f"[PWA Email Thread Error]: {e}")

def send_system_email(recipient_email, subject, html_body, attachment_bytes=None, attachment_filename=None, tenant_id='use_current'):
    """
    Sends an email using custom SMTP credentials stored securely in the database.
    If SMTP settings are not configured or fail, falls back to Developer SMTP if enabled.
    """
    import os
    from datetime import datetime
    
    # Log all emails to a local file for audit / simulation fallback
    try:
        log_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        log_file = os.path.join(log_dir, 'diagnostics', 'emails_sent.log')
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        with open(log_file, 'a', encoding='utf-8') as lf:
            lf.write(f"\n========================================\n")
            lf.write(f"TIMESTAMP: {datetime.now().isoformat()}\n")
            lf.write(f"TO: {recipient_email}\n")
            lf.write(f"SUBJECT: {subject}\n")
            lf.write(f"BODY:\n{html_body}\n")
            lf.write(f"========================================\n")
    except Exception as le:
        print(f"Failed to log email: {le}")

    # Fetch configurations from the database
    if tenant_id == 'use_current':
        from app.models import get_current_tenant_id
        target_tenant_id = get_current_tenant_id()
    else:
        target_tenant_id = tenant_id
        
    from app.models import Tenant, EmailSetting
    
    # Check if fallback is enabled for this tenant
    fallback_enabled = True
    if target_tenant_id:
        tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(target_tenant_id)
        if tenant:
            fallback_enabled = tenant.smtp_fallback_enabled
            
    # Try fetching tenant-specific config
    config = None
    if target_tenant_id:
        config = EmailSetting.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=target_tenant_id).first()
        
    from app.models import db, Tenant, EmailSetting
    
    used_fallback = False
    if not config and fallback_enabled:
        config = EmailSetting.query.execution_options(skip_tenant_filter=True).filter(EmailSetting.tenant_id == None).first()
        if not config:
            # Lazy seed default developer SMTP configuration
            secret_key = current_app.config['SECRET_KEY']
            config = EmailSetting(
                tenant_id=None,
                gmail_id='clusterfms@gmail.com',
                app_password=encrypt_password('rgin bvyx wozv gfrt', secret_key),
                sender_name='Cluster FMS',
                smtp_host='smtp.gmail.com',
                smtp_port=587,
                smtp_security='STARTTLS',
                smtp_username='clusterfms@gmail.com',
                smtp_password=encrypt_password('rgin bvyx wozv gfrt', secret_key),
                from_name='Cluster FMS',
                from_email='clusterfms@gmail.com'
            )
            db.session.add(config)
            db.session.commit()
        used_fallback = True
        
    if not config:
        print("System SMTP settings are not configured. Logged email to emails_sent.log fallback.")
        return
        
    secret_key = current_app.config['SECRET_KEY']
    
    host = config.smtp_host or 'smtp.gmail.com'
    port = config.smtp_port or 587
    security = config.smtp_security or 'STARTTLS'
    username = config.smtp_username or config.gmail_id
    from_name = config.from_name or config.sender_name
    from_email = config.from_email or config.gmail_id
    
    password = ""
    if config.smtp_password:
        try:
            password = decrypt_password(config.smtp_password, secret_key)
        except Exception:
            pass
    if not password and config.app_password:
        try:
            password = decrypt_password(config.app_password, secret_key)
        except Exception:
            pass

    # Try sending with primary credentials
    try:
        msg = MIMEMultipart()
        msg['From'] = f"{from_name} <{from_email}>"
        msg['To'] = recipient_email
        msg['Subject'] = subject
        msg.attach(MIMEText(html_body, 'html'))
        
        if attachment_bytes and attachment_filename:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(attachment_bytes)
            encoders.encode_base64(part)
            part.add_header('Content-Disposition', f'attachment; filename="{attachment_filename}"')
            msg.attach(part)
            
        msg_string = msg.as_string()
        
        # We perform a quick test/dispatch
        is_vercel = bool(os.environ.get('VERCEL') or os.environ.get('VERCEL_ENV'))
        if is_vercel:
            send_email_via_smtp(host, port, security, username, password, from_email, recipient_email, msg_string)
        else:
            email_thread = threading.Thread(
                target=_send_email_async,
                args=(host, port, security, username, password, from_email, recipient_email, msg_string)
            )
            email_thread.daemon = True
            email_thread.start()
    except Exception as e:
        print(f"Error sending email with primary SMTP: {e}")
        # Try fallback if enabled
        if fallback_enabled and not used_fallback:
            print("Primary SMTP failed. Falling back to Developer SMTP...")
            dev_config = EmailSetting.query.execution_options(skip_tenant_filter=True).filter(EmailSetting.tenant_id == None).first()
            if dev_config:
                dev_host = dev_config.smtp_host or 'smtp.gmail.com'
                dev_port = dev_config.smtp_port or 587
                dev_security = dev_config.smtp_security or 'STARTTLS'
                dev_username = dev_config.smtp_username or dev_config.gmail_id
                dev_from_name = dev_config.from_name or dev_config.sender_name
                dev_from_email = dev_config.from_email or dev_config.gmail_id
                
                dev_password = ""
                if dev_config.smtp_password:
                    try:
                        dev_password = decrypt_password(dev_config.smtp_password, secret_key)
                    except Exception:
                        pass
                if not dev_password and dev_config.app_password:
                    try:
                        dev_password = decrypt_password(dev_config.app_password, secret_key)
                    except Exception:
                        pass
                try:
                    msg = MIMEMultipart()
                    msg['From'] = f"{dev_from_name} <{dev_from_email}>"
                    msg['To'] = recipient_email
                    msg['Subject'] = subject
                    msg.attach(MIMEText(html_body, 'html'))
                    
                    if attachment_bytes and attachment_filename:
                        part = MIMEBase('application', 'octet-stream')
                        part.set_payload(attachment_bytes)
                        encoders.encode_base64(part)
                        part.add_header('Content-Disposition', f'attachment; filename="{attachment_filename}"')
                        msg.attach(part)
                        
                    msg_string = msg.as_string()
                    
                    if is_vercel:
                        send_email_via_smtp(dev_host, dev_port, dev_security, dev_username, dev_password, dev_from_email, recipient_email, msg_string)
                    else:
                        email_thread = threading.Thread(
                            target=_send_email_async,
                            args=(dev_host, dev_port, dev_security, dev_username, dev_password, dev_from_email, recipient_email, msg_string)
                        )
                        email_thread.daemon = True
                        email_thread.start()
                except Exception as dev_err:
                    print(f"Developer SMTP fallback failed: {dev_err}")


def send_password_reset_email(user_obj, temp_pwd):
    # Fetch details for the email body
    society_name = ""
    if user_obj.tenant:
        society_name = user_obj.tenant.society_name or user_obj.tenant.name
    else:
        society_name = "Global System"
        
    mobile = "-"
    if user_obj.resident and user_obj.resident.mobile:
        mobile = user_obj.resident.mobile
    elif user_obj.username.isdigit():
        mobile = user_obj.username
    
    subject = "Password Reset Details - Cluster FMS"
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #e2e8f0; border-radius: 10px;">
        <h2 style="color: #0284c7; margin-bottom: 20px;">Password Recovery Details</h2>
        <p>Dear User,</p>
        <p>Your password has been successfully reset. Please find your updated login credentials below:</p>
        
        <table style="width: 100%; border-collapse: collapse; margin: 20px 0;">
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; font-weight: bold; color: #64748b; width: 40%;">Society ID:</td>
                <td style="padding: 10px 0; color: #0f172a;">{user_obj.tenant_id if user_obj.tenant_id else 'Global'}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; font-weight: bold; color: #64748b;">Society Name:</td>
                <td style="padding: 10px 0; color: #0f172a;">{society_name}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; font-weight: bold; color: #64748b;">Username:</td>
                <td style="padding: 10px 0; color: #0f172a;">{user_obj.username}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; font-weight: bold; color: #64748b;">Mobile:</td>
                <td style="padding: 10px 0; color: #0f172a;">{mobile}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; font-weight: bold; color: #64748b;">Email:</td>
                <td style="padding: 10px 0; color: #0f172a;">{user_obj.email}</td>
            </tr>
            <tr style="border-bottom: 1px solid #e2e8f0;">
                <td style="padding: 10px 0; font-weight: bold; color: #64748b;">Password (Updated):</td>
                <td style="padding: 10px 0; font-weight: bold; color: #0284c7;">{temp_pwd}</td>
            </tr>
        </table>
        
        <p style="color: #64748b; font-size: 0.9rem; margin-top: 25px;">Please use these credentials to sign in and update your password under Settings immediately.</p>
        
        <hr style="border: 0; border-top: 1px solid #e2e8f0; margin: 25px 0;">
        
        <p style="margin-bottom: 5px; color: #0f172a;">Thanks & Regards,</p>
        <p style="font-weight: bold; color: #0284c7; margin-top: 0;">Cluster FMS Team</p>
    </div>
    """
    send_system_email(user_obj.email, subject, html_body, tenant_id=None)


