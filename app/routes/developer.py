from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, session, current_app, abort
from flask_login import login_required, current_user, login_user, logout_user
from app.models import db, Tenant, User, AuditLog, Resident, Booking, VisitorEntry, Facility, Cluster, Tower, Flat, RoleMenuPermission, ParkingSetting, EmailSetting
from datetime import datetime, UTC, time
from werkzeug.security import generate_password_hash, check_password_hash
import json

developer_bp = Blueprint('developer', __name__)

@developer_bp.before_request
def restrict_to_developers():
    if request.path.startswith('/static/'):
        return
        
    if request.endpoint in ('developer.developer_login', 'developer.stop_impersonation', 'developer.api_backup_trigger'):
        return
        
    if not current_user.is_authenticated:
        return redirect(url_for('developer.developer_login'))
        
    if current_user.role not in ('Developer', 'Sub-Developer'):
        abort(403)

def check_developer(module=None, tenant_id=None):
    if not current_user or not current_user.is_authenticated:
        abort(403)
    if current_user.role == 'Developer':
        return  # Primary developer has unrestricted access
    if current_user.role == 'Sub-Developer':
        perms = current_user.get_developer_permissions()
        if module:
            allowed_modules = perms.get('allowed_modules', [])
            if module not in allowed_modules:
                abort(403)
        if tenant_id:
            allowed_tenants = perms.get('allowed_tenant_ids', [])
            # If allowed_tenants is empty, it means all tenants (unrestricted tenants)
            if allowed_tenants and tenant_id not in allowed_tenants:
                abort(403)
        return
    abort(403)

def check_primary_developer():
    if not current_user or not current_user.is_authenticated or current_user.role != 'Developer':
        abort(403)

def seed_new_tenant(tenant_id, rwa_name, email, temp_password, num_towers, floors_count, flats_count):
    from werkzeug.security import generate_password_hash
    
    # 1. Create a default Cluster
    cluster = Cluster(tenant_id=tenant_id, name=rwa_name, description="Default Cluster for " + rwa_name, is_default=True, status="Active")
    db.session.add(cluster)
    db.session.flush()
    yield {"step": "cluster", "message": "Creating Cluster...", "clusters": 1, "towers": 0, "flats": 0, "users": 0, "facilities": 0}
    
    first_tower_id = None
    first_flat_id = None
    towers_created = 0
    flats_created = 0
    
    # 2. Create Towers and Flats
    if num_towers > 0:
        for t_idx in range(1, num_towers + 1):
            tower_name = f"T{t_idx}"
            tower = Tower(tenant_id=tenant_id, name=tower_name, cluster_id=cluster.id, floors_count=floors_count, status="Active")
            db.session.add(tower)
            db.session.flush()
            towers_created += 1
            if t_idx == 1:
                first_tower_id = tower.id
            
            yield {"step": "towers", "message": f"Creating Towers ({towers_created}/{num_towers})...", "clusters": 1, "towers": towers_created, "flats": flats_created, "users": 0, "facilities": 0}
            
            if floors_count > 0 and flats_count > 0:
                for floor in range(1, floors_count + 1):
                    for flat in range(1, flats_count + 1):
                        flat_num = f"{floor}{flat:02d}"
                        flat_obj = Flat(
                            tenant_id=tenant_id,
                            flat_number=flat_num,
                            flat_type="3BHK",
                            area=1200,
                            owner_name="Vacant",
                            status="Vacant",
                            tower_id=tower.id,
                            cluster_id=cluster.id
                        )
                        db.session.add(flat_obj)
                        flats_created += 1
                        if t_idx == 1 and floor == 1 and flat == 1:
                            first_flat_id = flat_obj.id
                db.session.flush()
                yield {"step": "flats", "message": f"Creating Flats ({flats_created} created)...", "clusters": 1, "towers": towers_created, "flats": flats_created, "users": 0, "facilities": 0}

    # 3. Create Super Admin account
    admin_email = email
    existing_email_user = User.query.execution_options(skip_tenant_filter=True).filter_by(email=admin_email).first()
    if existing_email_user:
        admin_email = f"admin_{tenant_id}@smartcity.com"

    super_admin = User(
        id=tenant_id * 10 + 1,
        tenant_id=tenant_id,
        username=email.split('@')[0] + f"_{tenant_id}",
        email=admin_email,
        password_hash=generate_password_hash(temp_password),
        role='SUPER ADMIN',
        status='Active',
        is_active=True
    )
    db.session.add(super_admin)
    db.session.flush()
    yield {"step": "super_admin", "message": "Creating Super Admin...", "clusters": 1, "towers": towers_created, "flats": flats_created, "users": 1, "facilities": 0}
    
    # 4. Create Resident User and Resident profile if towers/flats exist
    users_created = 1
    if first_tower_id and first_flat_id:
        res_user = User(
            tenant_id=tenant_id,
            username="9876543210_" + str(tenant_id),
            email="resident_" + str(tenant_id) + "@clusterfms.com",
            password_hash=generate_password_hash("resident123"),
            role="users",
            status="Active",
            is_active=True
        )
        db.session.add(res_user)
        db.session.flush()
        users_created += 1
        
        resident = Resident(
            tenant_id=tenant_id,
            name="Test Resident",
            user_id=res_user.id,
            cluster_id=cluster.id,
            tower_id=first_tower_id,
            flat_id=first_flat_id,
            type="Owner",
            mobile="9876543210",
            email=res_user.email,
            status="Active",
            is_active=True,
            family_members='[]',
            vehicle_details='[]'
        )
        db.session.add(resident)
        db.session.flush()
        
        # Mark flat occupied
        flat_obj = Flat.query.execution_options(skip_tenant_filter=True).get(first_flat_id)
        if flat_obj:
            flat_obj.owner_name = "Test Resident"
            flat_obj.status = "Occupied"
            db.session.flush()
            
        yield {"step": "resident", "message": "Creating Test Resident...", "clusters": 1, "towers": towers_created, "flats": flats_created, "users": users_created, "facilities": 0}
    
    # 5. Seed AppSettings
    from app.models import AppSetting
    default_app_settings = {
        'system_timezone': 'Asia/Kolkata',
        'rwa_name': rwa_name
    }
    for k, v in default_app_settings.items():
        s = AppSetting(tenant_id=tenant_id, key=k, value=v)
        db.session.add(s)
        
    # 6. Seed Parking Settings
    default_parking_settings = {
        'vehicle_limit_per_flat': '2',
        'visitor_slot_limit': '15',
        'overnight_parking_allowed': 'Yes',
        'overnight_charge': '100',
        'visitor_prefixes': 'V,VIS'
    }
    for k, v in default_parking_settings.items():
        s = ParkingSetting(tenant_id=tenant_id, key=k, value=v)
        db.session.add(s)
        
    # 7. Seed default permissions
    from app.utils.permissions import MENUS
    for parent_key, parent_val in MENUS.items():
        for role, visible in parent_val['defaults'].items():
            perm = RoleMenuPermission(tenant_id=tenant_id, role=role, menu_key=parent_key, is_visible=visible)
            db.session.add(perm)
        if 'children' in parent_val:
            for child_key, child_val in parent_val['children'].items():
                for role, visible in child_val['defaults'].items():
                    perm = RoleMenuPermission(tenant_id=tenant_id, role=role, menu_key=child_key, is_visible=visible)
                    db.session.add(perm)
                    
    # 8. Seed Default Facilities (One default bookable facility named Party Hall)
    facility = Facility(
        tenant_id=tenant_id, 
        name="Party Hall", 
        code="PARTY", 
        capacity=200, 
        category="Social", 
        is_bookable=True, 
        opening_hour=time(10, 0), 
        closing_hour=time(18, 0), 
        status="Active"
    )
    db.session.add(facility)
    db.session.flush()
    yield {"step": "facility", "message": "Creating Default Facility (Party Hall)...", "clusters": 1, "towers": towers_created, "flats": flats_created, "users": users_created, "facilities": 1}
    
    yield {"step": "config", "message": "Applying Default Configuration...", "clusters": 1, "towers": towers_created, "flats": flats_created, "users": users_created, "facilities": 1}

@developer_bp.route('/login', methods=['GET', 'POST'])
def developer_login():
    if current_user.is_authenticated:
        if current_user.role in ('Developer', 'Sub-Developer'):
            return redirect(url_for('developer.dashboard'))
        else:
            logout_user()
            
    from app.forms import DeveloperLoginForm
    form = DeveloperLoginForm()
    
    if form.validate_on_submit():
        user = User.query.execution_options(skip_tenant_filter=True).filter_by(
            username=form.username.data,
            tenant_id=None
        ).first()
        
        if user and user.role in ('Developer', 'Sub-Developer'):
            if check_password_hash(user.password_hash, form.password.data):
                login_user(user)
                session.permanent = True
                session['is_developer'] = True
                flash('Welcome to the Developer Portal!', 'success')
                return redirect(url_for('developer.dashboard'))
                
        flash('Invalid username or password.', 'danger')
        
    return render_template('developer/login.html', form=form)

