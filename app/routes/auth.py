from flask import Blueprint, render_template, redirect, url_for, flash, request, session, jsonify, abort, current_app
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.security import check_password_hash, generate_password_hash
from app.models import db, User, AuditLog, EmailSetting, AppSetting
from app.forms import LoginForm, ChangePasswordForm, AdminResetPasswordForm
from datetime import datetime
from app import csrf

auth_bp = Blueprint('auth', __name__)

import threading

def _log_activity_async(app, user_id, username, action, ip_address, details):
    with app.app_context():
        try:
            log = AuditLog(
                user_id=user_id,
                username=username,
                action=action,
                ip_address=ip_address,
                details=details
            )
            db.session.add(log)
            db.session.commit()
        except Exception as e:
            print(f"Error writing async audit log: {e}")
            db.session.rollback()
        finally:
            db.session.remove()

def log_activity(action, details=None):
    """Utility to log activity in the AuditLog table asynchronously in a background thread."""
    try:
        ip_addr = None
        if request:
            try:
                ip_addr = request.headers.get('X-Forwarded-For', request.remote_addr)
            except Exception:
                pass
                
        user_id = None
        username = 'Anonymous'
        if current_user and current_user.is_authenticated:
            user_id = current_user.id
            username = current_user.username
        elif request:
            try:
                username = request.form.get('username', 'Anonymous')
            except Exception:
                pass
                
        app = current_app._get_current_object()
        threading.Thread(
            target=_log_activity_async,
            args=(app, user_id, username, action, ip_addr, details),
            daemon=True
        ).start()
    except Exception as e:
        print(f"Error initiating async audit log: {e}")

@auth_bp.route('/login', methods=['GET', 'POST'])
@csrf.exempt
def login():
    if current_user.is_authenticated:
        if request.headers.get('Accept') == 'application/json' or request.headers.get('Content-Type') == 'application/json':
            res_name = current_user.resident.name if current_user.resident else current_user.username
            return jsonify({
                'success': True, 
                'role': current_user.role, 
                'username': current_user.username,
                'name': res_name,
                'email': current_user.email,
                'profile_picture': current_user.profile_picture
            })
        return redirect(url_for('main.dashboard'))
    
    # Prefill values from query params (used by developer login-as redirect)
    prefill_tenant_id = request.args.get('tenant_id', '')
    prefill_username = request.args.get('username', '')
    dev_token = request.args.get('dev_token', '')
    
    form = LoginForm()

    if form.validate_on_submit():
        user = User.query.execution_options(skip_tenant_filter=True).filter_by(
            username=form.username.data,
            tenant_id=form.tenant_id.data
        ).first()

        if user and user.status == 'Suspended':
            flash('Your account has been suspended. Please contact administration.', 'danger')
            return render_template('login.html', form=form)
            
        if user and user.tenant_id:
            from app.models import Tenant
            tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(user.tenant_id)
            if tenant and tenant.status in ('Suspended', 'Inactive', 'Expired') and getattr(user, 'role', '').strip().lower() != 'developer':
                flash('Your society portal is suspended or expired. Please contact administration.', 'danger')
                return render_template('login.html', form=form)

        # Prohibit developer role logins from the tenant portal
        if user and getattr(user, 'role', '').strip().lower() in ('developer', 'sub-developer'):
            flash('Invalid username or password.', 'danger')
            return render_template('login.html', form=form)
        
        # Check for developer login-as token (password bypass)
        submitted_token = form.password.data
        token_valid = False
        if submitted_token and submitted_token.startswith('devtoken:'):
            actual_token = submitted_token[len('devtoken:'):]
            try:
                from itsdangerous import URLSafeTimedSerializer
                s = URLSafeTimedSerializer(current_app.secret_key)
                token_data = s.loads(actual_token, salt='dev-login-as', max_age=300)  # 5 min expiry
                if user and token_data.get('user_id') == user.id:
                    token_valid = True
            except Exception:
                pass
            
        if user and (token_valid or check_password_hash(user.password_hash, form.password.data)):
            login_user(user)
            session.permanent = True
            log_activity('Login Success', f"Role: {user.role}")
            flash(f'Welcome back, {user.username}!', 'success')
            next_page = request.args.get('next')
            if next_page:
                return redirect(next_page)
            if user.role == 'Security Guard':
                return redirect(url_for('visitor.gate_console'))
            return redirect(url_for('main.dashboard'))
        else:
            log_activity('Login Failed', f"Attempted username: {form.username.data}")
            flash('Invalid username or password.', 'danger')
            
    elif request.method == 'POST':
        # API login fallback (e.g. from Flutter mobile client without CSRF token)
        username = request.form.get('username')
        password = request.form.get('password')
        tenant_id = request.form.get('tenant_id')
        
        try:
            tenant_id = int(tenant_id) if tenant_id else None
        except ValueError:
            tenant_id = None
            
        if username and password and tenant_id:
            user = User.query.execution_options(skip_tenant_filter=True).filter_by(
                username=username,
                tenant_id=tenant_id
            ).first()

            if user and user.status == 'Suspended':
                return jsonify({'success': False, 'message': 'Your account has been suspended.'}), 403
            
            if user and user.tenant_id:
                from app.models import Tenant
                tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(user.tenant_id)
                if tenant and tenant.status in ('Suspended', 'Inactive', 'Expired') and getattr(user, 'role', '').strip().lower() != 'developer':
                    return jsonify({'success': False, 'message': 'Your society portal is suspended or expired.'}), 403

            # Prohibit developer role logins from the tenant portal
            if user and getattr(user, 'role', '').strip().lower() in ('developer', 'sub-developer'):
                return jsonify({'success': False, 'message': 'Invalid username or password.'}), 401
                
            if user and check_password_hash(user.password_hash, password):
                login_user(user)
                session.permanent = True
                log_activity('Login Success (API)', f"Role: {user.role}")
                res_name = user.resident.name if user.resident else user.username
                response = {
                    'success': True,
                    'role': user.role,
                    'username': user.username,
                    'name': res_name,
                    'email': user.email,
                    'profile_picture': user.profile_picture
                }
                if user.role == 'Security Guard':
                    response['redirect'] = url_for('visitor.gate_console')
                return jsonify(response)
            else:
                log_activity('Login Failed (API)', f"Attempted username: {username}")
                return jsonify({'success': False, 'message': 'Invalid username or password.'}), 401
            
    return render_template('login.html', form=form,
                           prefill_tenant_id=prefill_tenant_id,
                           prefill_username=prefill_username,
                           dev_token=dev_token)

