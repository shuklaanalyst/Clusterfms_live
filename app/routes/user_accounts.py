from functools import wraps
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, jsonify, g
from flask_login import login_required, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SelectField
from wtforms.validators import DataRequired, Email, Length, EqualTo, ValidationError, Optional
from app.models import db, User, RoleMenuPermission
from app.routes.auth import log_activity
from app.utils.permissions import MENUS, clear_permissions_cache
from werkzeug.security import generate_password_hash
from datetime import datetime, UTC
import random

user_accounts_bp = Blueprint('user_accounts', __name__)

def super_admin_only(f):
    """Strictly SUPER ADMIN only — used for permissions management."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'SUPER ADMIN':
            abort(403)
        return f(*args, **kwargs)
    return decorated_function

def admin_or_super_admin(f):
    """Allow both SUPER ADMIN and admin roles."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role not in ('SUPER ADMIN', 'admin'):
            abort(403)
        return f(*args, **kwargs)
    return decorated_function

class UserAccountCreateForm(FlaskForm):
    username = StringField('Username (Login ID)', validators=[DataRequired(), Length(min=4, max=80)])
    email = StringField('Email Address', validators=[Optional(), Email()])
    role = SelectField('Role', choices=[('SUPER ADMIN', 'Super Admin'), ('admin', 'Admin'), ('Security Guard', 'Security Guard'), ('Staff', 'Staff')], default='Staff')
    status = SelectField('Status', choices=[('Active', 'Active'), ('Suspended', 'Suspended')])
    mobile_number = StringField('Mobile Number', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired(), Length(min=6)])
    confirm_password = PasswordField('Confirm Password', validators=[DataRequired(), EqualTo('password')])

    def validate_username(self, username):
        if username.data and username.data.strip().lower() == 'developer':
            raise ValidationError('Developer is a reserved system account and cannot be used within a tenant.')
        user = db.session.query(User.id).filter_by(username=username.data, is_active=True).first()
        if user:
            raise ValidationError('Username already registered.')
        # Block usernames that clash with Developer/Sub-Developer accounts (global isolation)
        dev_clash = db.session.query(User.id).execution_options(skip_tenant_filter=True).filter(
            User.username == username.data,
            User.role.in_(['Developer', 'Sub-Developer'])
        ).first()
        if dev_clash:
            raise ValidationError('This username is reserved and cannot be used.')

    def validate_role(self, role):
        if role.data and role.data.strip().lower() in ('developer', 'sub-developer'):
            raise ValidationError('Developer is a reserved system account and cannot be used within a tenant.')

    def validate_email(self, email):
        if email.data:
            user = db.session.query(User.id).filter_by(email=email.data, is_active=True).first()
            if user:
                raise ValidationError('Email address already registered.')

    def validate_mobile_number(self, mobile_number):
        import re
        if mobile_number.data:
            val = mobile_number.data.strip()
            if not re.match(r'^[6-9]\d{9}$', val):
                raise ValidationError('Mobile number must be a valid 10-digit number starting with 6-9.')