@developer_bp.route('/dashboard')
@login_required
def dashboard():
    check_developer()
    # Bypass tenant filtering to show total counts
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
    users = User.query.execution_options(skip_tenant_filter=True).filter(~User.role.in_(['Developer', 'Sub-Developer'])).all()
    residents = Resident.query.execution_options(skip_tenant_filter=True).filter_by(is_active=True).all()
    bookings_today = Booking.query.execution_options(skip_tenant_filter=True).filter(Booking.booking_date == datetime.now().date()).count()
    visitors_today = VisitorEntry.query.execution_options(skip_tenant_filter=True).filter(VisitorEntry.entry_time >= datetime.now().replace(hour=0, minute=0, second=0)).count()
    
    # Map active tenant IDs for filtering
    active_tenant_ids = {t.id for t in tenants if t.deleted_at is None and t.status == 'Active'}
    
    # Suspended, trial, active RWA statistics
    active_count = len([t for t in tenants if t.status == 'Active' and t.deleted_at is None])
    suspended_count = len([t for t in tenants if t.status in ('Suspended', 'Inactive') and t.deleted_at is None])
    expired_count = len([t for t in tenants if t.status == 'Expired' and t.deleted_at is None])
    trial_count = len([t for t in tenants if t.subscription_plan == 'Trial' and t.deleted_at is None])
    
    # Count only active users/residents belonging to active tenants
    users_active_tenant = [u for u in users if u.tenant_id in active_tenant_ids]
    residents_active_tenant = [r for r in residents if r.tenant_id in active_tenant_ids]
    
    admin_count = len([u for u in users_active_tenant if u.role == 'SUPER ADMIN'])
    guard_count = len([u for u in users_active_tenant if u.role == 'Security Guard'])
    active_users_count = len([u for u in users_active_tenant if u.status == 'Active' and u.is_active])
    
    # Diagnostic counts per tenant (grouped by tenant_id)
    flat_data = db.session.query(Flat.tenant_id, db.func.count(Flat.id)).execution_options(skip_tenant_filter=True).filter(Flat.is_active.is_not(False)).group_by(Flat.tenant_id).all()
    tower_data = db.session.query(Tower.tenant_id, db.func.count(Tower.id)).execution_options(skip_tenant_filter=True).filter(Tower.is_active.is_not(False)).group_by(Tower.tenant_id).all()
    cluster_data = db.session.query(Cluster.tenant_id, db.func.count(Cluster.id)).execution_options(skip_tenant_filter=True).filter(Cluster.is_active.is_not(False)).group_by(Cluster.tenant_id).all()
    user_data = db.session.query(User.tenant_id, db.func.count(User.id)).execution_options(skip_tenant_filter=True).filter(~User.role.in_(['Developer', 'Sub-Developer'])).group_by(User.tenant_id).all()
    
    flat_counts = {t_id: count for t_id, count in flat_data if t_id is not None}
    tower_counts = {t_id: count for t_id, count in tower_data if t_id is not None}
    cluster_counts = {t_id: count for t_id, count in cluster_data if t_id is not None}
    user_counts = {t_id: count for t_id, count in user_data if t_id is not None}
    
    # Query SMTP configuration status per tenant
    from app.models import EmailSetting
    smtp_settings = EmailSetting.query.execution_options(skip_tenant_filter=True).all()
    smtp_configured_tenants = {s.tenant_id for s in smtp_settings if s.tenant_id is not None}
    
    db_uri = current_app.config.get('SQLALCHEMY_DATABASE_URI', '')
    if db_uri.startswith('sqlite:'):
        DB_NAME = db_uri.split('/')[-1]
    else:
        DB_NAME = db_uri.split('/')[-1].split('?')[0]
    
    return render_template(
        'developer/dashboard.html',
        total_rwas=len([t for t in tenants if t.deleted_at is None]),
        active_rwas=active_count,
        inactive_rwas=suspended_count,
        expired_rwas=expired_count,
        trial_rwas=trial_count,
        total_residents=len(residents_active_tenant),
        total_users=len([u for u in users if u.tenant_id in {t.id for t in tenants if t.deleted_at is None}]),
        total_active_users=active_users_count,
        total_admins=admin_count,
        total_guards=guard_count,
        bookings_today=bookings_today,
        visitors_today=visitors_today,
        tenants=tenants,
        flat_counts=flat_counts,
        tower_counts=tower_counts,
        cluster_counts=cluster_counts,
        user_counts=user_counts,
        smtp_configured_tenants=smtp_configured_tenants,
        db_name=DB_NAME
    )


@developer_bp.route('/dashboard/tenants-data')
@login_required
def dashboard_tenants_data():
    check_developer()
    from sqlalchemy import or_
    from app.models import EmailSetting

    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()

    query = Tenant.query.execution_options(skip_tenant_filter=True).filter(Tenant.deleted_at.is_(None))

    if current_user.role == 'Sub-Developer':
        perms = current_user.get_developer_permissions()
        allowed_tenants = perms.get('allowed_tenant_ids', [])
        if allowed_tenants:
            query = query.filter(Tenant.id.in_(allowed_tenants))

    total_records = query.count()

    if search_value:
        search_pattern = f'%{search_value}%'
        query = query.filter(
            or_(
                Tenant.id.like(search_pattern),
                Tenant.name.ilike(search_pattern),
                Tenant.society_name.ilike(search_pattern),
                Tenant.subdomain.ilike(search_pattern),
                Tenant.status.ilike(search_pattern)
            )
        )
    filtered_count = query.count()

    order_col_idx = request.args.get('order[0][column]', 0, type=int)
    order_dir = request.args.get('order[0][dir]', 'asc')
    col_map = {0: Tenant.id, 1: Tenant.name, 2: Tenant.society_name, 3: Tenant.subdomain}
    sort_col = col_map.get(order_col_idx, Tenant.id)
    query = query.order_by(sort_col.asc() if order_dir == 'asc' else sort_col.desc())

    tenants = query.offset(start).limit(length).all()
    tenant_ids = [t.id for t in tenants]

    # Batch counts
    flat_data = dict(db.session.query(Flat.tenant_id, db.func.count(Flat.id)).execution_options(skip_tenant_filter=True).filter(Flat.tenant_id.in_(tenant_ids), Flat.is_active.is_not(False)).group_by(Flat.tenant_id).all())
    tower_data = dict(db.session.query(Tower.tenant_id, db.func.count(Tower.id)).execution_options(skip_tenant_filter=True).filter(Tower.tenant_id.in_(tenant_ids), Tower.is_active.is_not(False)).group_by(Tower.tenant_id).all())
    cluster_data = dict(db.session.query(Cluster.tenant_id, db.func.count(Cluster.id)).execution_options(skip_tenant_filter=True).filter(Cluster.tenant_id.in_(tenant_ids), Cluster.is_active.is_not(False)).group_by(Cluster.tenant_id).all())
    user_data = dict(db.session.query(User.tenant_id, db.func.count(User.id)).execution_options(skip_tenant_filter=True).filter(User.tenant_id.in_(tenant_ids), ~User.role.in_(['Developer', 'Sub-Developer'])).group_by(User.tenant_id).all())
    smtp_configured = {es.tenant_id for es in EmailSetting.query.execution_options(skip_tenant_filter=True).all() if es.tenant_id and es.smtp_host and es.smtp_username}

    data = []
    for t in tenants:
        data.append({
            'id': t.id,
            'name': t.name,
            'society_name': t.society_name or 'N/A',
            'subdomain': t.subdomain or '-',
            'email': t.email or '-',
            'clusters': cluster_data.get(t.id, 0),
            'towers': tower_data.get(t.id, 0),
            'flats': flat_data.get(t.id, 0),
            'users': user_data.get(t.id, 0),
            'smtp_configured': t.id in smtp_configured,
            'subscription_plan': t.subscription_plan or '-',
            'status': t.status or 'Active'
        })

    return jsonify({'draw': draw, 'recordsTotal': total_records, 'recordsFiltered': filtered_count, 'data': data})


@developer_bp.route('/tenants')
@login_required
def tenants_list():
    check_developer('tenants')
    return render_template('developer/tenants.html')