@auth_bp.route('/logout')
@login_required
def logout():
    is_dev = current_user.is_authenticated and current_user.role in ('Developer', 'Sub-Developer')
    log_activity('Logout')
    logout_user()
    session.clear()
    flash('You have been logged out successfully.', 'info')
    if is_dev:
        return redirect(url_for('developer.developer_login'))
    return redirect(url_for('auth.login'))

@auth_bp.route('/change-password', methods=['GET', 'POST'])
@login_required
def change_password():
    return redirect(url_for('auth.settings'))

@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        tenant_id_raw = request.form.get('tenant_id')
        
        tenant_id = None
        if tenant_id_raw:
            try:
                tenant_id = int(tenant_id_raw)
            except ValueError:
                pass
                
        # If running on subdomain and no tenant_id was manually entered, fallback to resolved tenant
        if not tenant_id and g.tenant_id:
            tenant_id = g.tenant_id

        # Query using both credentials and tenant_id (bypassing tenant filter to avoid load listener 403s)
        user_id = db.session.query(User.id).execution_options(skip_tenant_filter=True).filter_by(
            username=username, 
            email=email,
            tenant_id=tenant_id
        ).scalar()
        
        if user_id:
            # Fetch the user instance (bypassing tenant filter to commit changes)
            user_obj = User.query.execution_options(skip_tenant_filter=True).get(user_id)
            if user_obj:
                log_activity('Password Reset Requested', f"For user: {username}")
                # Generate a role-based temporary password with random 4-digit suffix
                import random
                rand_suffix = random.randint(1000, 9999)
                if not user_obj.tenant_id:
                    temp_pwd = f"System@{rand_suffix}"
                elif user_obj.role in ('users',):
                    temp_pwd = f"Resident@{rand_suffix}"
                else:
                    temp_pwd = f"Admin@{rand_suffix}"
                
                user_obj.password_hash = generate_password_hash(temp_pwd)
                db.session.commit()
                
                # Send the email via Developer SMTP (tenant_id=None) using the helper
                from app.utils.email import send_password_reset_email
                send_password_reset_email(user_obj, temp_pwd)
                
                flash('A temporary password has been sent to your registered email address. Please check your inbox.', 'success')
            else:
                flash('Failed to reset password. Please try again.', 'danger')
            return redirect(url_for('auth.login'))
        else:
            flash('No matching Tenant ID, username, and email found.', 'danger')
    return render_template('forgot_password.html')

