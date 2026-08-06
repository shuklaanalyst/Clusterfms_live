from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, jsonify, current_app
from flask_login import login_required, current_user
import os
from app.models import db, Facility, ServiceRequestField, ServiceRequest, User, AuditLog
from app.forms import ServiceRequestActionForm
from app.routes.auth import log_activity
from functools import wraps
import json
from datetime import datetime

service_requests_bp = Blueprint('service_requests', __name__)

def roles_required(*roles):
    """Decorator to enforce RBAC access control."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated or current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator

# --- ADMIN: Form Builder ---

@service_requests_bp.route('/builder/<int:facility_id>', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def builder(facility_id):
    facility = Facility.query.get_or_404(facility_id)
    fields = ServiceRequestField.query.filter_by(facility_id=facility.id).order_by(ServiceRequestField.order).all()
    
    # Serialize fields for JS
    fields_data = []
    for f in fields:
        fields_data.append({
            'id': f.id,
            'name': f.name,
            'label': f.label,
            'field_type': f.field_type,
            'is_mandatory': f.is_mandatory,
            'options': f.options,
            'default_value': f.default_value,
            'order': f.order
        })
        
    return render_template('service_requests/builder.html', facility=facility, fields_json=json.dumps(fields_data))

@service_requests_bp.route('/builder/<int:facility_id>/save', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def save_builder(facility_id):
    facility = Facility.query.get_or_404(facility_id)
    try:
        data = request.get_json()
        if not data or 'fields' not in data:
            return jsonify({'success': False, 'error': 'Invalid data provided.'}), 400
        
        # Delete existing fields
        ServiceRequestField.query.filter_by(facility_id=facility.id).delete()
        
        # Insert new fields
        for idx, field_data in enumerate(data['fields']):
            new_field = ServiceRequestField(
                facility_id=facility.id,
                name=field_data.get('name', '').strip(),
                label=field_data.get('label', '').strip(),
                field_type=field_data.get('field_type', 'text'),
                is_mandatory=field_data.get('is_mandatory', False),
                options=field_data.get('options', ''),
                default_value=field_data.get('default_value', ''),
                order=idx
            )
            db.session.add(new_field)
            
        db.session.commit()
        log_activity('Update Service Request Form', f"Facility: {facility.name}")
        return jsonify({'success': True, 'message': 'Form configuration saved successfully.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500

# --- LIST & VIEW REQUESTS ---

@service_requests_bp.route('/list', methods=['GET'])
@login_required
def list_requests():
    if current_user.role in ['SUPER ADMIN', 'admin']:
        requests = ServiceRequest.query.order_by(ServiceRequest.created_at.desc()).all()
    elif current_user.role == 'users' and current_user.resident:
        requests = ServiceRequest.query.filter_by(resident_id=current_user.resident.id).order_by(ServiceRequest.created_at.desc()).all()
    else:
        requests = []
        
    for r in requests:
        try:
            r.parsed_data = json.loads(r.form_data)
        except:
            r.parsed_data = {}
            
    return render_template('service_requests/list.html', requests=requests)

@service_requests_bp.route('/view/<int:id>', methods=['GET'])
@login_required
def view_request(id):
    sr = ServiceRequest.query.get_or_404(id)
    
    # Access control
    if current_user.role not in ['SUPER ADMIN', 'admin']:
        if not current_user.resident or sr.resident_id != current_user.resident.id:
            abort(403)
            
    form = ServiceRequestActionForm()
    if sr.status != 'Pending':
        form.status.data = sr.status
        form.remarks.data = sr.admin_remarks
        
    try:
        form_data = json.loads(sr.form_data)
    except:
        form_data = {}
        
    from app.models import Resident
    owner_email = None
    if sr.resident and sr.resident.type == 'Tenant':
        # Find the Owner resident in the same flat
        owner = Resident.query.filter_by(
            flat_id=sr.resident.flat_id,
            type='Owner',
            status='Active'
        ).first()
        if owner and owner.email:
            owner_email = owner.email

    return render_template('service_requests/view.html', request=sr, form_data=form_data, form=form, owner_email=owner_email)

@service_requests_bp.route('/action/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def action_request(id):
    sr = ServiceRequest.query.get_or_404(id)
    form = ServiceRequestActionForm()
    
    if form.validate_on_submit():
        sr.status = form.status.data
        sr.admin_remarks = form.remarks.data
        sr.approver_id = current_user.id
        db.session.commit()
        
        log_activity(f'Service Request {sr.status}', f"Request ID: {sr.id}, Facility: {sr.facility.name}")
        
        if form.send_email.data:
            # Collect all recipient emails
            recipients = set()
            if sr.resident and sr.resident.email:
                recipients.add(sr.resident.email.strip())
            
            # Read extra emails from the hidden textarea (comma-separated)
            extra_emails_raw = request.form.get('extra_emails', '')
            for em in extra_emails_raw.split(','):
                em = em.strip()
                if em and '@' in em:
                    recipients.add(em)

            if recipients:
                try:
                    from app.utils.email import send_system_email
                    subject = f"Update on your {sr.facility.name} Membership Request"
                    body = f"""<!DOCTYPE html>