@developer_bp.route('/tenants/data')
@login_required
def tenants_data():
    check_developer('tenants')
    from sqlalchemy import or_
    
    # DataTables server-side parameters
    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()
    
    query = Tenant.query.execution_options(skip_tenant_filter=True).filter(Tenant.deleted_at.is_(None))
    
    # Filter visible tenants if Sub-Developer is restricted to specific tenants
    if current_user.role == 'Sub-Developer':
        perms = current_user.get_developer_permissions()
        allowed_tenants = perms.get('allowed_tenant_ids', [])
        if allowed_tenants:
            query = query.filter(Tenant.id.in_(allowed_tenants))
            
    total_records = query.count()
    
    if search_value:
        search_pattern = f'%{search_value}%'
        query = query.filter(
            or_(
                Tenant.id.like(search_pattern),
                Tenant.name.ilike(search_pattern),
                Tenant.society_name.ilike(search_pattern),
                Tenant.subdomain.ilike(search_pattern),
                Tenant.city.ilike(search_pattern),
                Tenant.state.ilike(search_pattern),
                Tenant.subscription_plan.ilike(search_pattern),
                Tenant.status.ilike(search_pattern)
            )
        )
        
    filtered_count = query.count()
    
    # Sorting
    order_col_idx = request.args.get('order[0][column]', 0, type=int)
    order_dir = request.args.get('order[0][dir]', 'asc')
    
    col_map = {
        0: Tenant.id,
        1: Tenant.name,
        2: Tenant.society_name,
        3: Tenant.subdomain,
        4: Tenant.city,
        5: Tenant.subscription_plan,
        6: Tenant.subscription_expiry_date,
        9: Tenant.status
    }
    sort_col = col_map.get(order_col_idx, Tenant.id)
    if order_dir == 'asc':
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())
        
    # Pagination
    tenants = query.offset(start).limit(length).all()
    
    # Load all EmailSetting configurations to map SMTP config status efficiently
    from app.models import EmailSetting
    email_settings = EmailSetting.query.execution_options(skip_tenant_filter=True).all()
    configured_tenant_ids = {
        es.tenant_id for es in email_settings 
        if es.tenant_id and es.smtp_host and es.smtp_username
    }
    
    data = []
    for t in tenants:
        data.append({
            'id': t.id,
            'name': t.name,
            'society_name': t.society_name or '-',
            'subdomain': t.subdomain or '-',
            'city': t.city or '-',
            'state': t.state or '-',
            'subscription_plan': t.subscription_plan or '-',
            'subscription_expiry_date': t.subscription_expiry_date.strftime('%d %b %Y') if t.subscription_expiry_date else 'Never',
            'status': t.status or 'Active',
            'smtp_fallback_enabled': t.smtp_fallback_enabled,
            'smtp_configured': t.id in configured_tenant_ids
        })
        
    return jsonify({
        'draw': draw,
        'recordsTotal': total_records,
        'recordsFiltered': filtered_count,
        'data': data
    })

@developer_bp.route('/tenants/smtp-fallback/<int:tenant_id>', methods=['POST'])
@login_required
def toggle_smtp_fallback(tenant_id):
    check_developer('tenants')
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get_or_404(tenant_id)
    tenant.smtp_fallback_enabled = not tenant.smtp_fallback_enabled
    db.session.commit()
    return jsonify({
        'success': True,
        'smtp_fallback_enabled': tenant.smtp_fallback_enabled,
        'message': f"SMTP Fallback {'enabled' if tenant.smtp_fallback_enabled else 'disabled'} successfully."
    })

def safe_int(value, default=0):
    if not value:
        return default
    try:
        return int(value)
    except (ValueError, TypeError):
        return default

@developer_bp.route('/tenants/create', methods=['GET', 'POST'])
@login_required
def create_tenant():
    check_developer('tenants')
    if request.method == 'POST':
        name = request.form.get('name')
        society_name = request.form.get('society_name')
        cluster_name = request.form.get('cluster_name')
        subdomain = request.form.get('subdomain')
        email = request.form.get('email')
        mobile = request.form.get('mobile')
        
        num_towers = safe_int(request.form.get('number_of_towers'), 0)
        floors_count = safe_int(request.form.get('floors_per_tower'), 0)
        flats_count = safe_int(request.form.get('flats_per_floor'), 0)

        # Checking subdomain uniqueness
        existing = Tenant.query.execution_options(skip_tenant_filter=True).filter_by(subdomain=subdomain).first()
        if existing:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return jsonify({'error': "Subdomain already exists."}), 400
            flash("Subdomain already exists.", "danger")
            # Build temporary tenant to preserve entered values in form
            temp_tenant = Tenant(
                name=name, society_name=society_name, cluster_name=cluster_name, subdomain=subdomain,
                email=email, mobile=mobile, country=request.form.get('country', 'India'),
                state=request.form.get('state'), city=request.form.get('city'), address=request.form.get('address'),
                pin_code=request.form.get('pin_code'), gst_number=request.form.get('gst_number'),
                registration_number=request.form.get('registration_number'), number_of_towers=num_towers,
                floors_per_tower=floors_count, flats_per_floor=flats_count
            )
            return render_template('developer/tenant_form.html', tenant=temp_tenant, is_edit=False)

        # Checking admin email uniqueness
        existing_email = User.query.execution_options(skip_tenant_filter=True).filter_by(email=email).first()
        if existing_email:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return jsonify({'error': "Super Admin email is already registered in the system."}), 400
            flash("Super Admin email is already registered in the system.", "danger")
            temp_tenant = Tenant(
                name=name, society_name=society_name, cluster_name=cluster_name, subdomain=subdomain,
                email=email, mobile=mobile, country=request.form.get('country', 'India'),
                state=request.form.get('state'), city=request.form.get('city'), address=request.form.get('address'),
                pin_code=request.form.get('pin_code'), gst_number=request.form.get('gst_number'),
                registration_number=request.form.get('registration_number'), number_of_towers=num_towers,
                floors_per_tower=floors_count, flats_per_floor=flats_count
            )
            return render_template('developer/tenant_form.html', tenant=temp_tenant, is_edit=False)
            
        # Get the next sequential tenant ID
        max_tenant = db.session.query(db.func.max(Tenant.id)).execution_options(skip_tenant_filter=True).scalar()
        next_tenant_id = (max_tenant or 0) + 1

        tenant = Tenant(
            id=next_tenant_id,
            name=name,
            society_name=society_name,
            cluster_name=cluster_name,
            subdomain=subdomain,
            email=email,
            mobile=mobile,
            country=request.form.get('country', 'India'),
            state=request.form.get('state'),
            city=request.form.get('city'),
            address=request.form.get('address'),
            pin_code=request.form.get('pin_code'),
            gst_number=request.form.get('gst_number'),
            registration_number=request.form.get('registration_number'),
            number_of_towers=num_towers,
            floors_per_tower=floors_count,
            flats_per_floor=flats_count,
            default_currency=request.form.get('default_currency', 'INR'),
            time_zone=request.form.get('time_zone', 'Asia/Kolkata'),
            theme_color=request.form.get('theme_color', '#0d6efd'),
            enabled_features='["visitor_mgmt", "facility_hub", "parking", "communication", "operations", "master_data"]',
            smtp_fallback_enabled=True,
            status='Active'
        )
        
        # Validate that infrastructure details are positive values
        if num_towers <= 0 or floors_count <= 0 or flats_count <= 0:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return jsonify({'error': "Number of Towers, Floors per Tower, and Flats per Floor are required and must be greater than 0."}), 400
            flash("Number of Towers, Floors per Tower, and Flats per Floor are required and must be greater than 0.", "danger")
            return render_template('developer/tenant_form.html', tenant=tenant, is_edit=False)
            
        db.session.add(tenant)
        db.session.flush() # Flush to database to obtain tenant.id without committing
        
        # Temp Password & Seeding
        temp_pwd = "Welcome@" + str(tenant.id)
        
        from flask import Response, stream_with_context
        def generate():
            try:
                # Step 1: Creating Tenant
                yield json.dumps({"step": "tenant", "message": "Creating Tenant...", "clusters": 0, "towers": 0, "flats": 0, "users": 0, "facilities": 0}) + "\n"
                
                # Consume the seed generator and stream updates
                for update in seed_new_tenant(
                    tenant.id,
                    name,
                    email,
                    temp_pwd,
                    num_towers,
                    floors_count,
                    flats_count
                ):
                    yield json.dumps(update) + "\n"
                    
                # Step 9: Finalizing Setup...
                yield json.dumps({
                    "step": "finalize", 
                    "message": "Finalizing Setup...", 
                    "clusters": 1, 
                    "towers": num_towers, 
                    "flats": num_towers * floors_count * flats_count, 
                    "users": 2, 
                    "facilities": 1
                }) + "\n"
                
                try:
                    from flask import current_app
                    log_file = os.path.join(current_app.root_path, '..', 'diagnostics', 'emails_sent.log')
                    os.makedirs(os.path.dirname(log_file), exist_ok=True)
                    with open(log_file, "a") as f:
                        f.write(f"[{datetime.now()}] Welcome email sent to {email} for tenant {name} (ID: {tenant.id}). Temp Password: {temp_pwd}\n")
                except Exception:
                    pass
                    
                # Commit the entire transaction atomically
                db.session.commit()
                flash(f"Tenant '{name}' created successfully! Temp Password: {temp_pwd}", "success")
                
                yield json.dumps({
                    "step": "success",
                    "message": "Onboarding Complete!",
                    "redirect_url": url_for('developer.edit_tenant', tenant_id=tenant.id)
                }) + "\n"
                
            except Exception as e:
                db.session.rollback()
                yield json.dumps({"step": "error", "message": str(e)}) + "\n"
                
        return Response(stream_with_context(generate()), content_type='application/x-ndjson')
        
    return render_template('developer/tenant_form.html', is_edit=False)