@auth_bp.route('/login-history')
@login_required
def login_history():
    return render_template('login_history.html')


@auth_bp.route('/login-history/data')
@login_required
def login_history_data():
    from sqlalchemy import or_
    
    # DataTables server-side parameters
    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()
    
    # Base query for current user
    query = AuditLog.query.filter(
        AuditLog.username == current_user.username,
        AuditLog.action.in_(['Login Success', 'Login Failed', 'Logout'])
    )
    
    total_records = query.count()
    
    # Apply search filter
    if search_value:
        search_pattern = f'%{search_value}%'
        query = query.filter(
            or_(
                AuditLog.action.ilike(search_pattern),
                AuditLog.ip_address.ilike(search_pattern),
                AuditLog.details.ilike(search_pattern)
            )
        )
        
    filtered_count = query.count()
    
    # Sorting
    order_col_idx = request.args.get('order[0][column]', 0, type=int)
    order_dir = request.args.get('order[0][dir]', 'desc')
    
    col_map = {
        0: AuditLog.timestamp,
        1: AuditLog.action,
        2: AuditLog.ip_address,
        3: AuditLog.details
    }
    sort_col = col_map.get(order_col_idx, AuditLog.timestamp)
    if order_dir == 'asc':
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())
        
    # Pagination
    logs = query.offset(start).limit(length).all()
    
    data = []
    for log in logs:
        data.append({
            'timestamp': log.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
            'action': log.action,
            'ip_address': log.ip_address or '0.0.0.0',
            'details': log.details or 'N/A'
        })
        
    return jsonify({
        'draw': draw,
        'recordsTotal': total_records,
        'recordsFiltered': filtered_count,
        'data': data
    })


@auth_bp.route('/settings', methods=['GET'])
@login_required
def settings():
    change_form = ChangePasswordForm(prefix='own')
    reset_form = AdminResetPasswordForm(prefix='reset')

    # Populate users: Super Admin sees all; Admin sees only 'users' role; regular users see none
    if current_user.role == 'SUPER ADMIN':
        users = User.query.filter(
            User.is_active == True,
            User.id != current_user.id
        ).order_by(User.role, User.username).all()
    elif current_user.role == 'admin':
        users = User.query.filter(
            User.is_active == True,
            User.role == 'users'
        ).order_by(User.username).all()
    else:
        users = []

    reset_form.user_id.choices = [(u.id, f"{u.username} ({u.role})") for u in users]

    active_tab = request.args.get('active_tab', 'change_password')
    email_config = None
    decrypted_password = ""
    if current_user.role == 'SUPER ADMIN':
        from app.utils.email import decrypt_password
        email_config = EmailSetting.query.first()
        if email_config:
            try:
                decrypted_password = decrypt_password(email_config.smtp_password or email_config.app_password, current_app.config['SECRET_KEY'])
            except Exception:
                decrypted_password = ""

    # Timezone setting — Super Admin only
    timezone_setting = None
    if current_user.role == 'SUPER ADMIN':
        tz_row = AppSetting.query.filter_by(key='system_timezone').first()
        timezone_setting = tz_row.value if tz_row else 'Asia/Kolkata'

    # Fetch tenant for fallback email checkbox
    tenant = None
    if current_user.role == 'SUPER ADMIN' and current_user.tenant_id:
        from app.models import Tenant
        tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(current_user.tenant_id)

    return render_template('settings/index.html',
                           change_form=change_form,
                           reset_form=reset_form,
                           users=users,
                           active_tab=active_tab,
                           email_config=email_config,
                           decrypted_password=decrypted_password,
                           timezone_setting=timezone_setting,
                           tenant=tenant)