<html>
<head>
<style>
  body {{ font-family: Arial, sans-serif; background: #f4f4f4; padding: 20px; }}
  .container {{ background: #fff; border-radius: 8px; padding: 24px; max-width: 600px; margin: 0 auto; }}
  .status-badge {{ display: inline-block; padding: 6px 14px; border-radius: 20px; font-weight: bold; font-size: 14px; }}
  .status-Approved {{ background: #d4edda; color: #155724; }}
  .status-Rejected {{ background: #f8d7da; color: #721c24; }}
  .status-More-Info {{ background: #fff3cd; color: #856404; }}
  .footer {{ margin-top: 24px; font-size: 12px; color: #888; border-top: 1px solid #eee; padding-top: 12px; }}
</style>
</head>
<body>
<div class="container">
  <h2 style="color:#333;">Membership Request Update</h2>
  <p>Dear <strong>{sr.resident.name if sr.resident else 'Resident'}</strong>,</p>
  <p>Your membership request for <strong>{sr.facility.name}</strong> has been updated.</p>
  <p>Status: <span class="status-badge status-{sr.status.replace(' ', '-')}">{sr.status}</span></p>
  <p><strong>Admin Remarks:</strong> {sr.admin_remarks or 'No remarks provided.'}</p>
  <div class="footer">
    <p>This is an automated notification from Facility Management System.</p>
    <p>Please do not reply to this email.</p>
  </div>
</div>
</body>
</html>"""
                    sent_to = []
                    failed = []
                    for email in recipients:
                        try:
                            send_system_email(email, subject, body)
                            sent_to.append(email)
                        except Exception as e:
                            failed.append(f"{email} ({str(e)})")
                    
                    if sent_to:
                        flash(f'Status updated to "{sr.status}". Email sent to: {", ".join(sent_to)}.', 'success')
                    if failed:
                        flash(f'Failed to send to: {", ".join(failed)}', 'warning')
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    flash(f'Status updated to "{sr.status}", but email setup failed: {str(e)}', 'warning')
            else:
                flash(f'Status updated to "{sr.status}". No valid email addresses to notify.', 'warning')
        else:
            flash(f'Status updated to "{sr.status}" successfully.', 'success')
            
        return redirect(url_for('service_requests.view_request', id=sr.id))
    
    # If form validation failed, show errors clearly
    error_msgs = []
    for field, errors in form.errors.items():
        for error in errors:
            error_msgs.append(f'{field}: {error}')
    if error_msgs:
        flash(f'Form validation failed: {" | ".join(error_msgs)}', 'danger')
    else:
        flash('Invalid action data submitted.', 'danger')
    return redirect(url_for('service_requests.view_request', id=sr.id))

# --- RESIDENT: Submit Request ---

@service_requests_bp.route('/new', methods=['GET'])
@login_required
def new_request():
    if current_user.role == 'users' and not current_user.resident:
        flash('Only registered residents can submit service requests.', 'warning')
        return redirect(url_for('main.dashboard'))
        
    facilities = Facility.query.filter_by(is_active=True).all()
    # Only show facilities that have configured form fields
    valid_facilities = []
    for f in facilities:
        if ServiceRequestField.query.filter_by(facility_id=f.id).count() > 0:
            valid_facilities.append(f)
            
    return render_template('service_requests/new.html', facilities=valid_facilities)

@service_requests_bp.route('/submit/<int:facility_id>', methods=['GET', 'POST'])
@login_required
def submit_request(facility_id):
    if current_user.role == 'users' and not current_user.resident:
        flash('Only registered residents can submit service requests.', 'warning')
        return redirect(url_for('main.dashboard'))
        
    facility = Facility.query.get_or_404(facility_id)
    fields = ServiceRequestField.query.filter_by(facility_id=facility.id).order_by(ServiceRequestField.order).all()
    
    if not fields:
        flash(f'No service request form configured for {facility.name}.', 'warning')
        return redirect(url_for('service_requests.new_request'))

    from app.models import Resident
    residents = Resident.query.filter_by(status='Active').options(
        db.joinedload(Resident.tower), 
        db.joinedload(Resident.flat)
    ).all() if current_user.role != 'users' else []

    if request.method == 'POST':
        if current_user.role != 'users':
            res_id = request.form.get('resident_id', type=int)
            resident = None
            if res_id:
                resident = db.session.get(Resident, res_id)
                if not resident:
                    flash('Selected resident not found.', 'danger')
                    return redirect(url_for('service_requests.list_requests'))
        else:
            resident = current_user.resident

        form_data = {}
        for f in fields:
            val = request.form.get(f.name, '')
            if f.field_type in ['checkbox', 'toggle']:
                val = 'Yes' if request.form.get(f.name) else 'No'
            elif f.field_type == 'multi-select':
                val = request.form.getlist(f.name)
                val = ', '.join(val)
                
            if f.is_mandatory and not val and f.field_type not in ['checkbox', 'toggle']:
                flash(f'Field "{f.label}" is mandatory.', 'danger')
                return render_template('service_requests/submit.html', facility=facility, fields=fields, resident=resident if current_user.role == 'users' else None, residents=residents)
                
            form_data[f.label] = val
        # File Attachment handling
        attachment_url = None
        file = request.files.get('attachment')
        if file and file.filename:
            ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'gif', 'webp', 'pdf'}
            MAX_FILE_SIZE = 1 * 1024 * 1024  # 1 MB
            
            ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else ''
            if ext not in ALLOWED_EXTENSIONS:
                flash("Invalid file type. Supported Files: Images and PDF only.", "danger")
                return render_template('service_requests/submit.html', facility=facility, fields=fields, resident=resident if current_user.role == 'users' else None, residents=residents)
                
            # Check file size (1 MB limit)
            file.seek(0, os.SEEK_END)
            size = file.tell()
            file.seek(0)  # Reset pointer
            if size > MAX_FILE_SIZE:
                flash("File size exceeds the 1 MB limit.", "danger")
                return render_template('service_requests/submit.html', facility=facility, fields=fields, resident=resident if current_user.role == 'users' else None, residents=residents)
                
            import uuid
            unique_filename = f"{uuid.uuid4().hex}.{ext}"
            target_dir = os.path.join(current_app.static_folder, 'uploads', 'service_requests')
            os.makedirs(target_dir, exist_ok=True)
            
            filepath = os.path.join(target_dir, unique_filename)
            file.save(filepath)
            attachment_url = f"/static/uploads/service_requests/{unique_filename}"
            
        sr = ServiceRequest(
            facility_id=facility.id,
            resident_id=resident.id if resident else None,
            status='Approved' if current_user.role != 'users' else 'Pending',
            form_data=json.dumps(form_data),
            attachment_path=attachment_url
        )
        if current_user.role != 'users':
            sr.approver_id = current_user.id
            sr.admin_remarks = "Created by Admin"
            
        db.session.add(sr)
        db.session.commit()
        
        log_activity('Submit Service Request', f"Facility: {facility.name}")
        if current_user.role != 'users':
            flash('Service request created on behalf of the resident successfully.', 'success')
        else:
            flash('Your service request has been submitted successfully and is pending approval.', 'success')
        return redirect(url_for('service_requests.list_requests'))
        
    return render_template('service_requests/submit.html', facility=facility, fields=fields, resident=current_user.resident if current_user.role == 'users' else None, residents=residents)