@developer_bp.route('/tenants/edit/<int:tenant_id>', methods=['GET', 'POST'])
@login_required
def edit_tenant(tenant_id):
    check_developer('tenants', tenant_id)
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get_or_404(tenant_id)
    if request.method == 'POST':
        tenant.name = request.form.get('name')
        tenant.society_name = request.form.get('society_name')
        tenant.cluster_name = request.form.get('cluster_name')
        tenant.subdomain = request.form.get('subdomain')
        tenant.email = request.form.get('email')
        tenant.mobile = request.form.get('mobile')
        
        # Location & Business Registry fields
        tenant.city = request.form.get('city')
        tenant.state = request.form.get('state')
        tenant.country = request.form.get('country')
        tenant.address = request.form.get('address')
        tenant.pin_code = request.form.get('pin_code')
        tenant.gst_number = request.form.get('gst_number')
        tenant.registration_number = request.form.get('registration_number')
        
        tenant.theme_color = request.form.get('theme_color')
        tenant.app_name = request.form.get('app_name', 'Cluster FMS')
        tenant.footer = request.form.get('footer')
        db.session.commit()
        flash("Tenant details updated successfully.", "success")
        return redirect(url_for('developer.tenants_list'))
    return render_template('developer/tenant_form.html', tenant=tenant, is_edit=True)

@developer_bp.route('/tenants/create-admin/<int:tenant_id>', methods=['POST'])
@login_required
def create_tenant_admin(tenant_id):
    check_developer('tenants', tenant_id)
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get_or_404(tenant_id)
    
    username = request.form.get('username')
    email = request.form.get('email')
    password = request.form.get('password')
    
    if not username or not email or not password:
        return jsonify({'success': False, 'message': 'All fields (username, email, password) are required.'}), 400
        
    existing = User.query.execution_options(skip_tenant_filter=True).filter(
        (User.username == username) | (User.email == email)
    ).first()
    if existing:
        return jsonify({'success': False, 'message': 'Username or email already exists in the system.'}), 400
        
    from werkzeug.security import generate_password_hash
    new_admin = User(
        tenant_id=tenant_id,
        username=username,
        email=email,
        password_hash=generate_password_hash(password),
        role='SUPER ADMIN',
        status='Active',
        is_active=True
    )
    db.session.add(new_admin)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': f"Super Admin user '{username}' created successfully for tenant {tenant.name}."
    })

@developer_bp.route('/tenants/status/<int:tenant_id>/<string:status>')
@login_required
def change_tenant_status(tenant_id, status):
    check_developer('tenants', tenant_id)
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get_or_404(tenant_id)
    if status in ('Active', 'Suspended', 'Inactive', 'Expired'):
        tenant.status = status
        db.session.commit()
        flash(f"Tenant status changed to {status}.", "success")
    return redirect(url_for('developer.tenants_list'))

@developer_bp.route('/tenants/delete/<int:tenant_id>')
@login_required
def delete_tenant(tenant_id):
    import os
    check_developer('tenants', tenant_id)
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get_or_404(tenant_id)
    
    try:
        # Collect all file URLs before we start deleting database rows
        file_urls = set()
        
        if tenant.logo:
            file_urls.add(tenant.logo)
            
        users = User.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=tenant_id).all()
        for u in users:
            if u.profile_picture:
                file_urls.add(u.profile_picture)
                
        residents = Resident.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=tenant_id).all()
        for r in residents:
            if r.profile_photo:
                file_urls.add(r.profile_photo)
                
        from app.models import Visitor, VisitorExit, VisitorPhoto, VisitorBlacklist
        
        visitors = Visitor.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=tenant_id).all()
        for v in visitors:
            if v.photo_url:
                file_urls.add(v.photo_url)
                
        visitor_exits = VisitorExit.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=tenant_id).all()
        for ve in visitor_exits:
            if ve.photo_url:
                file_urls.add(ve.photo_url)
                
        visitor_photos = VisitorPhoto.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=tenant_id).all()
        for vp in visitor_photos:
            if vp.photo_url:
                file_urls.add(vp.photo_url)
                
        visitor_blacklists = VisitorBlacklist.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=tenant_id).all()
        for vb in visitor_blacklists:
            if vb.photo_url:
                file_urls.add(vb.photo_url)

        # Helper to delete files from filesystem safely
        for url in file_urls:
            if not url:
                continue
            path_parts = url.split('/static/')
            relative_path = path_parts[-1] if len(path_parts) > 1 else url
            relative_path = relative_path.lstrip('/')
            abs_path = os.path.join(current_app.root_path, relative_path)
            if os.path.exists(abs_path) and os.path.isfile(abs_path):
                try:
                    os.remove(abs_path)
                except Exception as file_err:
                    current_app.logger.error(f"Failed to delete file {abs_path}: {file_err}")

        # Get all subclasses of db.Model recursively
        def get_all_subclasses(cls):
            subclasses = set(cls.__subclasses__())
            for s in cls.__subclasses__():
                subclasses.update(get_all_subclasses(s))
            return subclasses

        all_models = get_all_subclasses(db.Model)
        
        # Define a safe order of deletion to satisfy foreign keys
        explicit_order = [
            'VisitorExit', 'VisitorEntry', 'VisitorApproval', 'VisitorPhoto', 'VisitorNotification',
            'VisitorAudit', 'VisitorBlacklist', 'VisitorQRPass', 'VisitorOTPPass', 'VisitorSetting',
            'Visitor', 'ParkingTransaction', 'ParkingSlot', 'ParkingSetting', 'ParkingZone',
            'Booking', 'Attendance', 'Complaint', 'Notice', 'AuditLog', 'QRCode', 'Notification',
            'DeviceLog', 'Device', 'DeviceIntegration', 'ServiceRequestField', 'ServiceRequest',
            'DemoEnquiry', 'ContactRequest', 'EmailSetting', 'AppSetting', 'RoleMenuPermission',
            'Resident', 'Flat', 'Tower', 'Cluster', 'User'
        ]
        
        def get_sort_key(model_cls):
            name = model_cls.__name__
            if name in explicit_order:
                return explicit_order.index(name)
            return -1 # Delete unlisted models first
            
        sorted_models = sorted(
            [m for m in all_models if hasattr(m, 'tenant_id') and m.__name__ != 'AbstractBaseModel'],
            key=get_sort_key
        )
        
        # Execute deletions in transaction
        for model in sorted_models:
            db.session.query(model).execution_options(skip_tenant_filter=True).filter(model.tenant_id == tenant_id).delete(synchronize_session=False)
            
        # Delete the Tenant itself
        db.session.delete(tenant)
        db.session.commit()
        
        flash(f"Tenant '{tenant.name}' and all associated records and files have been permanently hard deleted.", "danger")
        
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Failed to hard delete tenant {tenant_id}: {e}")
        flash(f"Error during cascading deletion: {str(e)}", "danger")

    return redirect(url_for('developer.tenants_list'))

@developer_bp.route('/tenants/clone/<int:tenant_id>', methods=['POST'])
@login_required
def clone_tenant(tenant_id):
    check_developer('tenants', tenant_id)
    source = Tenant.query.execution_options(skip_tenant_filter=True).get_or_404(tenant_id)
    new_subdomain = request.form.get('clone_subdomain')
    new_name = request.form.get('clone_name')
    
    existing = Tenant.query.execution_options(skip_tenant_filter=True).filter_by(subdomain=new_subdomain).first()
    if existing:
        flash("Subdomain already exists.", "danger")
        return redirect(url_for('developer.tenants_list'))
        
    # Get the next sequential tenant ID
    max_tenant = db.session.query(db.func.max(Tenant.id)).execution_options(skip_tenant_filter=True).scalar()
    next_tenant_id = (max_tenant or 0) + 1

    cloned = Tenant(
        id=next_tenant_id,
        name=new_name,
        society_name=source.society_name,
        cluster_name=source.cluster_name,
        subdomain=new_subdomain,
        email=source.email,
        mobile=source.mobile,
        country=source.country,
        state=source.state,
        city=source.city,
        theme_color=source.theme_color,
        enabled_features=source.enabled_features,
        number_of_towers=source.number_of_towers,
        floors_per_tower=source.floors_per_tower,
        flats_per_floor=source.flats_per_floor,
        status='Active'
    )
    db.session.add(cloned)
    db.session.commit()
    
    cloned_email = source.email
    if cloned_email:
        email_clash = User.query.execution_options(skip_tenant_filter=True).filter_by(email=cloned_email).first()
        if email_clash:
            cloned_email = source.email.replace('@', f"_{cloned.id}@")
            
    # Seed new tenant using original configurations (consuming generator)
    for _ in seed_new_tenant(
        cloned.id, 
        new_name, 
        cloned_email, 
        "Welcome@" + str(cloned.id), 
        source.number_of_towers, 
        source.floors_per_tower, 
        source.flats_per_floor
    ):
        pass
    flash(f"Tenant cloned successfully as '{new_name}'!", "success")
    return redirect(url_for('developer.tenants_list'))