# Timezone Setting — Super Admin Only
@auth_bp.route('/settings/timezone', methods=['POST'])
@login_required
def settings_timezone():
    if current_user.role != 'SUPER ADMIN':
        abort(403)
    tz = request.form.get('system_timezone', 'Asia/Kolkata').strip()
    # Validate it is a real timezone
    try:
        import pytz
        pytz.timezone(tz)
    except Exception:
        flash('Invalid timezone selected.', 'danger')
        return redirect(url_for('auth.settings', active_tab='timezone_settings'))
    row = AppSetting.query.filter_by(key='system_timezone').first()
    if not row:
        row = AppSetting(key='system_timezone', value=tz)
        db.session.add(row)
    else:
        row.value = tz
    db.session.commit()
    log_activity('Update Timezone', f"System timezone changed to: {tz}")
    flash(f'System timezone updated to {tz}.', 'success')
    return redirect(url_for('auth.settings', active_tab='timezone_settings'))


@auth_bp.route('/settings/rwa-name', methods=['POST'])
@login_required
def settings_rwa_name():
    # Society name can only be changed by platform developers
    flash('Only platform developers can set or change the society/RWA name.', 'danger')
    return redirect(url_for('auth.settings', active_tab='rwa_settings'))


@auth_bp.route('/settings/email-config', methods=['POST'])
@login_required
def settings_email_config():
    if current_user.role != 'SUPER ADMIN':
        abort(403)
        
    use_default_smtp = request.form.get('use_default_smtp') == 'on'
    
    # Link to Developer -> SMTP Fallback toggle on the tenant object
    if current_user.tenant_id:
        from app.models import Tenant
        tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(current_user.tenant_id)
        if tenant:
            tenant.smtp_fallback_enabled = use_default_smtp
            db.session.commit()
            
    # If the request is an AJAX quick sync toggle request, return success immediately
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({
            'success': True,
            'smtp_fallback_enabled': use_default_smtp,
            'message': f"Default SMTP {'enabled' if use_default_smtp else 'disabled'} successfully."
        })

    if use_default_smtp:
        flash('Default SMTP settings active.', 'success')
        return redirect(url_for('auth.settings', active_tab='email_settings'))
            
    smtp_host = request.form.get('smtp_host')
    smtp_port = request.form.get('smtp_port', type=int)
    smtp_security = request.form.get('smtp_security')
    smtp_username = request.form.get('smtp_username')
    smtp_password = request.form.get('smtp_password')
    from_name = request.form.get('from_name')
    from_email = request.form.get('from_email')
    
    if not use_default_smtp:
        if not smtp_host or not smtp_port or not smtp_security or not smtp_username or not from_name or not from_email:
            flash('All SMTP configuration fields are required except password.', 'danger')
            return redirect(url_for('auth.settings', active_tab='email_settings'))
        
    from app.utils.email import encrypt_password
    secret_key = current_app.config['SECRET_KEY']
    
    email_config = EmailSetting.query.first()
    if not email_config:
        email_config = EmailSetting(
            gmail_id=smtp_username,
            app_password=encrypt_password(smtp_password or '', secret_key) if smtp_password else '',
            sender_name=from_name,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_security=smtp_security,
            smtp_username=smtp_username,
            smtp_password=encrypt_password(smtp_password or '', secret_key) if smtp_password else '',
            from_name=from_name,
            from_email=from_email,
            created_by=current_user.id
        )
        db.session.add(email_config)
    else:
        email_config.gmail_id = smtp_username
        email_config.sender_name = from_name
        email_config.smtp_host = smtp_host
        email_config.smtp_port = smtp_port
        email_config.smtp_security = smtp_security
        email_config.smtp_username = smtp_username
        if smtp_password:
            email_config.smtp_password = encrypt_password(smtp_password, secret_key)
            email_config.app_password = encrypt_password(smtp_password, secret_key)
        email_config.from_name = from_name
        email_config.from_email = from_email
        email_config.updated_by = current_user.id
        
    db.session.commit()
    log_activity('Update SMTP Settings', f"Configured SMTP for: {smtp_username}")
    flash('SMTP configurations updated successfully.', 'success')
    return redirect(url_for('auth.settings', active_tab='email_settings'))