class UserAccountEditForm(FlaskForm):
    username = StringField('Username (Login ID)', validators=[DataRequired(), Length(min=4, max=80)])
    email = StringField('Email Address', validators=[Optional(), Email()])
    role = SelectField('Role', choices=[('SUPER ADMIN', 'Super Admin'), ('admin', 'Admin'), ('Security Guard', 'Security Guard'), ('Staff', 'Staff')])
    status = SelectField('Status', choices=[('Active', 'Active'), ('Suspended', 'Suspended')])
    mobile_number = StringField('Mobile Number', validators=[DataRequired()])

    def __init__(self, original_username, original_email, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.original_username = original_username
        self.original_email = original_email

    def validate_username(self, username):
        if username.data and username.data.strip().lower() == 'developer':
            raise ValidationError('Developer is a reserved system account and cannot be used within a tenant.')
        if username.data != self.original_username:
            user = db.session.query(User.id).filter_by(username=username.data, is_active=True).first()
            if user:
                raise ValidationError('Username already registered.')
            # Block usernames that clash with Developer/Sub-Developer accounts (global isolation)
            dev_clash = db.session.query(User.id).execution_options(skip_tenant_filter=True).filter(
                User.username == username.data,
                User.role.in_(['Developer', 'Sub-Developer'])
            ).first()
            if dev_clash:
                raise ValidationError('This username is reserved and cannot be used.')

    def validate_role(self, role):
        if role.data and role.data.strip().lower() in ('developer', 'sub-developer'):
            raise ValidationError('Developer is a reserved system account and cannot be used within a tenant.')

    def validate_email(self, email):
        if email.data and email.data != self.original_email:
            user = db.session.query(User.id).filter_by(email=email.data, is_active=True).first()
            if user:
                raise ValidationError('Email address already registered.')

    def validate_mobile_number(self, mobile_number):
        import re
        if mobile_number.data:
            val = mobile_number.data.strip()
            if not re.match(r'^[6-9]\d{9}$', val):
                raise ValidationError('Mobile number must be a valid 10-digit number starting with 6-9.')

@user_accounts_bp.route('/')
@login_required
@admin_or_super_admin
def list_users():
    # Admin users must not see SUPER ADMIN accounts
    if current_user.role == 'admin':
        allowed_roles = ['admin', 'Security Guard', 'Staff']
    else:
        allowed_roles = ['SUPER ADMIN', 'admin', 'Security Guard', 'Staff']
    
    users = User.query.filter(
        User.role.in_(allowed_roles),
        User.is_active == True
    ).order_by(User.role, User.username).all()
    
    ROLE_LABELS = {
        'SUPER ADMIN': 'Super Admin',
        'admin': 'Admin',
        'Security Guard': 'Security Guard',
        'Staff': 'Staff'
    }
    return render_template('masters/user_accounts.html', users=users, role_labels=ROLE_LABELS)

@user_accounts_bp.route('/create', methods=['GET', 'POST'])
@login_required
@admin_or_super_admin
def create_user():
    form = UserAccountCreateForm()
    
    # Admin users cannot create SUPER ADMIN — remove it from role choices
    if current_user.role == 'admin':
        form.role.choices = [c for c in form.role.choices if c[0] != 'SUPER ADMIN']
    
    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    
    sa_query = User.query.filter_by(role='SUPER ADMIN', is_active=True)
    if tenant_id:
        sa_query = sa_query.filter_by(tenant_id=tenant_id)
    sa_exists = sa_query.count() > 0
    
    if form.validate_on_submit():
        if getattr(g, 'tenant', None):
            user_query = User.query.filter_by(is_active=True)
            if tenant_id:
                user_query = user_query.filter_by(tenant_id=tenant_id)
            current_count = user_query.count()
            if current_count >= g.tenant.user_limit:
                flash(f"Limit reached! Your subscription allows a maximum of {g.tenant.user_limit} users.", 'danger')
                return redirect(url_for('user_accounts.create_user'))
                
        role = form.role.data
        if role in ('Developer', 'Sub-Developer'):
            abort(403)
        # Admin users are blocked from creating SUPER ADMIN at backend level
        if current_user.role == 'admin' and role == 'SUPER ADMIN':
            abort(403)
        if role == 'SUPER ADMIN' and sa_exists:
            flash('Only one Super Admin is permitted. The system already has one.', 'danger')
            return redirect(url_for('user_accounts.create_user'))
            
        new_user = User(
            username=form.username.data,
            email=form.email.data,
            role=role,
            status=form.status.data,
            mobile_number=form.mobile_number.data.strip() if form.mobile_number.data else None,
            password_hash=generate_password_hash(form.password.data)
        )
        
        # Staff profile fields — saved for all roles
        emp_id = request.form.get('employee_id', '').strip()
        if not emp_id and role in ('Staff', 'Security Guard'):
            import re
            tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
            emp_query = User.query.filter(User.employee_id.isnot(None))
            if tenant_id:
                emp_query = emp_query.filter(User.tenant_id == tenant_id)
            
            existing_ids = [u.employee_id for u in emp_query.all()]
            max_num = 0
            for eid in existing_ids:
                digits = re.findall(r'\d+', eid)
                if digits:
                    try:
                        num = int("".join(digits))
                        if num > max_num:
                            max_num = num
                    except ValueError:
                        pass
            
            next_num = max_num + 1
            emp_id = f"{next_num:03d}"
            
        new_user.employee_id = emp_id or None
        new_user.full_name = request.form.get('full_name', '').strip() or None
        new_user.staff_category = request.form.get('staff_category', '').strip() or None
        new_user.shifts = ",".join(request.form.getlist('shifts')) or None
        
        dob_str = request.form.get('date_of_birth', '').strip()
        if dob_str:
            dob_date = datetime.strptime(dob_str, '%Y-%m-%d').date()
            new_user.date_of_birth = dob_date
            today = datetime.today().date()
            age = today.year - dob_date.year - ((today.month, today.day) < (dob_date.month, dob_date.day))
            if age < 14:
                flash('Warning: Age is less than 14 years. Employment under 14 violates Child Labor laws.', 'warning')

        
        joining_date_str = request.form.get('joining_date', '').strip()
        if joining_date_str:
            new_user.joining_date = datetime.strptime(joining_date_str, '%Y-%m-%d').date()
        
        exit_date_str = request.form.get('exit_date', '').strip()
        if exit_date_str:
            new_user.exit_date = datetime.strptime(exit_date_str, '%Y-%m-%d').date()
        
        # File upload: Aadhar attachment
        aadhar_file = request.files.get('aadhar')
        if aadhar_file and aadhar_file.filename:
            import os
            import time
            from werkzeug.utils import secure_filename
            
            try:
                from PIL import Image
                HAS_PILLOW = True
            except ImportError:
                HAS_PILLOW = False
            
            filename = secure_filename(f"aadhar_{int(time.time())}_{aadhar_file.filename}")
            upload_folder = os.path.join(current_app.root_path, 'static', 'uploads', 'aadhar')
            os.makedirs(upload_folder, exist_ok=True)
            filepath = os.path.join(upload_folder, filename)
            
            aadhar_file.save(filepath)
            
            file_size = os.path.getsize(filepath)
            if file_size > 1024 * 1024 and HAS_PILLOW:
                try:
                    with Image.open(filepath) as img:
                        img.save(filepath, optimize=True, quality=60)
                except Exception:
                    pass
                    
            new_user.aadhar_attachment = f"/static/uploads/aadhar/{filename}"
                
        try:
            db.session.add(new_user)
            db.session.commit()
            log_activity('Create Staff Master', f"Username: {new_user.username}, Role: {new_user.role}")
            flash(f"Staff Master '{new_user.username}' created successfully.", 'success')
            return redirect(url_for('user_accounts.list_users'))
        except ValueError as ve:
            db.session.rollback()
            flash(str(ve), 'danger')
            return render_template('masters/user_account_form.html', form=form, title="Create Staff Master", sa_exists=sa_exists)
        except Exception as e:
            db.session.rollback()
            flash(f"Error creating user: {str(e)}", 'danger')
            return render_template('masters/user_account_form.html', form=form, title="Create Staff Master", sa_exists=sa_exists)
        
    return render_template('masters/user_account_form.html', form=form, title="Create Staff Master", sa_exists=sa_exists)

@user_accounts_bp.route('/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_or_super_admin
def edit_user(id):
    user = User.query.get_or_404(id)
    if user.role in ('Developer', 'Sub-Developer') or user.tenant_id != current_user.tenant_id:
        abort(403)
    # Admin users cannot view or edit SUPER ADMIN accounts
    if current_user.role == 'admin' and user.role == 'SUPER ADMIN':
        abort(403)
    
    form = UserAccountEditForm(original_username=user.username, original_email=user.email, obj=user)
    
    sa_exists = User.query.filter(User.role == 'SUPER ADMIN', User.is_active == True, User.id != user.id).count() > 0
    
    # Admin users cannot assign SUPER ADMIN role — remove it from choices
    if current_user.role == 'admin':
        form.role.choices = [c for c in form.role.choices if c[0] != 'SUPER ADMIN']
    
    if form.validate_on_submit():
        role = form.role.data
        if role in ('Developer', 'Sub-Developer'):
            abort(403)
        # Admin users are blocked from assigning SUPER ADMIN role at backend level
        if current_user.role == 'admin' and role == 'SUPER ADMIN':
            abort(403)
        if user.id == current_user.id:
            if form.role.data != current_user.role or form.status.data != 'Active':
                flash('You cannot change your own role or status.', 'danger')
                return redirect(url_for('user_accounts.edit_user', id=id))
                
        if form.role.data == 'SUPER ADMIN' and sa_exists:
            flash('Only one Super Admin is permitted. The system already has one.', 'danger')
            return redirect(url_for('user_accounts.edit_user', id=id))
            
        user.username = form.username.data
        user.email = form.email.data
        user.role = form.role.data
        user.status = form.status.data
        user.mobile_number = form.mobile_number.data.strip() if form.mobile_number.data else None
        
        # Staff profile fields — saved for all roles
        if not user.employee_id:
            emp_id = request.form.get('employee_id', '').strip()
            if not emp_id and user.role in ('Staff', 'Security Guard'):
                import re
                tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
                emp_query = User.query.filter(User.employee_id.isnot(None), User.id != user.id)
                if tenant_id:
                    emp_query = emp_query.filter(User.tenant_id == tenant_id)
                
                existing_ids = [u.employee_id for u in emp_query.all()]
                max_num = 0
                for eid in existing_ids:
                    digits = re.findall(r'\d+', eid)
                    if digits:
                        try:
                            num = int("".join(digits))
                            if num > max_num:
                                max_num = num
                        except ValueError:
                            pass
                
                next_num = max_num + 1
                emp_id = f"{next_num:03d}"
            user.employee_id = emp_id or None
        user.full_name = request.form.get('full_name', '').strip() or None
        user.staff_category = request.form.get('staff_category', '').strip() or None
        user.shifts = ",".join(request.form.getlist('shifts')) or None
        
        dob_str = request.form.get('date_of_birth', '').strip()
        if dob_str:
            dob_date = datetime.strptime(dob_str, '%Y-%m-%d').date()
            user.date_of_birth = dob_date
            today = datetime.today().date()
            age = today.year - dob_date.year - ((today.month, today.day) < (dob_date.month, dob_date.day))
            if age < 14:
                flash('Warning: Age is less than 14 years. Employment under 14 violates Child Labor laws.', 'warning')
        else:
            user.date_of_birth = None
        
        joining_date_str = request.form.get('joining_date', '').strip()
        if joining_date_str:
            user.joining_date = datetime.strptime(joining_date_str, '%Y-%m-%d').date()
        else:
            user.joining_date = None
        
        exit_date_str = request.form.get('exit_date', '').strip()
        if exit_date_str:
            user.exit_date = datetime.strptime(exit_date_str, '%Y-%m-%d').date()
        else:
            user.exit_date = None
        
        # File upload: Aadhar attachment
        aadhar_file = request.files.get('aadhar')
        if aadhar_file and aadhar_file.filename:
            import os
            import time
            from werkzeug.utils import secure_filename
            
            try:
                from PIL import Image
                HAS_PILLOW = True
            except ImportError:
                HAS_PILLOW = False
            
            filename = secure_filename(f"aadhar_{int(time.time())}_{aadhar_file.filename}")
            upload_folder = os.path.join(current_app.root_path, 'static', 'uploads', 'aadhar')
            os.makedirs(upload_folder, exist_ok=True)
            filepath = os.path.join(upload_folder, filename)
            
            aadhar_file.save(filepath)
            
            file_size = os.path.getsize(filepath)
            if file_size > 1024 * 1024 and HAS_PILLOW:
                try:
                    with Image.open(filepath) as img:
                        img.save(filepath, optimize=True, quality=60)
                except Exception:
                    pass
                    
            user.aadhar_attachment = f"/static/uploads/aadhar/{filename}"
            
        try:
            db.session.commit()
            log_activity('Edit Staff Master', f"Username: {user.username}, Role: {user.role}")
            flash(f"Staff Master '{user.username}' updated successfully.", 'success')
            return redirect(url_for('user_accounts.list_users'))
        except ValueError as ve:
            db.session.rollback()
            flash(str(ve), 'danger')
            return render_template('masters/user_account_form.html', form=form, title="Edit Staff Master", user=user, sa_exists=sa_exists)
        except Exception as e:
            db.session.rollback()
            flash(f"Error updating user: {str(e)}", 'danger')
            return render_template('masters/user_account_form.html', form=form, title="Edit Staff Master", user=user, sa_exists=sa_exists)
        
    return render_template('masters/user_account_form.html', form=form, title="Edit Staff Master", user=user, sa_exists=sa_exists)

@user_accounts_bp.route('/toggle-status/<int:id>', methods=['POST'])
@login_required
@admin_or_super_admin
def toggle_status(id):
    user = User.query.get_or_404(id)
    if user.role in ('Developer', 'Sub-Developer') or user.tenant_id != current_user.tenant_id:
        abort(403)
    # Admin users cannot toggle SUPER ADMIN status
    if current_user.role == 'admin' and user.role == 'SUPER ADMIN':
        abort(403)
    if user.id == current_user.id:
        flash('You cannot suspend your own account.', 'danger')
        return redirect(url_for('user_accounts.list_users'))
        
    if user.status == 'Active':
        user.status = 'Suspended'
        flash(f"Account '{user.username}' has been suspended.", 'warning')
    else:
        user.status = 'Active'
        flash(f"Account '{user.username}' is now active.", 'success')
        
    db.session.commit()
    log_activity('Toggle User Status', f"Username: {user.username}, Status: {user.status}")
    return redirect(url_for('user_accounts.list_users'))

@user_accounts_bp.route('/delete/<int:id>', methods=['POST'])
@login_required
@admin_or_super_admin
def delete_user(id):
    user = User.query.get_or_404(id)
    if user.role in ('Developer', 'Sub-Developer') or user.tenant_id != current_user.tenant_id:
        abort(403)
    # Admin users cannot delete SUPER ADMIN accounts
    if current_user.role == 'admin' and user.role == 'SUPER ADMIN':
        abort(403)
    if user.id == current_user.id:
        flash('You cannot delete your own account.', 'danger')
        return redirect(url_for('user_accounts.list_users'))
        
    user.is_active = False
    user.deleted_at = datetime.now(UTC).replace(tzinfo=None)
    user.updated_by = current_user.id
    db.session.commit()
    
    log_activity('Delete Staff Master', f"Username: {user.username}")
    flash(f"Staff Master '{user.username}' deleted successfully.", 'success')
    return redirect(url_for('user_accounts.list_users'))

@user_accounts_bp.route('/reset-password/<int:id>', methods=['POST'])
@login_required
@admin_or_super_admin
def reset_password(id):
    user = User.query.get_or_404(id)
    if user.role in ('Developer', 'Sub-Developer') or user.tenant_id != current_user.tenant_id:
        abort(403)
    # Admin users cannot reset SUPER ADMIN passwords
    if current_user.role == 'admin' and user.role == 'SUPER ADMIN':
        abort(403)
    
    import random
    rand_suffix = random.randint(1000, 9999)
    if not user.tenant_id:
        temp_pw = f"System@{rand_suffix}"
    elif user.role in ('users',):
        temp_pw = f"Resident@{rand_suffix}"
    else:
        temp_pw = f"Admin@{rand_suffix}"
    
    user.password_hash = generate_password_hash(temp_pw)
    db.session.commit()
    
    # Send the email using the same helper and workflow
    from app.utils.email import send_password_reset_email
    try:
        send_password_reset_email(user, temp_pw)
    except Exception as e:
        print(f"Failed to send reset password email: {e}")
    
    log_activity('Reset & Reveal User Password', f"Username: {user.username}")
    return jsonify({
        'success': True,
        'username': user.username,
        'temp_password': temp_pw
    })

@user_accounts_bp.route('/permissions')
@login_required
@super_admin_only
def configure_permissions():
    role = request.args.get('role', 'admin')
    
    perms = RoleMenuPermission.query.filter_by(role=role).all()
    active_keys = {p.menu_key for p in perms if p.is_visible}
    
    ROLE_LABELS = {
        'SUPER ADMIN': 'Super Admin',
        'admin': 'Admin',
        'Security Guard': 'Security Guard',
        'Staff': 'Staff',
        'users': 'Resident'
    }
    
    return render_template('masters/user_permissions.html', 
                           role=role, 
                           menus=MENUS, 
                           active_keys=active_keys, 
                           role_labels=ROLE_LABELS)

@user_accounts_bp.route('/permissions/save', methods=['POST'])
@login_required
@super_admin_only
def save_permissions():
    role = request.form.get('role')
    if not role:
        flash('Role is required.', 'danger')
        return redirect(url_for('user_accounts.configure_permissions'))
        
    all_keys = []
    for pk, pv in MENUS.items():
        all_keys.append(pk)
        if 'children' in pv:
            all_keys.extend(pv['children'].keys())
            
    submitted_keys = request.form.getlist('menu_keys')
    
    for key in all_keys:
        perm = RoleMenuPermission.query.filter_by(role=role, menu_key=key).first()
        is_visible = key in submitted_keys
        if perm:
            perm.is_visible = is_visible
        else:
            perm = RoleMenuPermission(role=role, menu_key=key, is_visible=is_visible)
            db.session.add(perm)
            
    db.session.commit()
    clear_permissions_cache()
    
    log_activity('Configure Role Permissions', f"Updated permissions for role: {role}")
    flash(f"Permissions for role '{role}' updated successfully.", 'success')
    return redirect(url_for('user_accounts.configure_permissions', role=role))