@developer_bp.route('/subscriptions')
@login_required
def subscriptions():
    check_developer('subscriptions')
    return render_template('developer/subscriptions.html')


@developer_bp.route('/subscriptions/data')
@login_required
def subscriptions_data():
    check_developer('subscriptions')
    from sqlalchemy import or_
    
    # DataTables server-side parameters
    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()
    
    query = Tenant.query.execution_options(skip_tenant_filter=True).filter(Tenant.deleted_at.is_(None))
    
    # Filter visible tenants if Sub-Developer is restricted to specific tenants
    if current_user.role == 'Sub-Developer':
        perms = current_user.get_developer_permissions()
        allowed_tenants = perms.get('allowed_tenant_ids', [])
        if allowed_tenants:
            query = query.filter(Tenant.id.in_(allowed_tenants))
            
    total_records = query.count()
    
    if search_value:
        search_pattern = f'%{search_value}%'
        query = query.filter(
            or_(
                Tenant.id.like(search_pattern),
                Tenant.name.ilike(search_pattern),
                Tenant.subscription_plan.ilike(search_pattern),
                Tenant.status.ilike(search_pattern),
                Tenant.payment_status.ilike(search_pattern)
            )
        )
        
    filtered_count = query.count()
    
    # Sorting
    order_col_idx = request.args.get('order[0][column]', 0, type=int)
    order_dir = request.args.get('order[0][dir]', 'asc')
    
    col_map = {
        0: Tenant.id,
        1: Tenant.name,
        2: Tenant.subscription_plan,
        3: Tenant.status,
        4: Tenant.subscription_expiry_date,
        5: Tenant.user_limit,
        6: Tenant.tower_limit,
        7: Tenant.facility_limit,
        8: Tenant.payment_status
    }
    sort_col = col_map.get(order_col_idx, Tenant.id)
    if order_dir == 'asc':
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())
        
    # Pagination
    tenants = query.offset(start).limit(length).all()
    
    data = []
    for t in tenants:
        data.append({
            'id': t.id,
            'name': t.name,
            'subscription_plan': t.subscription_plan or 'Trial',
            'status': t.status or 'Active',
            'subscription_expiry_date_formatted': t.subscription_expiry_date.strftime('%d %b %Y') if t.subscription_expiry_date else 'Unlimited (Lifetime)',
            'subscription_expiry_date_raw': t.subscription_expiry_date.strftime('%Y-%m-%d') if t.subscription_expiry_date else '',
            'user_limit': t.user_limit or 0,
            'tower_limit': t.tower_limit or 0,
            'visitor_limit': t.visitor_limit or 0,
            'facility_limit': t.facility_limit or 0,
            'payment_status': t.payment_status or 'Unpaid'
        })
        
    return jsonify({
        'draw': draw,
        'recordsTotal': total_records,
        'recordsFiltered': filtered_count,
        'data': data
    })

@developer_bp.route('/subscriptions/edit/<int:tenant_id>', methods=['POST'])
@login_required
def edit_subscription(tenant_id):
    check_developer('subscriptions', tenant_id)
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get_or_404(tenant_id)
    tenant.subscription_plan = request.form.get('subscription_plan')
    expiry = request.form.get('expiry_date')
    if expiry:
        tenant.subscription_expiry_date = datetime.strptime(expiry, '%Y-%m-%d')
    tenant.user_limit = int(request.form.get('user_limit', 1000))
    tenant.tower_limit = int(request.form.get('tower_limit', 10))
    tenant.visitor_limit = int(request.form.get('visitor_limit', 5000))
    tenant.facility_limit = int(request.form.get('facility_limit', 20))
    tenant.payment_status = request.form.get('payment_status', 'Paid')
    db.session.commit()
    flash("Subscription limits updated successfully.", "success")
    return redirect(url_for('developer.subscriptions'))

@developer_bp.route('/features/<int:tenant_id>', methods=['GET', 'POST'])
@login_required
def manage_features(tenant_id):
    check_developer('features', tenant_id)
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get_or_404(tenant_id)
    if request.method == 'POST':
        selected_features = request.form.getlist('features')
        tenant.set_features_list(selected_features)
        db.session.commit()
        flash("Tenant features updated successfully.", "success")
        return redirect(url_for('developer.tenants_list'))
        
    enabled_features = tenant.get_features_list()
    all_features = [
        {'code': 'visitor_mgmt', 'name': 'Visitor Management'},
        {'code': 'facility_hub', 'name': 'Facility Booking'},
        {'code': 'parking', 'name': 'Parking'},
        {'code': 'communication', 'name': 'Notices & Helpdesk'},
        {'code': 'operations', 'name': 'QR Attendance & Check-in'},
        {'code': 'device_integration', 'name': 'Device Integration'},
        {'code': 'master_data', 'name': 'Master Data Management'}
    ]
    return render_template('developer/features.html', tenant=tenant, enabled_features=enabled_features, all_features=all_features)

@developer_bp.route('/users')
@login_required
def users():
    check_developer('users')
    tenant_id = request.args.get('tenant_id', type=int)
    role = request.args.get('role')
    
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
    if current_user.role == 'Sub-Developer':
        perms = current_user.get_developer_permissions()
        allowed_tenants = perms.get('allowed_tenant_ids', [])
        if allowed_tenants:
            tenants = [t for t in tenants if t.id in allowed_tenants]
            
    roles = ['Developer', 'Sub-Developer', 'SUPER ADMIN', 'admin', 'Security Guard', 'users']
    
    return render_template(
        'developer/users.html', 
        tenants=tenants,
        roles=roles,
        selected_tenant=tenant_id,
        selected_role=role
    )

@developer_bp.route('/users/data')
@login_required
def users_data():
    check_developer('users')
    from sqlalchemy import or_
    
    # DataTables parameters
    draw = request.args.get('draw', 1, type=int)
    start = request.args.get('start', 0, type=int)
    length = request.args.get('length', 10, type=int)
    search_value = request.args.get('search[value]', '').strip()
    
    tenant_id = request.args.get('tenant_id', type=int)
    role = request.args.get('role')
    
    query = User.query.execution_options(skip_tenant_filter=True)
    
    if current_user.role == 'Sub-Developer':
        perms = current_user.get_developer_permissions()
        allowed_tenants = perms.get('allowed_tenant_ids', [])
        if allowed_tenants:
            query = query.filter(User.tenant_id.in_(allowed_tenants))
            
    if tenant_id:
        if tenant_id == -1:
            query = query.filter(User.tenant_id == None)
        else:
            query = query.filter_by(tenant_id=tenant_id)
    if role:
        query = query.filter_by(role=role)
        
    total_records = query.count()
    
    if search_value:
        search_pattern = f'%{search_value}%'
        query = query.filter(
            or_(
                User.id.like(search_pattern),
                User.username.ilike(search_pattern),
                User.email.ilike(search_pattern),
                User.role.ilike(search_pattern)
            )
        )
        
    filtered_count = query.count()
    
    # Sorting
    order_col_idx = request.args.get('order[0][column]', 0, type=int)
    order_dir = request.args.get('order[0][dir]', 'asc')
    
    col_map = {
        0: User.id,
        1: User.username,
        2: User.email,
        3: User.role,
        4: User.tenant_id,
        5: User.tenant_id,
        6: User.status
    }
    sort_col = col_map.get(order_col_idx, User.id)
    if order_dir == 'asc':
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())
        
    users_list = query.offset(start).limit(length).all()
    
    # Get tenants maps for resolve
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
    tenant_map = {t.id: t.name for t in tenants}
    tenant_status_map = {t.id: t.status for t in tenants}
    
    data = []
    for u in users_list:
        t_status = tenant_status_map.get(u.tenant_id, 'Active') if u.tenant_id else 'Active'
        data.append({
            'id': u.id,
            'username': u.username,
            'email': u.email or '',
            'role': u.role,
            'tenant_id': u.tenant_id,
            'tenant_name': tenant_map.get(u.tenant_id, 'Global System') if u.tenant_id else 'Global System',
            'status': u.status,
            'tenant_status': t_status,
            'is_current_user': u.id == current_user.id
        })
        
    return jsonify({
        'draw': draw,
        'recordsTotal': total_records,
        'recordsFiltered': filtered_count,
        'data': data
    })