@auth_bp.route('/settings/email-config/test', methods=['POST'])
@login_required
def test_tenant_smtp():
    if current_user.role != 'SUPER ADMIN':
        abort(403)
        
    use_default_smtp = request.form.get('use_default_smtp') == 'on'
    recipient_email = request.form.get('recipient_email') or current_user.email
    message_body = request.form.get('message_body') or "This is a test email sent from the RWA SMTP configuration settings page."
    
    from app.utils.email import decrypt_password, send_email_via_smtp, encrypt_password
    secret_key = current_app.config['SECRET_KEY']
    
    if use_default_smtp:
        # Load developer fallback settings
        dev_config = EmailSetting.query.execution_options(skip_tenant_filter=True).filter(EmailSetting.tenant_id == None).first()
        if not dev_config:
            # Lazy seed default developer SMTP configuration
            dev_config = EmailSetting(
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
                from_email='clusterfms@gmail.com',
                created_by=current_user.id
            )
            db.session.add(dev_config)
            db.session.commit()
            
        smtp_host = dev_config.smtp_host or 'smtp.gmail.com'
        smtp_port = dev_config.smtp_port or 587
        smtp_security = dev_config.smtp_security or 'STARTTLS'
        smtp_username = dev_config.smtp_username or dev_config.gmail_id
        from_name = dev_config.from_name or dev_config.sender_name
        from_email = dev_config.from_email or dev_config.gmail_id
        
        smtp_password = ""
        if dev_config.smtp_password:
            try:
                smtp_password = decrypt_password(dev_config.smtp_password, secret_key)
            except Exception:
                pass
        if not smtp_password and dev_config.app_password:
            try:
                smtp_password = decrypt_password(dev_config.app_password, secret_key)
            except Exception:
                pass
    else:
        smtp_host = request.form.get('smtp_host')
        smtp_port = request.form.get('smtp_port', type=int)
        smtp_security = request.form.get('smtp_security')
        smtp_username = request.form.get('smtp_username')
        smtp_password = request.form.get('smtp_password')
        from_name = request.form.get('from_name')
        from_email = request.form.get('from_email')
        
        if not smtp_password:
            existing = EmailSetting.query.first()
            if existing and existing.smtp_password:
                try:
                    smtp_password = decrypt_password(existing.smtp_password, secret_key)
                except Exception:
                    pass
            elif existing and existing.app_password:
                try:
                    smtp_password = decrypt_password(existing.app_password, secret_key)
                except Exception:
                    pass
                    
    try:
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText
        
        msg = MIMEMultipart()
        msg['From'] = f"{from_name} <{from_email}>"
        msg['To'] = recipient_email
        msg['Subject'] = "Cluster FMS - SMTP Test Connection"
        
        html_body = f"""
        <h3>SMTP Connection Test Success!</h3>
        <p>{message_body}</p>
        <p><strong>Configured Settings:</strong></p>
        <ul>
            <li>Host: {smtp_host}</li>
            <li>Port: {smtp_port}</li>
            <li>Security: {smtp_security}</li>
            <li>Username: {smtp_username}</li>
            <li>From Email: {from_email}</li>
            <li>Gateway Mode: {'Default Developer SMTP (Fallback)' if use_default_smtp else 'Custom SMTP'}</li>
        </ul>
        <p>If you received this email, the SMTP settings are configured correctly!</p>
        """
        msg.attach(MIMEText(html_body, 'html'))
        msg_string = msg.as_string()
        
        send_email_via_smtp(smtp_host, smtp_port, smtp_security, smtp_username, smtp_password, from_email, recipient_email, msg_string)
        return jsonify({'success': True, 'message': f'SMTP Connection Test successful! Check {recipient_email}.'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'SMTP Connection Test failed: {str(e)}'}), 400


@auth_bp.route('/settings/change-own-password', methods=['POST'])
@login_required
def settings_change_own_password():
    change_form = ChangePasswordForm(prefix='own')
    reset_form = AdminResetPasswordForm(prefix='reset')

    if current_user.role == 'SUPER ADMIN':
        users = User.query.filter(User.is_active == True, User.id != current_user.id).order_by(User.role, User.username).all()
    elif current_user.role == 'admin':
        users = User.query.filter(User.is_active == True, User.role == 'users').order_by(User.username).all()
    else:
        users = []
    reset_form.user_id.choices = [(u.id, f"{u.username} ({u.role})") for u in users]

    if change_form.validate_on_submit():
        if check_password_hash(current_user.password_hash, change_form.old_password.data):
            current_user.password_hash = generate_password_hash(change_form.new_password.data)
            db.session.commit()
            log_activity('Change Own Password', 'Via Settings page')
            flash('Your password has been updated successfully!', 'success')
            return redirect(url_for('auth.settings'))
        else:
            flash('Incorrect current password. Please try again.', 'danger')

    return render_template('settings/index.html',
                           change_form=change_form,
                           reset_form=reset_form,
                           users=users,
                           active_tab='change_password')


