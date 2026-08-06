from flask import Blueprint, render_template, request, flash, redirect, url_for, abort
from flask_login import login_required, current_user
from app.models import db, Complaint, Resident
from app.routes.auth import log_activity
from functools import wraps

def roles_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated or current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator

helpdesk_bp = Blueprint('helpdesk', __name__)

@helpdesk_bp.route('/helpdesk')
@login_required
def list_complaints():
    if current_user.role == 'users':
        if not current_user.resident:
            flash('No resident profile linked to your user account.', 'warning')
            complaints = []
        else:
            complaints = Complaint.query.filter_by(resident_id=current_user.resident.id, is_active=True).order_by(Complaint.created_at.desc()).all()
    else:
        complaints = Complaint.query.filter_by(is_active=True).order_by(Complaint.created_at.desc()).all()
    
    return render_template('helpdesk/list.html', complaints=complaints)

@helpdesk_bp.route('/helpdesk/create', methods=['GET', 'POST'])
@login_required
@roles_required('users', 'SUPER ADMIN', 'admin')
def create_complaint():
    if request.method == 'POST':
        category = request.form.get('category')
        subject = request.form.get('subject')
        description = request.form.get('description')
        priority = request.form.get('priority', 'Normal')
        
        # If Admin is creating on behalf of someone, we would need to let them pick a resident.
        # For simplicity, if users, tie to them. If admin, maybe reject or assign to dummy?
        if current_user.role == 'users':
            if not current_user.resident:
                flash('No resident profile linked to your user account.', 'danger')
                return redirect(url_for('helpdesk.list_complaints'))
            resident_id = current_user.resident.id
        else:
            resident_id = request.form.get('resident_id')
            if not resident_id:
                flash('Please select a resident to create the ticket for.', 'danger')
                return redirect(url_for('helpdesk.create_complaint'))
            
            # Verify the resident exists and is active
            resident = Resident.query.filter_by(id=resident_id, is_active=True).first()
            if not resident:
                flash('Invalid resident selected.', 'danger')
                return redirect(url_for('helpdesk.create_complaint'))
        
        complaint = Complaint(
            resident_id=resident_id,
            category=category,
            subject=subject,
            description=description,
            priority=priority,
            created_by=current_user.id
        )
        db.session.add(complaint)
        db.session.commit()
        
        log_activity('Create Complaint', f"Complaint: {subject} ({category})")
        flash('Support ticket created successfully.', 'success')
        return redirect(url_for('helpdesk.list_complaints'))
        
    residents = Resident.query.filter_by(is_active=True).all() if current_user.role in ['SUPER ADMIN', 'admin'] else []
    return render_template('helpdesk/form.html', residents=residents)

@helpdesk_bp.route('/helpdesk/update/<int:id>', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def update_complaint(id):
    complaint = Complaint.query.get_or_404(id)
    if not complaint.is_active:
        abort(404)
        
    if request.method == 'POST':
        complaint.status = request.form.get('status')
        complaint.resolution_notes = request.form.get('resolution_notes')
        complaint.updated_by = current_user.id
        db.session.commit()
        
        log_activity('Update Complaint', f"Updated status to {complaint.status} for: {complaint.subject}")
        flash('Support ticket updated successfully.', 'success')
        return redirect(url_for('helpdesk.list_complaints'))
        
    return render_template('helpdesk/update.html', complaint=complaint)

@helpdesk_bp.route('/helpdesk/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def delete_complaint(id):
    complaint = Complaint.query.get_or_404(id)
    complaint.is_active = False
    complaint.updated_by = current_user.id
    db.session.commit()
    
    log_activity('Delete Complaint', f"Deleted complaint: {complaint.subject}")
    flash('Complaint removed from active lists.', 'success')
    return redirect(url_for('helpdesk.list_complaints'))