@developer_bp.route('/users/status/<int:user_id>/<string:status>')
@login_required
def change_user_status(user_id, status):
    user = User.query.execution_options(skip_tenant_filter=True).get_or_404(user_id)
    check_developer('users', user.tenant_id)
    if status in ('Active', 'Suspended'):
        user.status = status
        db.session.commit()
        flash(f"User '{user.username}' is now {status}.", "success")
    return redirect(url_for('developer.users'))

@developer_bp.route('/users/reset-password/<int:user_id>', methods=['POST'])
@login_required
def reset_password(user_id):
    user = User.query.execution_options(skip_tenant_filter=True).get_or_404(user_id)
    check_developer('users', user.tenant_id)
    new_pwd = request.form.get('new_password')
    if new_pwd:
        user.password_hash = generate_password_hash(new_pwd)
        db.session.commit()
        flash(f"Password reset successfully for user '{user.username}'.", "success")
    return redirect(url_for('developer.users'))

@developer_bp.route('/impersonate/<int:user_id>')
@login_required
def impersonate_user(user_id):
    target_user = User.query.execution_options(skip_tenant_filter=True).get(user_id)
    if not target_user:
        flash("User not found.", "danger")
        return redirect(url_for('developer.users'))
    check_developer('users', target_user.tenant_id)
    
    # Generate a time-limited signed token for developer login-as
    from itsdangerous import URLSafeTimedSerializer
    s = URLSafeTimedSerializer(current_app.secret_key)
    dev_token = s.dumps({'user_id': target_user.id}, salt='dev-login-as')
    
    # Log out the developer and redirect to tenant login with prefilled fields
    logout_user()
    session.clear()
    
    return redirect(url_for('auth.login',
                            tenant_id=target_user.tenant_id,
                            username=target_user.username,
                            dev_token=dev_token))

@developer_bp.route('/impersonate/stop')
def stop_impersonation():
    if 'original_developer_user_id' not in session:
        return redirect(url_for('main.dashboard'))
    dev_id = session.pop('original_developer_user_id')
    session.pop('impersonate_tenant_id', None)
    
    dev_user = User.query.execution_options(skip_tenant_filter=True).get(dev_id)
    if dev_user:
        login_user(dev_user)
        flash("Returned to Developer account.", "info")
        return redirect(url_for('developer.dashboard'))
    return redirect(url_for('auth.login'))

@developer_bp.route('/sub-developers')
@login_required
def list_sub_developers():
    check_primary_developer()
    sub_devs = User.query.execution_options(skip_tenant_filter=True).filter_by(role='Sub-Developer').all()
    return render_template('developer/sub_developers.html', sub_developers=sub_devs)

@developer_bp.route('/sub-developers/create', methods=['GET', 'POST'])
@login_required
def create_sub_developer():
    check_primary_developer()
    from app.models import Tenant
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
    
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        password = request.form.get('password')
        status = request.form.get('status', 'Active')
        
        # Modules list
        allowed_modules = request.form.getlist('modules')
        
        # Tenants list
        allowed_tenant_ids = [int(tid) for tid in request.form.getlist('tenants')]
        
        existing = User.query.execution_options(skip_tenant_filter=True).filter_by(username=username).first()
        if existing:
            flash("Username already exists.", "danger")
            return render_template('developer/sub_developer_form.html', tenants=tenants)
            
        new_sub = User(
            username=username,
            email=email,
            password_hash=generate_password_hash(password),
            role='Sub-Developer',
            status=status
        )
        new_sub.tenant_id = None
        new_sub.set_developer_permissions({
            'allowed_modules': allowed_modules,
            'allowed_tenant_ids': allowed_tenant_ids
        })
        db.session.add(new_sub)
        db.session.commit()
        
        flash(f"Sub-Developer account '{username}' created successfully.", "success")
        return redirect(url_for('developer.list_sub_developers'))
        
    return render_template('developer/sub_developer_form.html', tenants=tenants)

@developer_bp.route('/sub-developers/edit/<int:id>', methods=['GET', 'POST'])
@login_required
def edit_sub_developer(id):
    check_primary_developer()
    from app.models import Tenant
    sub_dev = User.query.execution_options(skip_tenant_filter=True).get_or_404(id)
    if sub_dev.role != 'Sub-Developer':
        abort(403)
        
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
    perms = sub_dev.get_developer_permissions()
    
    if request.method == 'POST':
        sub_dev.email = request.form.get('email')
        sub_dev.status = request.form.get('status', 'Active')
        
        password = request.form.get('password')
        if password:
            sub_dev.password_hash = generate_password_hash(password)
            
        allowed_modules = request.form.getlist('modules')
        allowed_tenant_ids = [int(tid) for tid in request.form.getlist('tenants')]
        
        sub_dev.set_developer_permissions({
            'allowed_modules': allowed_modules,
            'allowed_tenant_ids': allowed_tenant_ids
        })
        db.session.commit()
        
        flash("Sub-Developer details updated successfully.", "success")
        return redirect(url_for('developer.list_sub_developers'))
        
    return render_template('developer/sub_developer_form.html', sub_developer=sub_dev, perms=perms, tenants=tenants)

@developer_bp.route('/sub-developers/toggle-status/<int:id>')
@login_required
def toggle_sub_developer_status(id):
    check_primary_developer()
    sub_dev = User.query.execution_options(skip_tenant_filter=True).get_or_404(id)
    if sub_dev.role != 'Sub-Developer':
        abort(403)
        
    sub_dev.status = 'Suspended' if sub_dev.status == 'Active' else 'Active'
    db.session.commit()
    flash(f"Sub-Developer '{sub_dev.username}' status set to {sub_dev.status}.", "success")
    return redirect(url_for('developer.list_sub_developers'))

@developer_bp.route('/sub-developers/delete/<int:id>')
@login_required
def delete_sub_developer(id):
    check_primary_developer()
    sub_dev = User.query.execution_options(skip_tenant_filter=True).get_or_404(id)
    if sub_dev.role != 'Sub-Developer':
        abort(403)
        
    db.session.delete(sub_dev)
    db.session.commit()
    flash(f"Sub-Developer '{sub_dev.username}' deleted successfully.", "warning")
    return redirect(url_for('developer.list_sub_developers'))

@developer_bp.route('/settings/branding', methods=['GET', 'POST'])
@login_required
def branding_settings():
    check_developer('settings')
    from app.models import AppSetting
    
    keys = [
        'platform_portal_name', 'platform_company_name', 'platform_logo', 
        'platform_favicon', 'platform_login_branding', 'platform_theme_color', 
        'platform_secondary_color', 'platform_footer', 'platform_contact_email', 
        'platform_contact_phone'
    ]
    
    settings_dict = {}
    for k in keys:
        row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key=k, tenant_id=None).first()
        settings_dict[k] = row.value if row else ''
        
    if request.method == 'POST':
        from werkzeug.utils import secure_filename
        import os
        
        # Helper to process text values
        for k in keys:
            if k in ('platform_logo', 'platform_favicon'):
                continue
            val = request.form.get(k, '')
            row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key=k, tenant_id=None).first()
            if row:
                row.value = val
            else:
                row = AppSetting(key=k, value=val, tenant_id=None)
                db.session.add(row)
                
        # File uploads helper
        upload_dir = os.path.join(current_app.root_path, 'static', 'uploads', 'branding')
        os.makedirs(upload_dir, exist_ok=True)
        
        # Logo upload
        logo_file = request.files.get('platform_logo')
        if logo_file and logo_file.filename:
            filename = "platform_logo_" + secure_filename(logo_file.filename)
            logo_file.save(os.path.join(upload_dir, filename))
            val = f"/static/uploads/branding/{filename}"
            row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='platform_logo', tenant_id=None).first()
            if row:
                row.value = val
            else:
                row = AppSetting(key='platform_logo', value=val, tenant_id=None)
                db.session.add(row)
                
        # Favicon upload
        favicon_file = request.files.get('platform_favicon')
        if favicon_file and favicon_file.filename:
            filename = "platform_favicon_" + secure_filename(favicon_file.filename)
            favicon_file.save(os.path.join(upload_dir, filename))
            val = f"/static/uploads/branding/{filename}"
            row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='platform_favicon', tenant_id=None).first()
            if row:
                row.value = val
            else:
                row = AppSetting(key='platform_favicon', value=val, tenant_id=None)
                db.session.add(row)
                
        db.session.commit()
        flash("Platform branding settings saved successfully.", "success")
        return redirect(url_for('developer.branding_settings'))
        
    return render_template('developer/branding_settings.html', settings=settings_dict)