@auth_bp.route('/settings/reset-user-password', methods=['POST'])
@login_required
def settings_reset_user_password():
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        flash('Access denied.', 'danger')
        return redirect(url_for('main.dashboard'))

    change_form = ChangePasswordForm(prefix='own')
    reset_form = AdminResetPasswordForm(prefix='reset')

    if current_user.role == 'SUPER ADMIN':
        users = User.query.filter(User.is_active == True, User.id != current_user.id).order_by(User.role, User.username).all()
    else:
        users = User.query.filter(User.is_active == True, User.role == 'users').order_by(User.username).all()
    reset_form.user_id.choices = [(u.id, f"{u.username} ({u.role})") for u in users]

    if reset_form.validate_on_submit():
        target_user = db.session.get(User, reset_form.user_id.data)
        if not target_user or not target_user.is_active or target_user.tenant_id != current_user.tenant_id or target_user.role in ('Developer', 'Sub-Developer'):
            flash('User not found or access denied.', 'danger')
            return redirect(url_for('auth.settings'))

        # Security: admin can only reset 'users' role
        if current_user.role == 'admin' and target_user.role != 'users':
            flash('Admins can only reset passwords for resident users.', 'danger')
            return redirect(url_for('auth.settings'))

        target_user.password_hash = generate_password_hash(reset_form.new_password.data)
        db.session.commit()
        log_activity('Admin Reset Password', f"Reset password for user: {target_user.username} ({target_user.role})")
        flash(f"Password for '{target_user.username}' has been reset successfully!", 'success')
        return redirect(url_for('auth.settings'))
    else:
        flash('Please correct the errors in the form.', 'danger')

    return render_template('settings/index.html',
                           change_form=change_form,
                           reset_form=reset_form,
                           users=users,
                           active_tab='user_management')


@auth_bp.route('/settings/profile-picture', methods=['POST'])
@csrf.exempt
@login_required
def upload_profile_picture():
    import os
    is_api = 'application/json' in request.headers.get('Accept', '') or request.form.get('is_api') == 'true'
    
    if 'profile_pic' not in request.files:
        msg = 'No file part'
        if is_api:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, 'danger')
        return redirect(url_for('auth.settings', active_tab='profile_picture'))
    
    file = request.files['profile_pic']
    if file.filename == '':
        msg = 'No selected file'
        if is_api:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, 'danger')
        return redirect(url_for('auth.settings', active_tab='profile_picture'))
        
    if file:
        allowed_extensions = {'.jpg', '.jpeg', '.png', '.webp'}
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in allowed_extensions:
            msg = 'Invalid file format. Only JPG, JPEG, PNG, and WebP are allowed.'
            if is_api:
                return jsonify({'success': False, 'message': msg}), 400
            flash(msg, 'danger')
            return redirect(url_for('auth.settings', active_tab='profile_picture'))
            
        try:
            from PIL import Image, ImageOps
            # Read from file stream
            img = Image.open(file.stream)
            
            # Auto-orient using EXIF transpose
            img = ImageOps.exif_transpose(img)
            
            # Crop to square (1:1 aspect ratio)
            w, h = img.size
            if w > h:
                left = (w - h) // 2
                right = left + h
                top = 0
                bottom = h
            else:
                left = 0
                right = w
                top = (h - w) // 2
                bottom = top + w
            img = img.crop((left, top, right, bottom))
            
            # Resize to 300x300 for optimal thumbnail size
            img = img.resize((300, 300), Image.Resampling.LANCZOS)
            
            # Convert to RGB if RGBA/LA (since JPEG doesn't support transparency)
            if img.mode in ('RGBA', 'LA'):
                background = Image.new('RGB', img.size, (255, 255, 255))
                background.paste(img, mask=img.split()[3])
                img = background
            elif img.mode != 'RGB':
                img = img.convert('RGB')
                
            # Create uploads directory if not exists
            upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'profile_pics')
            os.makedirs(upload_dir, exist_ok=True)
            
            # Standardized filename with timestamp to prevent browser caching issues
            import time
            filename = f"profile_{current_user.id}_{int(time.time())}.jpg"
            filepath = os.path.join(upload_dir, filename)
            
            # Clean up old profile picture file if exists to prevent disk clutter
            if current_user.profile_picture:
                old_filepath = os.path.join(upload_dir, current_user.profile_picture)
                if os.path.exists(old_filepath):
                    try:
                        os.remove(old_filepath)
                    except Exception as e:
                        current_app.logger.error(f"Failed to delete old file {old_filepath}: {e}")
            
            # Save optimized JPEG (under 30kb typically)
            img.save(filepath, 'JPEG', quality=85, optimize=True)
            
            # Update database
            current_user.profile_picture = filename
            if current_user.resident:
                current_user.resident.profile_photo = filename
                
            db.session.commit()
            log_activity('Upload Profile Picture', 'Successfully uploaded and optimized profile picture')
            
            if is_api:
                return jsonify({
                    'success': True,
                    'message': 'Profile picture updated successfully!',
                    'profile_picture': filename
                })
                
            flash('Profile picture updated successfully!', 'success')
            
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error uploading profile picture: {e}")
            msg = f"An error occurred while processing the image: {str(e)}"
            if is_api:
                return jsonify({'success': False, 'message': msg}), 500
            flash(msg, 'danger')
            
    if is_api:
        return jsonify({'success': False, 'message': 'Unknown upload failure'}), 500
    return redirect(url_for('auth.settings', active_tab='profile_picture'))


