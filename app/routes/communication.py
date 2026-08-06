from flask import Blueprint, render_template, request, flash, redirect, url_for, abort, current_app
from flask_login import login_required, current_user
from app.models import db, Notice
from app.routes.auth import log_activity
from functools import wraps
import os
import uuid
from werkzeug.utils import secure_filename

ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'gif', 'webp', 'pdf'}
MAX_FILE_SIZE = 1 * 1024 * 1024  # 1 MB

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def validate_and_save_file(file, folder):
    if not file or not file.filename:
        return None, None
        
    if not allowed_file(file.filename):
        return None, "Invalid file type. Supported Files: Images (JPG, JPEG, PNG, GIF, WEBP) and PDF only."
        
    # Check file size (1 MB limit)
    file.seek(0, os.SEEK_END)
    size = file.tell()
    file.seek(0)  # Reset pointer
    if size > MAX_FILE_SIZE:
        return None, "File size exceeds the 1 MB limit."
        
    # Save the file
    ext = file.filename.rsplit('.', 1)[1].lower()
    unique_filename = f"{uuid.uuid4().hex}.{ext}"
    
    target_dir = os.path.join(current_app.static_folder, 'uploads', folder)
    os.makedirs(target_dir, exist_ok=True)
    
    filepath = os.path.join(target_dir, unique_filename)
    file.save(filepath)
    
    web_url = f"/static/uploads/{folder}/{unique_filename}"
    return web_url, None

def roles_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated or current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator

communication_bp = Blueprint('communication', __name__)

@communication_bp.route('/notices')
@login_required
def list_notices():
    if current_user.role == 'users':
        notices = Notice.query.filter(Notice.is_active==True, Notice.target_role.in_(['All', 'Resident'])).order_by(Notice.created_at.desc()).all()
    else:
        notices = Notice.query.filter_by(is_active=True).order_by(Notice.created_at.desc()).all()
    return render_template('communication/notices.html', notices=notices)

@communication_bp.route('/notices/create', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def create_notice():
    title = ''
    content = ''
    target_role = 'All'
    if request.method == 'POST':
        title = request.form.get('title')
        content = request.form.get('content')
        target_role = request.form.get('target_role', 'All')
        
        # Check for large embedded images (> 1 MB)
        if content:
            import re
            matches = re.findall(r'src=["\']data:image/[^;]+;base64,([^"\']+)["\']', content)
            for base64_str in matches:
                padding = base64_str.count('=')
                size_bytes = (len(base64_str) * 3 // 4) - padding
                if size_bytes > 1048576:
                    flash('One or more embedded images exceed the maximum limit of 1 MB.', 'danger')
                    return render_template('communication/form.html', title=title, content=content, target_role=target_role)
        
        attachment_url = None
        file = request.files.get('attachment')
        if file and file.filename:
            url, err = validate_and_save_file(file, 'notices')
            if err:
                flash(err, 'danger')
                return render_template('communication/form.html', title=title, content=content, target_role=target_role)
            attachment_url = url
            
        notice = Notice(
            title=title,
            content=content,
            target_role=target_role,
            created_by=current_user.id,
            attachment_path=attachment_url
        )
        db.session.add(notice)
        db.session.commit()
        
        # Create notifications for all active users matching target role
        try:
            from app.models import Notification, User
            users_query = User.query.filter_by(is_active=True)
            if target_role == 'Resident':
                users_query = users_query.filter_by(role='users')
            elif target_role != 'All':
                users_query = users_query.filter_by(role=target_role)
            active_users = users_query.all()
            for u in active_users:
                if u.id != current_user.id:
                    notif = Notification(
                        user_id=u.id,
                        title="New Notice Board Update",
                        message=f"Notice: '{notice.title}' has been published.",
                        link=url_for('communication.list_notices'),
                        created_by=current_user.id
                    )
                    db.session.add(notif)
            db.session.commit()
        except Exception as e:
            current_app.logger.error(f"[Notice Notification Error]: {e}")
            db.session.rollback()
            
        log_activity('Post Notice', f"Notice: {title}")
        flash('Notice published successfully.', 'success')
        return redirect(url_for('communication.list_notices'))
        
    return render_template('communication/form.html', title=title, content=content, target_role=target_role)

@communication_bp.route('/notices/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def edit_notice(id):
    notice = Notice.query.get_or_404(id)
    if request.method == 'POST':
        title = request.form.get('title')
        content = request.form.get('content')
        target_role = request.form.get('target_role', 'All')
        
        # Check for large embedded images (> 1 MB)
        if content:
            import re
            matches = re.findall(r'src=["\']data:image/[^;]+;base64,([^"\']+)["\']', content)
            for base64_str in matches:
                padding = base64_str.count('=')
                size_bytes = (len(base64_str) * 3 // 4) - padding
                if size_bytes > 1048576:
                    notice.title = title
                    notice.content = content
                    notice.target_role = target_role
                    flash('One or more embedded images exceed the maximum limit of 1 MB.', 'danger')
                    return render_template('communication/form.html', notice=notice)
        
        # Check if user wants to delete existing attachment
        if request.form.get('delete_attachment') == '1':
            notice.attachment_path = None
            
        file = request.files.get('attachment')
        if file and file.filename:
            url, err = validate_and_save_file(file, 'notices')
            if err:
                flash(err, 'danger')
                return render_template('communication/form.html', notice=notice)
            notice.attachment_path = url
            
        notice.title = title
        notice.content = content
        notice.target_role = target_role
        db.session.commit()
        
        log_activity('Edit Notice', f"Notice: {title}")
        flash('Notice updated successfully.', 'success')
        return redirect(url_for('communication.list_notices'))
        
    return render_template('communication/form.html', notice=notice)

@communication_bp.route('/notices/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def delete_notice(id):
    notice = Notice.query.get_or_404(id)
    notice.is_active = False
    notice.updated_by = current_user.id
    db.session.commit()
    
    log_activity('Delete Notice', f"Removed notice: {notice.title}")
    flash('Notice deleted successfully.', 'success')
    return redirect(url_for('communication.list_notices'))