@developer_bp.route('/settings/config', methods=['GET', 'POST'])
@login_required
def global_config():
    check_developer('settings')
    from app.models import AppSetting
    
    keys = [
        'platform_default_trial_days', 'platform_default_user_limit',
        'platform_default_tower_limit', 'platform_default_visitor_limit',
        'platform_default_facility_limit', 'platform_default_features'
    ]
    
    settings_dict = {}
    for k in keys:
        row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key=k, tenant_id=None).first()
        settings_dict[k] = row.value if row else ''
        
    all_features = [
        {'code': 'visitor_mgmt', 'name': 'Visitor Management'},
        {'code': 'facility_hub', 'name': 'Facility Booking'},
        {'code': 'parking', 'name': 'Parking'},
        {'code': 'communication', 'name': 'Notices & Helpdesk'},
        {'code': 'operations', 'name': 'QR Attendance & Check-in'},
        {'code': 'device_integration', 'name': 'Device Integration'},
        {'code': 'master_data', 'name': 'Master Data Management'}
    ]
    
    try:
        enabled_defaults = json.loads(settings_dict.get('platform_default_features') or '[]')
    except Exception:
        enabled_defaults = []
        
    if request.method == 'POST':
        for k in keys:
            if k == 'platform_default_features':
                continue
            val = request.form.get(k, '')
            row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key=k, tenant_id=None).first()
            if row:
                row.value = val
            else:
                row = AppSetting(key=k, value=val, tenant_id=None)
                db.session.add(row)
                
        selected_defaults = request.form.getlist('features')
        row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='platform_default_features', tenant_id=None).first()
        if row:
            row.value = json.dumps(selected_defaults)
        else:
            row = AppSetting(key='platform_default_features', value=json.dumps(selected_defaults), tenant_id=None)
            db.session.add(row)
            
        db.session.commit()
        flash("Global platform configurations updated successfully.", "success")
        return redirect(url_for('developer.global_config'))
        
    return render_template('developer/global_config.html', settings=settings_dict, all_features=all_features, enabled_defaults=enabled_defaults)

@developer_bp.route('/settings/smtp', methods=['GET', 'POST'])
@login_required
def smtp_config():
    check_developer()
    from app.models import AppSetting
    if request.method == 'POST':
        smtp_host = request.form.get('smtp_host')
        smtp_port = request.form.get('smtp_port', type=int)
        smtp_security = request.form.get('smtp_security')
        smtp_username = request.form.get('smtp_username')
        smtp_password = request.form.get('smtp_password')
        from_name = request.form.get('from_name')
        from_email = request.form.get('from_email')
        
        from app.utils.email import encrypt_password
        secret_key = current_app.config['SECRET_KEY']
        
        deleted_setting = AppSetting.query.filter_by(key='default_smtp_deleted').first()
        if deleted_setting:
            db.session.delete(deleted_setting)
            
        email_config = EmailSetting.query.execution_options(skip_tenant_filter=True).filter(EmailSetting.tenant_id == None).first()
        if not email_config:
            email_config = EmailSetting(
                tenant_id=None,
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
        flash('Developer SMTP configurations updated successfully.', 'success')
        return redirect(url_for('developer.smtp_config'))
        
    dev_smtp = EmailSetting.query.execution_options(skip_tenant_filter=True).filter(EmailSetting.tenant_id == None).first()
    deleted_setting = AppSetting.query.filter_by(key='default_smtp_deleted').first()
    
    if not dev_smtp and not (deleted_setting and deleted_setting.value == 'true'):
        from app.utils.email import encrypt_password
        secret_key = current_app.config['SECRET_KEY']
        dev_smtp = EmailSetting(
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
        db.session.add(dev_smtp)
        db.session.commit()

    decrypted_password = ""
    if dev_smtp:
        from app.utils.email import decrypt_password
        secret_key = current_app.config['SECRET_KEY']
        if dev_smtp.smtp_password:
            try:
                decrypted_password = decrypt_password(dev_smtp.smtp_password, secret_key)
            except Exception:
                pass
        elif dev_smtp.app_password:
            try:
                decrypted_password = decrypt_password(dev_smtp.app_password, secret_key)
            except Exception:
                pass
    return render_template('developer/smtp_config.html', dev_smtp=dev_smtp, decrypted_password=decrypted_password)

@developer_bp.route('/settings/smtp/test', methods=['POST'])
@login_required
def test_developer_smtp():
    check_developer()
    smtp_host = request.form.get('smtp_host')
    smtp_port = request.form.get('smtp_port', type=int)
    smtp_security = request.form.get('smtp_security')
    smtp_username = request.form.get('smtp_username')
    smtp_password = request.form.get('smtp_password')
    from_name = request.form.get('from_name')
    from_email = request.form.get('from_email')
    
    from app.utils.email import decrypt_password, send_email_via_smtp
    secret_key = current_app.config['SECRET_KEY']
    
    if not smtp_password:
        existing = EmailSetting.query.execution_options(skip_tenant_filter=True).filter(EmailSetting.tenant_id == None).first()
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
        msg['To'] = current_user.email
        msg['Subject'] = "Cluster FMS - Developer SMTP Test Connection"
        
        html_body = f"""
        <h3>SMTP Connection Test Success!</h3>
        <p>This is a test email sent from the Cluster FMS Developer SMTP configuration page.</p>
        <p><strong>Configured Settings:</strong></p>
        <ul>
            <li>Host: {smtp_host}</li>
            <li>Port: {smtp_port}</li>
            <li>Security: {smtp_security}</li>
            <li>Username: {smtp_username}</li>
            <li>From Email: {from_email}</li>
        </ul>
        <p>If you received this email, your SMTP settings are configured correctly!</p>
        """
        msg.attach(MIMEText(html_body, 'html'))
        msg_string = msg.as_string()
        
        send_email_via_smtp(smtp_host, smtp_port, smtp_security, smtp_username, smtp_password, from_email, current_user.email, msg_string)
        return jsonify({'success': True, 'message': f'SMTP Connection Test successful! Check {current_user.email}.'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'SMTP Connection Test failed: {str(e)}'}), 400

@developer_bp.route('/settings/smtp/update-default-password', methods=['POST'])
@login_required
def update_default_smtp_password():
    check_developer()
    app_password = request.form.get('app_password')
    if not app_password:
        return jsonify({'success': False, 'message': 'Password cannot be empty.'}), 400
        
    from app.utils.email import encrypt_password
    secret_key = current_app.config['SECRET_KEY']
    
    email_config = EmailSetting.query.execution_options(skip_tenant_filter=True).filter(EmailSetting.tenant_id == None).first()
    if not email_config:
        email_config = EmailSetting(
            tenant_id=None,
            gmail_id='clusterfms@gmail.com',
            sender_name='Cluster FMS',
            smtp_host='smtp.gmail.com',
            smtp_port=587,
            smtp_security='STARTTLS',
            smtp_username='clusterfms@gmail.com',
            from_name='Cluster FMS',
            from_email='clusterfms@gmail.com',
            created_by=current_user.id
        )
        db.session.add(email_config)
    
    # Update app password
    encrypted_pw = encrypt_password(app_password, secret_key)
    email_config.app_password = encrypted_pw
    email_config.smtp_password = encrypted_pw
    db.session.commit()
    
    return jsonify({'success': True, 'message': 'Default SMTP app password updated successfully.'})

@developer_bp.route('/settings/smtp/delete-default', methods=['POST'])
@login_required
def delete_default_smtp():
    check_developer()
    from app.models import AppSetting
    email_config = EmailSetting.query.execution_options(skip_tenant_filter=True).filter(EmailSetting.tenant_id == None).first()
    if email_config:
        db.session.delete(email_config)
        
    # Mark as explicitly deleted so we don't auto-recreate it on next GET load
    deleted_setting = AppSetting.query.filter_by(key='default_smtp_deleted').first()
    if not deleted_setting:
        deleted_setting = AppSetting(key='default_smtp_deleted', value='true')
        db.session.add(deleted_setting)
    else:
        deleted_setting.value = 'true'
        
    db.session.commit()
    return jsonify({'success': True, 'message': 'Default SMTP configuration deleted successfully.'})

@developer_bp.route('/settings/backup', methods=['GET', 'POST'])
@login_required
def backup_settings():
    check_developer('settings')
    from app.models import AppSetting
    import secrets
    import os
    
    keys = [
        'backup_gdrive_enabled', 'backup_gdrive_sa_json',
        'backup_gdrive_folder_id', 'backup_delete_local_after_upload',
        'backup_retention_limit', 'backup_secret_token'
    ]
    
    if request.method == 'POST':
        gdrive_enabled = request.form.get('backup_gdrive_enabled') == 'on'
        gdrive_sa_json = request.form.get('backup_gdrive_sa_json', '').strip()
        gdrive_folder_id = request.form.get('backup_gdrive_folder_id', '').strip()
        delete_local = request.form.get('backup_delete_local_after_upload') == 'on'
        retention_limit = request.form.get('backup_retention_limit', '10').strip()
        secret_token = request.form.get('backup_secret_token', '').strip()
        
        if gdrive_enabled and gdrive_sa_json:
            try:
                import json
                json.loads(gdrive_sa_json)
            except Exception as e:
                flash(f"Invalid Service Account JSON: {str(e)}", "danger")
                return redirect(url_for('developer.backup_settings'))
        
        settings_to_save = {
            'backup_gdrive_enabled': 'True' if gdrive_enabled else 'False',
            'backup_gdrive_sa_json': gdrive_sa_json,
            'backup_gdrive_folder_id': gdrive_folder_id,
            'backup_delete_local_after_upload': 'True' if delete_local else 'False',
            'backup_retention_limit': retention_limit if retention_limit.isdigit() else '10',
            'backup_secret_token': secret_token or secrets.token_hex(24)
        }
        
        for k, val in settings_to_save.items():
            row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key=k, tenant_id=None).first()
            if row:
                row.value = val
            else:
                row = AppSetting(key=k, value=val, tenant_id=None)
                db.session.add(row)
                
        db.session.commit()
        flash("Database backup settings saved successfully.", "success")
        return redirect(url_for('developer.backup_settings'))
        
    settings_dict = {}
    for k in keys:
        row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key=k, tenant_id=None).first()
        settings_dict[k] = row.value if row else ''
        
    if not settings_dict.get('backup_secret_token'):
        token = secrets.token_hex(24)
        row = AppSetting(key='backup_secret_token', value=token, tenant_id=None)
        db.session.add(row)
        db.session.commit()
        settings_dict['backup_secret_token'] = token
        
    # List backup files in project_root/backups
    backup_dir = os.path.abspath(os.path.join(current_app.root_path, '..', 'backups'))
    backup_files = []
    if os.path.exists(backup_dir):
        for f in os.listdir(backup_dir):
            if f.startswith("backup_sqlite_") or f.startswith("backup_tidb_"):
                f_path = os.path.join(backup_dir, f)
                if os.path.isfile(f_path):
                    stat = os.stat(f_path)
                    backup_files.append({
                        'filename': f,
                        'size': stat.st_size,
                        'modified': datetime.fromtimestamp(stat.st_mtime)
                    })
        backup_files.sort(key=lambda x: x['modified'], reverse=True)
        
    db_uri = current_app.config['SQLALCHEMY_DATABASE_URI']
    is_sqlite = db_uri.startswith('sqlite:')
    is_vercel = os.environ.get('VERCEL') is not None
    
    return render_template(
        'developer/backup_settings.html',
        settings=settings_dict,
        backup_files=backup_files,
        is_sqlite=is_sqlite,
        is_vercel=is_vercel
    )