@auth_bp.route('/settings/profile-picture/delete', methods=['POST'])
@csrf.exempt
@login_required
def delete_profile_picture():
    import os
    try:
        if current_user.profile_picture:
            upload_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'profile_pics')
            filepath = os.path.join(upload_dir, current_user.profile_picture)
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception as e:
                    current_app.logger.error(f"Failed to delete file {filepath}: {e}")
            
            current_user.profile_picture = None
            if current_user.resident:
                current_user.resident.profile_photo = None
                
            db.session.commit()
            log_activity('Delete Profile Picture', 'Successfully removed profile picture')
            flash('Profile picture removed successfully!', 'success')
        else:
            flash('No profile picture to remove.', 'info')
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error deleting profile picture: {e}")
        flash('An error occurred. Please try again.', 'danger')
        
    return redirect(url_for('auth.settings', active_tab='profile_picture'))


@auth_bp.route('/debug-init')
def debug_init():
    from app.routes.developer import check_developer
    check_developer()
    from app.models import db, User, Tenant
    from werkzeug.security import generate_password_hash, check_password_hash as wk_check
    
    output = []
    output.append("=== DEVELOPER LOGIN AUDIT ===\n")
    
    # 1. Show all users in DB
    try:
        all_users = User.query.execution_options(skip_tenant_filter=True).all()
        output.append(f"Total users in DB: {len(all_users)}")
        for u in all_users:
            output.append(f"  - ID:{u.id} | username:'{u.username}' | role:'{u.role}' | tenant_id:{u.tenant_id} | status:{u.status} | is_active:{u.is_active}")
    except Exception as e:
        output.append(f"Error listing users: {e}")
    
    # 2. Search for developer
    output.append("\n--- Developer user search ---")
    dev = None
    try:
        dev = User.query.execution_options(skip_tenant_filter=True).filter_by(username='developer').first()
        if dev:
            output.append(f"Found by username='developer': ID={dev.id}, role='{dev.role}', tenant_id={dev.tenant_id}")
            output.append(f"  password_hash: {dev.password_hash[:60]}...")
            output.append(f"  check_password_hash('developer123'): {wk_check(dev.password_hash, 'developer123')}")
        else:
            output.append("NOT FOUND by username='developer'")
    except Exception as e:
        output.append(f"Error searching: {e}")
    
    dev_by_role = None
    try:
        dev_by_role = User.query.execution_options(skip_tenant_filter=True).filter_by(role='Developer').first()
        if dev_by_role:
            output.append(f"Found by role='Developer': ID={dev_by_role.id}, username='{dev_by_role.username}'")
        else:
            output.append("NOT FOUND by role='Developer'")
    except Exception as e:
        output.append(f"Error searching by role: {e}")
    
    # 3. Force create or reset
    output.append("\n--- Force create/reset ---")
    try:
        if not dev:
            new_hash = generate_password_hash('developer123')
            dev = User(
                username='developer',
                email='clusterfms@gmail.com',
                password_hash=new_hash,
                role='Developer',
                status='Active'
            )
            # Explicitly prevent before_insert from touching tenant_id
            dev.tenant_id = None
            db.session.add(dev)
            db.session.commit()
            output.append(f"CREATED new developer user ID={dev.id}")
            output.append(f"  verify hash: {wk_check(dev.password_hash, 'developer123')}")
        else:
            new_hash = generate_password_hash('developer123')
            dev.password_hash = new_hash
            dev.status = 'Active'
            dev.is_active = True
            dev.role = 'Developer'
            dev.tenant_id = None
            db.session.commit()
            
            # Re-read from DB to confirm
            db.session.refresh(dev)
            output.append(f"RESET developer user ID={dev.id}")
            output.append(f"  new hash: {dev.password_hash[:60]}...")
            output.append(f"  verify hash after reset: {wk_check(dev.password_hash, 'developer123')}")
            output.append(f"  status: {dev.status}, is_active: {dev.is_active}")
    except Exception as e:
        db.session.rollback()
        output.append(f"Error during create/reset: {e}")
    
    # 4. Check tenants
    output.append("\n--- Tenants ---")
    try:
        tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
        output.append(f"Total tenants: {len(tenants)}")
        for t in tenants:
            output.append(f"  - ID:{t.id} | name:'{t.name}' | status:{t.status}")
    except Exception as e:
        output.append(f"Error listing tenants: {e}")
    
    return "<pre>" + "\n".join(output) + "</pre>"


@auth_bp.route('/reset-admin-password')
def reset_admin_password():
    from app.models import db, User, Tenant
    from werkzeug.security import generate_password_hash
    output = []
    
    # 1. Ensure Tenant ID 1 exists
    try:
        tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(1)
        if not tenant:
            tenant = Tenant(
                id=1,
                name="Default Tenant",
                society_name="Cluster FMS Society",
                cluster_name="Alpha Cluster",
                subdomain="default",
                app_name="Cluster FMS",
                status="Active",
                enabled_features='["visitor_mgmt", "facility_hub", "parking", "communication", "operations", "device_integration", "master_data"]'
            )
            db.session.add(tenant)
            db.session.commit()
            output.append("Default Tenant (ID=1) was missing. Created successfully.")
        else:
            output.append("Default Tenant (ID=1) already exists.")
    except Exception as e:
        db.session.rollback()
        output.append(f"Error ensuring Tenant ID=1: {e}")
        return "<pre>" + "\n".join(output) + "</pre>"
    
    users_to_ensure = [
        {
            'username': 'admin',
            'email': 'superadmin@smartcity.com',
            'password': 'Welcome@1',
            'role': 'SUPER ADMIN'
        },
        {
            'username': 'Society Admin',
            'email': 'societyadmin@smartcity.com',
            'password': 'society123',
            'role': 'admin'
        },
        {
            'username': '9876543210',
            'email': 'amit.kumar@gmail.com',
            'password': '9876543210',
            'role': 'users'
        },
        {
            'username': 'guard',
            'email': 'guard@smartcity.com',
            'password': 'guard123',
            'role': 'Security Guard'
        }
    ]
    
    for u_info in users_to_ensure:
        try:
            user = User.query.execution_options(skip_tenant_filter=True).filter_by(
                username=u_info['username'], tenant_id=1
            ).first()
            if user:
                user.password_hash = generate_password_hash(u_info['password'])
                user.role = u_info['role']
                user.status = 'Active'
                user.is_active = True
                db.session.commit()
                output.append(f"Successfully reset/updated user '{u_info['username']}' with role '{u_info['role']}'")
            else:
                user = User(
                    username=u_info['username'],
                    email=u_info['email'],
                    password_hash=generate_password_hash(u_info['password']),
                    role=u_info['role'],
                    status='Active',
                    tenant_id=1,
                    is_active=True
                )
                db.session.add(user)
                db.session.commit()
                output.append(f"User '{u_info['username']}' was missing. Created successfully with role '{u_info['role']}'")
        except Exception as e:
            db.session.rollback()
            output.append(f"Error ensuring user '{u_info['username']}': {e}")
            
    return "<pre>" + "\n".join(output) + "</pre>"