@developer_bp.route('/settings/backup/run', methods=['POST'])
@login_required
def run_manual_backup():
    check_developer('settings')
    from backup import run_backup
    import os
    
    try:
        backup_file = run_backup()
        if backup_file:
            filename = os.path.basename(backup_file)
            flash(f"Manual database backup completed successfully! File: {filename}", "success")
        else:
            from app.models import AppSetting
            gdrive_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_gdrive_enabled', tenant_id=None).first()
            delete_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_delete_local_after_upload', tenant_id=None).first()
            if gdrive_row and gdrive_row.value == 'True' and delete_row and delete_row.value == 'True':
                flash("Manual backup completed successfully and uploaded to Google Drive. Local file removed.", "success")
            else:
                flash("Database backup completed, but file path could not be resolved or Google Drive upload failed.", "warning")
    except Exception as e:
        flash(f"Error executing backup: {str(e)}", "danger")
        
    return redirect(url_for('developer.backup_settings'))

@developer_bp.route('/settings/backup/download/<filename>', methods=['GET'])
@login_required
def download_backup(filename):
    check_developer('settings')
    from flask import send_from_directory
    from werkzeug.utils import secure_filename
    import os
    
    safe_filename = secure_filename(filename)
    backup_dir = os.path.abspath(os.path.join(current_app.root_path, '..', 'backups'))
    file_path = os.path.join(backup_dir, safe_filename)
    
    if not os.path.exists(file_path):
        flash(f"Backup file '{safe_filename}' not found.", "danger")
        return redirect(url_for('developer.backup_settings'))
        
    return send_from_directory(backup_dir, safe_filename, as_attachment=True)

@developer_bp.route('/settings/backup/delete/<filename>', methods=['POST'])
@login_required
def delete_backup(filename):
    check_developer('settings')
    from werkzeug.utils import secure_filename
    import os
    
    safe_filename = secure_filename(filename)
    backup_dir = os.path.abspath(os.path.join(current_app.root_path, '..', 'backups'))
    file_path = os.path.join(backup_dir, safe_filename)
    
    if os.path.exists(file_path):
        try:
            os.remove(file_path)
            flash(f"Backup file '{safe_filename}' deleted successfully.", "success")
        except Exception as e:
            flash(f"Error deleting file: {str(e)}", "danger")
    else:
        flash(f"Backup file '{safe_filename}' not found.", "danger")
        
    return redirect(url_for('developer.backup_settings'))

@developer_bp.route('/api/backup/trigger', methods=['GET', 'POST'])
def api_backup_trigger():
    from app.models import AppSetting
    from backup import run_backup
    import os
    
    token_arg = request.values.get('token', '').strip()
    if not token_arg:
        return jsonify({'status': 'error', 'message': 'Missing backup security token.'}), 401
        
    token_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_secret_token', tenant_id=None).first()
    expected_token = token_row.value if token_row else None
    
    if not expected_token or token_arg != expected_token:
        return jsonify({'status': 'error', 'message': 'Invalid backup security token.'}), 403
        
    try:
        backup_file = run_backup()
        if backup_file:
            return jsonify({
                'status': 'success',
                'message': 'Backup triggered successfully.',
                'filename': os.path.basename(backup_file)
            })
        else:
            gdrive_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_gdrive_enabled', tenant_id=None).first()
            delete_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_delete_local_after_upload', tenant_id=None).first()
            if gdrive_row and gdrive_row.value == 'True' and delete_row and delete_row.value == 'True':
                return jsonify({
                    'status': 'success',
                    'message': 'Backup triggered successfully and uploaded to Google Drive. Local file removed.'
                })
            else:
                return jsonify({
                    'status': 'warning',
                    'message': 'Backup completed, but file path could not be resolved or Google Drive upload failed.'
                })
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': f'Backup execution failed: {str(e)}'
        }), 500

@developer_bp.route('/users/send-credentials/<int:user_id>', methods=['POST'])
@login_required
def send_credentials(user_id):
    check_developer()
    from app.models import User, Tenant
    from app.utils.email import send_system_email
    from werkzeug.security import generate_password_hash
    import random
    import string
    
    user = User.query.execution_options(skip_tenant_filter=True).get_or_404(user_id)
    tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(user.tenant_id) if user.tenant_id else None
    
    # Generate random temporary password following the role-based 4-digit pattern
    rand_suffix = random.randint(1000, 9999)
    if not user.tenant_id:
        temp_pass = f"System@{rand_suffix}"
    elif user.role in ('users',):
        temp_pass = f"Resident@{rand_suffix}"
    else:
        temp_pass = f"Admin@{rand_suffix}"
    
    user.password_hash = generate_password_hash(temp_pass)
    db.session.commit()
    
    from app.utils.email import send_password_reset_email
    try:
        send_password_reset_email(user, temp_pass)
        flash(f"Credentials sent to {user.username} ({user.email}) successfully.", "success")
    except Exception as e:
        flash(f"Error sending email: {str(e)}", "danger")
        
    return redirect(url_for('developer.users'))

@developer_bp.route('/flats-debug')
@login_required
def flats_debug():
    check_developer()
    from app.models import Flat, Tower, Tenant, Cluster
    flats = Flat.query.execution_options(skip_tenant_filter=True).all()
    towers = Tower.query.execution_options(skip_tenant_filter=True).all()
    clusters = Cluster.query.execution_options(skip_tenant_filter=True).all()
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
    
    out = []
    out.append("=== TENANTS ===")
    for t in tenants:
        out.append(f"ID: {t.id}, Name: {t.name}, Subdomain: {t.subdomain}, Towers: {t.number_of_towers}, Floors: {t.floors_per_tower}, Flats: {t.flats_per_floor}")
        
    out.append("\n=== CLUSTERS ===")
    for c in clusters:
        out.append(f"ID: {c.id}, Tenant: {c.tenant_id}, Name: {c.name}")
        
    out.append("\n=== TOWERS ===")
    for t in towers:
        out.append(f"ID: {t.id}, Tenant: {t.tenant_id}, Name: {t.name}")
        
    out.append("\n=== FLATS ===")
    for f in flats:
        out.append(f"ID: {f.id}, Tenant: {f.tenant_id}, Flat: {f.flat_number}, Tower: {f.tower_id}")
        
    return "<pre>" + "\n".join(out) + "</pre>"
