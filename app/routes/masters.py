from flask import Blueprint, render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user
from app.models import db, Cluster, Tower, Flat, Resident, Facility, User, AuditLog, ParkingZone
from app.forms import ClusterForm, TowerForm, FlatForm, ResidentForm, FacilityForm, ParkingZoneForm
from app.routes.auth import log_activity
from app.utils.helpers import sort_towers
from werkzeug.security import generate_password_hash
from sqlalchemy.orm import joinedload
from functools import wraps
import json
from datetime import datetime, UTC

masters_bp = Blueprint('masters', __name__)

def roles_required(*roles):
    """Decorator to enforce RBAC access control on master endpoints."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated or current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def sync_flat_status(flat_id):
    """Updates flat status dynamically derived from the latest active resident mapped to the respective flat."""
    if not flat_id:
        return
    flat = db.session.get(Flat, flat_id)
    if flat:
        latest_active_resident = Resident.query.filter_by(flat_id=flat_id, status='Active')\
                                               .order_by(Resident.id.desc()).first()
        if latest_active_resident:
            if latest_active_resident.type in ('Owner', 'Tenant'):
                flat.status = latest_active_resident.type
            else:
                flat.status = 'Occupied'
        else:
            flat.status = 'Vacant'
        db.session.commit()





# --- CLUSTER MASTER CRUD ---

@masters_bp.route('/clusters')
@login_required
@roles_required('SUPER ADMIN')
def list_clusters():
    clusters = Cluster.query.filter_by(is_active=True).order_by(Cluster.name).all()
    return render_template('masters/clusters.html', clusters=clusters)

@masters_bp.route('/clusters/create', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN')
def create_cluster():
    form = ClusterForm()
    if form.validate_on_submit():
        cluster = Cluster(
            name=form.name.data,
            description=form.description.data,
            is_default=form.is_default.data,
            status=form.status.data
        )
        if form.is_default.data:
            Cluster.query.update({Cluster.is_default: False})
        
        db.session.add(cluster)
        db.session.commit()
        
        # Clear default cluster cache to reflect changes immediately
        from app import clear_default_cluster_cache
        clear_default_cluster_cache()
        
        log_activity('Create Cluster', f"Name: {cluster.name}")
        flash('Cluster created successfully!', 'success')
        return redirect(url_for('masters.list_clusters'))
    return render_template('masters/cluster_form.html', form=form, title="Create Cluster")

@masters_bp.route('/clusters/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN')
def edit_cluster(id):
    cluster = Cluster.query.get_or_404(id)
    form = ClusterForm(obj=cluster)
    if form.validate_on_submit():
        cluster.name = form.name.data
        cluster.description = form.description.data
        cluster.status = form.status.data
        
        if form.is_default.data:
            Cluster.query.filter(Cluster.id != cluster.id).update({Cluster.is_default: False})
        cluster.is_default = form.is_default.data
        
        db.session.commit()
        
        # Clear default cluster cache to reflect changes immediately
        from app import clear_default_cluster_cache
        clear_default_cluster_cache()
        
        log_activity('Edit Cluster', f"ID: {cluster.id}, Name: {cluster.name}")
        flash('Cluster updated successfully!', 'success')
        return redirect(url_for('masters.list_clusters'))
    return render_template('masters/cluster_form.html', form=form, title="Edit Cluster")

@masters_bp.route('/clusters/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def delete_cluster(id):
    cluster = Cluster.query.get_or_404(id)
    name = cluster.name
    now = datetime.now(UTC).replace(tzinfo=None)
    uid = current_user.id
    
    cluster.is_active = False
    cluster.deleted_at = now
    cluster.updated_by = uid
    
    # Bulk UPDATE instead of loading all records into Python
    Tower.query.filter_by(cluster_id=cluster.id, is_active=True).update(
        {'is_active': False, 'deleted_at': now, 'updated_by': uid}, synchronize_session=False)
    Flat.query.filter_by(cluster_id=cluster.id, is_active=True).update(
        {'is_active': False, 'deleted_at': now, 'updated_by': uid}, synchronize_session=False)
    
    # Archive resident users via subquery
    resident_user_ids = [r.user_id for r in db.session.query(Resident.user_id).filter(
        Resident.cluster_id == cluster.id, Resident.is_active == True, Resident.user_id != None).all()]
    Resident.query.filter_by(cluster_id=cluster.id, is_active=True).update(
        {'is_active': False, 'deleted_at': now, 'updated_by': uid}, synchronize_session=False)
    if resident_user_ids:
        User.query.filter(User.id.in_(resident_user_ids)).update(
            {'is_active': False, 'deleted_at': now, 'updated_by': uid}, synchronize_session=False)

    db.session.commit()
    
    # Clear default cluster cache to reflect changes immediately
    from app import clear_default_cluster_cache
    clear_default_cluster_cache()
    
    log_activity('Soft Delete Cluster', f"Name: {name}")
    flash('Cluster and its related hierarchy archived successfully!', 'success')
    return redirect(url_for('masters.list_clusters'))


# --- TOWER MASTER CRUD ---

@masters_bp.route('/towers')
@login_required
@roles_required('SUPER ADMIN')
def list_towers():
    towers = Tower.query.options(
        joinedload(Tower.cluster)
    ).filter_by(is_active=True).all()
    towers = sort_towers(towers)
    return render_template('masters/towers.html', towers=towers)

@masters_bp.route('/towers/create', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN')
def create_tower():
    form = TowerForm()
    form.cluster_id.choices = [(c.id, c.name) for c in Cluster.query.filter_by(status='Active').all()]
    if form.validate_on_submit():
        from flask import g
        if getattr(g, 'tenant', None):
            current_count = Tower.query.filter_by(tenant_id=g.tenant.id).count()
            if current_count >= g.tenant.tower_limit:
                flash(f"Limit reached! Your subscription allows a maximum of {g.tenant.tower_limit} towers.", "danger")
                return render_template('masters/tower_form.html', form=form, title="Create Tower")
        tower = Tower(
            name=form.name.data,
            cluster_id=form.cluster_id.data,
            floors_count=form.floors_count.data,
            status=form.status.data
        )
        db.session.add(tower)
        db.session.commit()
        
        log_activity('Create Tower', f"Name: {tower.name}, Cluster ID: {tower.cluster_id}")
        flash('Tower created successfully!', 'success')
        return redirect(url_for('masters.list_towers'))
    return render_template('masters/tower_form.html', form=form, title="Create Tower")

@masters_bp.route('/towers/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN')
def edit_tower(id):
    tower = Tower.query.get_or_404(id)
    form = TowerForm(obj=tower)
    form.cluster_id.choices = [(c.id, c.name) for c in Cluster.query.filter_by(status='Active').all()]
    if form.validate_on_submit():
        tower.name = form.name.data
        tower.cluster_id = form.cluster_id.data
        tower.floors_count = form.floors_count.data
        tower.status = form.status.data
        db.session.commit()
        log_activity('Edit Tower', f"ID: {tower.id}, Name: {tower.name}")
        flash('Tower updated successfully!', 'success')
        return redirect(url_for('masters.list_towers'))
    return render_template('masters/tower_form.html', form=form, title="Edit Tower")

@masters_bp.route('/towers/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def delete_tower(id):
    tower = Tower.query.get_or_404(id)
    name = tower.name
    now = datetime.now(UTC).replace(tzinfo=None)
    uid = current_user.id
    
    tower.is_active = False
    tower.deleted_at = now
    tower.updated_by = uid
    
    # Bulk UPDATE instead of loading all records into Python
    Flat.query.filter_by(tower_id=tower.id, is_active=True).update(
        {'is_active': False, 'deleted_at': now, 'updated_by': uid}, synchronize_session=False)
    
    resident_user_ids = [r.user_id for r in db.session.query(Resident.user_id).filter(
        Resident.tower_id == tower.id, Resident.is_active == True, Resident.user_id != None).all()]
    Resident.query.filter_by(tower_id=tower.id, is_active=True).update(
        {'is_active': False, 'deleted_at': now, 'updated_by': uid}, synchronize_session=False)
    if resident_user_ids:
        User.query.filter(User.id.in_(resident_user_ids)).update(
            {'is_active': False, 'deleted_at': now, 'updated_by': uid}, synchronize_session=False)

    db.session.commit()
    log_activity('Soft Delete Tower', f"Name: {name}")
    flash('Tower and its flats/residents archived successfully!', 'success')
    return redirect(url_for('masters.list_towers'))


# --- FLAT MASTER CRUD ---

@masters_bp.route('/flats')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def list_flats():
    page = request.args.get('page', 1, type=int)
    search_query = request.args.get('search', '').strip()
    
    query = Flat.query.options(
        joinedload(Flat.cluster),
        joinedload(Flat.tower)
    ).filter_by(is_active=True)
    
    if search_query:
        from sqlalchemy import or_
        from app.models import Cluster, Tower
        query = query.join(Flat.cluster).join(Flat.tower).filter(
            or_(
                Flat.flat_number.ilike(f'%{search_query}%'),
                Flat.owner_name.ilike(f'%{search_query}%'),
                Flat.owner_name_1.ilike(f'%{search_query}%'),
                Flat.owner_name_2.ilike(f'%{search_query}%'),
                Flat.owner_name_3.ilike(f'%{search_query}%'),
                Cluster.name.ilike(f'%{search_query}%'),
                Tower.name.ilike(f'%{search_query}%')
            )
        )
        
    pagination = query.order_by(Flat.id.asc()).paginate(page=page, per_page=10, error_out=False)
    return render_template('masters/flats.html', flats=pagination.items, pagination=pagination, search_query=search_query)

@masters_bp.route('/flats/create', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def create_flat():
    form = FlatForm()
    form.cluster_id.choices = [('', '-- Select Cluster --')] + [(c.id, c.name) for c in Cluster.query.filter_by(status='Active').all()]
    active_towers = Tower.query.filter_by(status='Active').all()
    form.tower_id.choices = [('', '-- Select Tower --')] + [(t.id, t.name) for t in sort_towers(active_towers)]
    
    if form.validate_on_submit():
        existing_flat = Flat.query.filter_by(
            cluster_id=form.cluster_id.data,
            tower_id=form.tower_id.data,
            flat_number=form.flat_number.data
        ).first()
        
        if existing_flat:
            flash(f'Error: Flat {form.flat_number.data} already exists in the selected Cluster and Tower!', 'danger')
            return render_template('masters/flat_form.html', form=form, title="Create Flat")
            
        flat = Flat(
            flat_number=form.flat_number.data,
            flat_type=form.flat_type.data,
            area=form.area.data,
            owner_name=form.owner_name.data.strip() if form.owner_name.data else "",
            status='Vacant',
            cluster_id=form.cluster_id.data,
            tower_id=form.tower_id.data,
            owner_name_1=form.owner_name_1.data.strip() if form.owner_name_1.data else None,
            owner_name_2=form.owner_name_2.data.strip() if form.owner_name_2.data else None,
            owner_name_3=form.owner_name_3.data.strip() if form.owner_name_3.data else None,
            possession_date=form.possession_date.data.strip() if form.possession_date.data else None,
            lender_name=form.lender_name.data.strip() if form.lender_name.data else None,
            lender_address=form.lender_address.data.strip() if form.lender_address.data else None,
            lender_pan_tan=form.lender_pan_tan.data.strip() if form.lender_pan_tan.data else None,
            principal_amount=form.principal_amount.data,
            tenure=form.tenure.data.strip() if form.tenure.data else None,
            owner_pan=form.owner_pan.data.strip() if form.owner_pan.data else None
        )
        db.session.add(flat)
        db.session.commit()
        log_activity('Create Flat', f"Number: {flat.flat_number}, Cluster Name: {flat.cluster.name}")
        flash('Flat created successfully!', 'success')
        return redirect(url_for('masters.list_flats'))
    return render_template('masters/flat_form.html', form=form, title="Create Flat")

@masters_bp.route('/flats/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def edit_flat(id):
    flat = Flat.query.get_or_404(id)
    form = FlatForm(obj=flat)
    form.cluster_id.choices = [('', '-- Select Cluster --')] + [(c.id, c.name) for c in Cluster.query.filter_by(status='Active').all()]
    active_towers = Tower.query.filter_by(status='Active').all()
    form.tower_id.choices = [('', '-- Select Tower --')] + [(t.id, t.name) for t in sort_towers(active_towers)]
    
    if request.method == 'GET':
        if not form.possession_date.data:
            form.possession_date.data = 'NA'
    
    if form.validate_on_submit():
        existing_flat = Flat.query.filter_by(
            cluster_id=form.cluster_id.data,
            tower_id=form.tower_id.data,
            flat_number=form.flat_number.data
        ).first()
        
        if existing_flat and existing_flat.id != flat.id:
            flash(f'Error: Flat {form.flat_number.data} already exists in the selected Cluster and Tower!', 'danger')
            return render_template('masters/flat_form.html', form=form, title="Edit Flat")
            
        flat.flat_number = form.flat_number.data
        flat.flat_type = form.flat_type.data
        flat.area = form.area.data
        flat.owner_name = form.owner_name.data.strip() if form.owner_name.data else ""
        flat.cluster_id = form.cluster_id.data
        flat.tower_id = form.tower_id.data
        
        flat.owner_name_1 = form.owner_name_1.data.strip() if form.owner_name_1.data else None
        flat.owner_name_2 = form.owner_name_2.data.strip() if form.owner_name_2.data else None
        flat.owner_name_3 = form.owner_name_3.data.strip() if form.owner_name_3.data else None
        flat.possession_date = form.possession_date.data.strip() if form.possession_date.data else None
        flat.lender_name = form.lender_name.data.strip() if form.lender_name.data else None
        flat.lender_address = form.lender_address.data.strip() if form.lender_address.data else None
        flat.lender_pan_tan = form.lender_pan_tan.data.strip() if form.lender_pan_tan.data else None
        flat.principal_amount = form.principal_amount.data
        flat.tenure = form.tenure.data.strip() if form.tenure.data else None
        flat.owner_pan = form.owner_pan.data.strip() if form.owner_pan.data else None
        db.session.commit()
        log_activity('Edit Flat', f"ID: {flat.id}, Number: {flat.flat_number}")
        flash('Flat updated successfully!', 'success')
        return redirect(url_for('masters.list_flats'))
    return render_template('masters/flat_form.html', form=form, title="Edit Flat")

@masters_bp.route('/flats/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def delete_flat(id):
    flat = Flat.query.get_or_404(id)
    num = flat.flat_number
    now = datetime.now(UTC).replace(tzinfo=None)
    uid = current_user.id
    
    flat.is_active = False
    flat.deleted_at = now
    flat.updated_by = uid
    
    # Bulk UPDATE instead of loading all records into Python
    resident_user_ids = [r.user_id for r in db.session.query(Resident.user_id).filter(
        Resident.flat_id == flat.id, Resident.is_active == True, Resident.user_id != None).all()]
    Resident.query.filter_by(flat_id=flat.id, is_active=True).update(
        {'is_active': False, 'deleted_at': now, 'updated_by': uid}, synchronize_session=False)
    if resident_user_ids:
        User.query.filter(User.id.in_(resident_user_ids)).update(
            {'is_active': False, 'deleted_at': now, 'updated_by': uid}, synchronize_session=False)

    db.session.commit()
    log_activity('Soft Delete Flat', f"Number: {num}")
    flash('Flat and its residents archived successfully!', 'success')
    return redirect(url_for('masters.list_flats'))


# --- RESIDENT MASTER CRUD ---

@masters_bp.route('/residents')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def list_residents():
    page = request.args.get('page', 1, type=int)
    search_query = request.args.get('search', '').strip()
    
    query = Resident.query.options(
        joinedload(Resident.cluster),
        joinedload(Resident.tower),
        joinedload(Resident.flat),
        joinedload(Resident.user)
    ).filter_by(is_active=True)
    
    if search_query:
        from sqlalchemy import or_
        from app.models import Cluster, Tower, Flat
        query = query.join(Resident.cluster).join(Resident.tower).join(Resident.flat).filter(
            or_(
                Resident.name.ilike(f'%{search_query}%'),
                Resident.mobile.ilike(f'%{search_query}%'),
                Resident.email.ilike(f'%{search_query}%'),
                Flat.flat_number.ilike(f'%{search_query}%'),
                Cluster.name.ilike(f'%{search_query}%'),
                Tower.name.ilike(f'%{search_query}%')
            )
        )
        
    pagination = query.order_by(Resident.id.asc()).paginate(page=page, per_page=10, error_out=False)
    return render_template('masters/residents.html', residents=pagination.items, pagination=pagination, search_query=search_query)

@masters_bp.route('/residents/create', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def create_resident():
    form = ResidentForm()
    form.cluster_id.choices = [(c.id, c.name) for c in Cluster.query.filter_by(status='Active').all()]
    active_towers = Tower.query.filter_by(status='Active').all()
    form.tower_id.choices = [(t.id, t.name) for t in sort_towers(active_towers)]
    form.flat_id.choices = [(fl.id, fl.flat_number) for fl in Flat.query.filter_by(is_active=True).all()]
    
    if form.validate_on_submit():
        if not form.email.data:
            flash('Email Address is required to register a resident account.', 'danger')
            return render_template('masters/resident_form.html', form=form, title="Create Resident")
            
        login_id = form.email.data.strip() if form.login_id_type.data == 'email' else form.mobile.data.strip()
        
        user_exists = db.session.query(User.id).filter_by(username=login_id).first()
        email_exists = db.session.query(User.id).filter_by(email=form.email.data.strip()).first()
        resident_mobile_exists = Resident.query.filter_by(mobile=form.mobile.data.strip(), is_active=True).first()
        resident_email_exists = Resident.query.filter_by(email=form.email.data.strip(), is_active=True).first()
        
        if user_exists:
            flash(f"A user account with Login ID '{login_id}' already exists.", 'danger')
        elif User.query.execution_options(skip_tenant_filter=True).filter(
            User.username == login_id, User.role.in_(['Developer', 'Sub-Developer'])
        ).first():
            flash('This Login ID is reserved and cannot be used.', 'danger')
        elif email_exists:
            flash(f"A user account with email '{form.email.data}' already exists.", 'danger')
        elif resident_mobile_exists:
            flash(f"A resident profile with mobile number '{form.mobile.data}' already exists.", 'danger')
        elif resident_email_exists:
            flash(f"A resident profile with email '{form.email.data}' already exists.", 'danger')
        else:
            try:
                if form.role.data == 'users':
                    temp_password = form.mobile.data.strip()
                else:
                    import random
                    first_name = form.name.data.strip().split()[0].capitalize() if form.name.data.strip() else "User"
                    temp_password = f"{first_name}@{random.randint(1000, 9999)}"
                
                user = User(
                    username=login_id,
                    password_hash=generate_password_hash(temp_password),
                    role=form.role.data,
                    email=form.email.data.strip(),
                    status='Active'
                )
                db.session.add(user)
                db.session.flush()
                
                family = []
                if form.family_members_raw.data:
                    raw_items = form.family_members_raw.data.replace('\n', ',').split(',')
                    for line in raw_items:
                        if line.strip():
                            parts = [p.strip() for p in line.split('-')]
                            family.append({
                                'name': parts[0],
                                'age': parts[1] if len(parts) > 1 else '',
                                'relation': parts[2] if len(parts) > 2 else ''
                            })
                
                vehicles = []
                if form.vehicle_details_raw.data:
                    raw_items = form.vehicle_details_raw.data.replace('\n', ',').split(',')
                    for line in raw_items:
                        if line.strip():
                            line_str = line.strip()
                            if line_str.upper() == 'NA':
                                vehicles.append({'type': 'NA', 'number': 'NA'})
                            else:
                                parts = line_str.split('-', 1)
                                vehicles.append({
                                    'type': parts[0].strip(),
                                    'number': parts[1].strip() if len(parts) > 1 else ''
                                })
                
                resident = Resident(
                    name=form.name.data.strip(),
                    user_id=user.id,
                    cluster_id=form.cluster_id.data,
                    tower_id=form.tower_id.data,
                    flat_id=form.flat_id.data,
                    type=form.type.data,
                    mobile=form.mobile.data.strip(),
                    email=form.email.data.strip(),
                    family_members=json.dumps(family),
                    vehicle_details=json.dumps(vehicles),
                    emergency_contact=form.emergency_contact.data,
                    status=form.status.data,
                    agreement_start_date=form.agreement_start_date.data.strip() if form.agreement_start_date.data else None,
                    agreement_end_date=form.agreement_end_date.data.strip() if form.agreement_end_date.data else None,
                    vehicle_type=form.vehicle_type.data,
                    parking_no=form.parking_no.data.strip() if form.parking_no.data else None,
                    pet=form.pet.data
                )
                db.session.add(resident)
                db.session.commit()
                
                sync_flat_status(resident.flat_id)
                log_activity('Create Resident', f"Name: {resident.name}, Flat: {resident.flat.flat_number}")
                
                flash("Resident created successfully!", 'success')
                return redirect(url_for('masters.list_residents'))
                
            except ValueError as ve:
                db.session.rollback()
                flash(str(ve), "danger")
            except Exception as e:
                db.session.rollback()
                flash(f"Resident creation failed due to database constraint: {str(e)}", "danger")
            
    return render_template('masters/resident_form.html', form=form, title="Create Resident")

@masters_bp.route('/residents/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def edit_resident(id):
    resident = Resident.query.get_or_404(id)
    form = ResidentForm(obj=resident)
    
    if request.method == 'GET':
        family_list = resident.get_family_members_list()
        family_raw = ", ".join([f"{f['name']}-{f.get('age','')}-{f.get('relation','')}" for f in family_list])
        form.family_members_raw.data = family_raw
        
        vehicles_list = resident.get_vehicle_details_list()
        def fmt_vehicle(v):
            t = v.get('type', '').strip()
            n = v.get('number', '').strip()
            # Skip NA-only entries
            if t.upper() in ('NA', 'NONE', '') and n.upper() in ('NA', 'NONE', ''):
                return ''
            if t and n and t.upper() not in ('NA', 'NONE', ''):
                return f"{t}-{n}"
            elif n and n.upper() not in ('NA', 'NONE'):
                return n
            elif t and t.upper() not in ('NA', 'NONE'):
                return t
            return ''
        vehicles_raw = ", ".join([v for v in [fmt_vehicle(v) for v in vehicles_list] if v])
        form.vehicle_details_raw.data = vehicles_raw
        
        if resident.user:
            form.role.data = resident.user.role
            if resident.user.username == resident.user.email:
                form.login_id_type.data = 'email'
            else:
                form.login_id_type.data = 'mobile'
        else:
            form.role.data = 'users'
            form.login_id_type.data = 'mobile'

        # Safely default new fields for existing profiles on GET
        if not form.agreement_start_date.data:
            form.agreement_start_date.data = 'NA'
        if not form.agreement_end_date.data:
            form.agreement_end_date.data = 'NA'
        if not form.vehicle_type.data or form.vehicle_type.data not in ['0', '1', '2', '3', '4', '5']:
            form.vehicle_type.data = '0'
        if not form.parking_no.data:
            form.parking_no.data = 'NA'
        if not form.pet.data:
            form.pet.data = 'No'
        
    form.cluster_id.choices = [(c.id, c.name) for c in Cluster.query.filter_by(status='Active').all()]
    active_towers = Tower.query.filter_by(status='Active').all()
    form.tower_id.choices = [(t.id, t.name) for t in sort_towers(active_towers)]
    form.flat_id.choices = [(fl.id, fl.flat_number) for fl in Flat.query.filter_by(is_active=True).all()]
    
    if form.validate_on_submit():
        if not form.email.data:
            flash('Email Address is required.', 'danger')
            return render_template('masters/resident_form.html', form=form, id=id, resident=resident, title="Edit Resident")
            
        login_id = form.email.data.strip() if form.login_id_type.data == 'email' else form.mobile.data.strip()
        
        user_exists = db.session.query(User.id).filter(User.username == login_id, User.id != resident.user_id).first()
        email_exists = db.session.query(User.id).filter(User.email == form.email.data.strip(), User.id != resident.user_id).first()
        resident_mobile_exists = Resident.query.filter(Resident.mobile == form.mobile.data.strip(), Resident.id != resident.id, Resident.is_active == True).first()
        resident_email_exists = Resident.query.filter(Resident.email == form.email.data.strip(), Resident.id != resident.id, Resident.is_active == True).first()
        
        if user_exists:
            flash(f"A user account with Login ID '{login_id}' already exists.", 'danger')
            return render_template('masters/resident_form.html', form=form, id=id, resident=resident, title="Edit Resident")
        elif User.query.execution_options(skip_tenant_filter=True).filter(
            User.username == login_id, User.role.in_(['Developer', 'Sub-Developer'])
        ).first():
            flash('This Login ID is reserved and cannot be used.', 'danger')
            return render_template('masters/resident_form.html', form=form, id=id, resident=resident, title="Edit Resident")
        elif email_exists:
            flash(f"A user account with email '{form.email.data}' already exists.", 'danger')
            return render_template('masters/resident_form.html', form=form, id=id, resident=resident, title="Edit Resident")
        elif resident_mobile_exists:
            flash(f"A resident profile with mobile number '{form.mobile.data}' already exists.", 'danger')
            return render_template('masters/resident_form.html', form=form, id=id, resident=resident, title="Edit Resident")
        elif resident_email_exists:
            flash(f"A resident profile with email '{form.email.data}' already exists.", 'danger')
            return render_template('masters/resident_form.html', form=form, id=id, resident=resident, title="Edit Resident")
            
        family = []
        if form.family_members_raw.data:
            raw_items = form.family_members_raw.data.replace('\n', ',').split(',')
            for line in raw_items:
                if line.strip():
                    parts = [p.strip() for p in line.split('-')]
                    family.append({
                        'name': parts[0],
                        'age': parts[1] if len(parts) > 1 else '',
                        'relation': parts[2] if len(parts) > 2 else ''
                    })
        
        vehicles = []
        if form.vehicle_details_raw.data:
            raw_items = form.vehicle_details_raw.data.replace('\n', ',').split(',')
            for line in raw_items:
                if line.strip():
                    line_str = line.strip()
                    if line_str.upper() == 'NA':
                        vehicles.append({'type': 'NA', 'number': 'NA'})
                    else:
                        parts = line_str.split('-', 1)
                        vehicles.append({
                            'type': parts[0].strip(),
                            'number': parts[1].strip() if len(parts) > 1 else ''
                        })
        
        old_flat_id = resident.flat_id
        resident.name = form.name.data.strip()
        resident.cluster_id = form.cluster_id.data
        resident.tower_id = form.tower_id.data
        resident.flat_id = form.flat_id.data
        resident.type = form.type.data
        resident.mobile = form.mobile.data.strip()
        resident.email = form.email.data.strip()
        resident.family_members = json.dumps(family)
        resident.vehicle_details = json.dumps(vehicles)
        resident.emergency_contact = form.emergency_contact.data
        resident.status = form.status.data
        
        # Resident Profile Enhancements
        resident.agreement_start_date = form.agreement_start_date.data.strip() if form.agreement_start_date.data else None
        resident.agreement_end_date = form.agreement_end_date.data.strip() if form.agreement_end_date.data else None
        resident.vehicle_type = form.vehicle_type.data
        resident.parking_no = form.parking_no.data.strip() if form.parking_no.data else None
        resident.pet = form.pet.data
        
        if resident.user:
            resident.user.email = form.email.data.strip()
            resident.user.role = form.role.data
            resident.user.username = login_id
            
        db.session.commit()
        sync_flat_status(old_flat_id)
        sync_flat_status(resident.flat_id)
        log_activity('Edit Resident', f"ID: {resident.id}, Name: {resident.name}")
        flash('Resident updated successfully!', 'success')
        return redirect(url_for('masters.list_residents'))
        
    return render_template('masters/resident_form.html', form=form, id=id, resident=resident, title="Edit Resident")

@masters_bp.route('/residents/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def delete_resident(id):
    resident = Resident.query.get_or_404(id)
    name = resident.name
    flat_id = resident.flat_id
    now = datetime.now(UTC).replace(tzinfo=None)
    
    resident.is_active = False
    resident.deleted_at = now
    resident.updated_by = current_user.id
    
    if resident.user:
        resident.user.is_active = False
        resident.user.deleted_at = now
        resident.user.updated_by = current_user.id
        
    db.session.commit()
    sync_flat_status(flat_id)
    log_activity('Soft Delete Resident', f"Name: {name}")
    flash('Resident profile and login credentials archived successfully.', 'success')
    return redirect(url_for('masters.list_residents'))


# --- FACILITY MASTER CRUD ---

@masters_bp.route('/facilities')
@login_required
@roles_required('SUPER ADMIN', 'admin', 'users')
def list_facilities():
    facilities = Facility.query.filter_by(is_active=True).order_by(Facility.name).all()
    return render_template('facilities/list.html', facilities=facilities)

@masters_bp.route('/facilities/create', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN')
def create_facility():
    form = FacilityForm()
    if form.validate_on_submit():
        from flask import g
        if getattr(g, 'tenant', None):
            current_count = Facility.query.filter_by(tenant_id=g.tenant.id).count()
            if current_count >= g.tenant.facility_limit:
                flash(f"Limit reached! Your subscription allows maximum {g.tenant.facility_limit} facilities.", "danger")
                return render_template('facilities/form.html', form=form, title="Create Facility")
                
        # Validate booking schedule times if booking is enabled
        if form.is_bookable.data:
            missing = []
            if not form.first_half_start.data: missing.append("First Half Start")
            if not form.first_half_end.data: missing.append("First Half End")
            if not form.second_half_start.data: missing.append("Second Half Start")
            if not form.second_half_end.data: missing.append("Second Half End")
            if not form.full_day_start.data: missing.append("Full Day Start")
            if not form.full_day_end.data: missing.append("Full Day End")
            if missing:
                flash(f"Please provide all timing fields when booking is enabled: {', '.join(missing)}.", "danger")
                return render_template('facilities/form.html', form=form, title="Create Facility")
                
        facility = Facility(
            name=form.name.data,
            code=form.code.data.upper(),
            capacity=form.capacity.data,
            booking_rules=form.booking_rules.data,
            opening_hour=form.opening_hour.data,
            closing_hour=form.closing_hour.data,
            is_bookable=form.is_bookable.data,
            first_half_start=form.first_half_start.data,
            first_half_end=form.first_half_end.data,
            first_half_charge=form.first_half_charge.data,
            second_half_start=form.second_half_start.data,
            second_half_end=form.second_half_end.data,
            second_half_charge=form.second_half_charge.data,
            full_day_start=form.full_day_start.data,
            full_day_end=form.full_day_end.data,
            full_day_charge=form.full_day_charge.data,
            slot_duration_mins=form.slot_duration_mins.data,
            maintenance_schedule=form.maintenance_schedule.data,
            status=form.status.data
        )
        db.session.add(facility)
        db.session.commit()
        log_activity('Create Facility', f"Name: {facility.name}")
        flash('Facility created successfully!', 'success')
        return redirect(url_for('masters.list_facilities'))
    return render_template('facilities/form.html', form=form, title="Create Facility")

@masters_bp.route('/facilities/view/<int:id>', methods=['GET'])
@login_required
@roles_required('SUPER ADMIN', 'admin', 'users')
def view_facility(id):
    facility = Facility.query.get_or_404(id)
    return render_template('facilities/view.html', facility=facility)

@masters_bp.route('/facilities/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def edit_facility(id):
    facility = Facility.query.get_or_404(id)
    form = FacilityForm(obj=facility)
    choices = list(form.code.choices)
    if facility.code not in [c[0] for c in choices]:
        choices.append((facility.code, facility.code))
        form.code.choices = choices
    if form.validate_on_submit():
        # Validate booking schedule times if booking is enabled
        if form.is_bookable.data:
            missing = []
            if not form.first_half_start.data: missing.append("First Half Start")
            if not form.first_half_end.data: missing.append("First Half End")
            if not form.second_half_start.data: missing.append("Second Half Start")
            if not form.second_half_end.data: missing.append("Second Half End")
            if not form.full_day_start.data: missing.append("Full Day Start")
            if not form.full_day_end.data: missing.append("Full Day End")
            if missing:
                flash(f"Please provide all timing fields when booking is enabled: {', '.join(missing)}.", "danger")
                return render_template('facilities/form.html', form=form, title="Edit Facility")
                
        facility.name = form.name.data
        facility.code = form.code.data.upper()
        facility.capacity = form.capacity.data
        facility.booking_rules = form.booking_rules.data
        facility.opening_hour = form.opening_hour.data
        facility.closing_hour = form.closing_hour.data
        facility.is_bookable = form.is_bookable.data
        facility.first_half_start = form.first_half_start.data
        facility.first_half_end = form.first_half_end.data
        facility.first_half_charge = form.first_half_charge.data
        facility.second_half_start = form.second_half_start.data
        facility.second_half_end = form.second_half_end.data
        facility.second_half_charge = form.second_half_charge.data
        facility.full_day_start = form.full_day_start.data
        facility.full_day_end = form.full_day_end.data
        facility.full_day_charge = form.full_day_charge.data
        facility.slot_duration_mins = form.slot_duration_mins.data
        facility.maintenance_schedule = form.maintenance_schedule.data
        facility.status = form.status.data
        db.session.commit()
        log_activity('Edit Facility', f"ID: {facility.id}, Name: {facility.name}")
        flash('Facility updated successfully!', 'success')
        return redirect(url_for('masters.list_facilities'))
    return render_template('facilities/form.html', form=form, title="Edit Facility")

@masters_bp.route('/facilities/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN')
def delete_facility(id):
    facility = Facility.query.get_or_404(id)
    name = facility.name
    now = datetime.now(UTC).replace(tzinfo=None)
    
    facility.is_active = False
    facility.deleted_at = now
    facility.updated_by = current_user.id

    db.session.commit()
    log_activity('Soft Delete Facility', f"Name: {name}")
    flash('Facility archived successfully!', 'success')
    return redirect(url_for('masters.list_facilities'))


@masters_bp.route('/residents/send-credentials/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def send_credentials_email(id):
    from app.utils.email import send_system_email
    from werkzeug.security import check_password_hash
    import random
    
    resident = Resident.query.get_or_404(id)
    if not resident.user:
        flash("This resident profile does not have an associated user account.", "danger")
        return redirect(url_for('masters.list_residents'))
        
    user = resident.user
    if not resident.email:
        flash("This resident does not have a registered email address.", "danger")
        return redirect(url_for('masters.list_residents'))
        
    # Check if the current password matches the resident's mobile or legacy default password
    if check_password_hash(user.password_hash, resident.mobile.strip()):
        current_password = resident.mobile.strip()
    elif check_password_hash(user.password_hash, 'resident123'):
        current_password = 'resident123'
    else:
        # Otherwise, generate a new temporary password (reverting to original behavior)
        first_name = resident.name.strip().split()[0].capitalize() if resident.name.strip() else "User"
        temp_password = f"{first_name}@{random.randint(1000, 9999)}"
        user.password_hash = generate_password_hash(temp_password)
        db.session.commit()
        current_password = temp_password

    flat_desc = f"{resident.cluster.name} - Tower {resident.tower.name} - Flat {resident.flat.flat_number}"
    role_label = "Resident" if user.role == 'users' else "Admin"
    login_url = url_for('auth.login', _external=True)
    
    email_body = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        /* Base Reset */
        body, table, td, a {{ -webkit-text-size-adjust: 100%; -ms-text-size-adjust: 100%; }}
        table, td {{ mso-table-lspace: 0pt; mso-table-rspace: 0pt; }}
        img {{ -ms-interpolation-mode: bicubic; border: 0; height: auto; line-height: 100%; outline: none; text-decoration: none; }}
        
        /* Premium Minimalist Base */
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol";
            background-color: #f9fafb;
            margin: 0;
            padding: 0;
            width: 100% !important;
            color: #374151;
            -webkit-font-smoothing: antialiased;
        }}

        .email-wrapper {{
            width: 100%;
            background-color: #f9fafb;
            padding: 40px 0;
        }}

        .email-container {{
            max-width: 540px;
            margin: 0 auto;
            background-color: #ffffff;
            border-radius: 16px;
            overflow: hidden;
            box-shadow: 0 4px 24px rgba(0, 0, 0, 0.04);
            border: 1px solid #f3f4f6;
        }}

        /* Header Segment */
        .header {{
            padding: 40px 40px 20px 40px;
            text-align: center;
        }}
        
        .header h1 {{
            margin: 0;
            font-size: 26px;
            font-weight: 800;
            color: #111827;
            letter-spacing: -0.5px;
            line-height: 1.3;
        }}

        /* Body Content */
        .content {{
            padding: 0 40px 40px 40px;
            line-height: 1.7;
            font-size: 16px;
            color: #4b5563;
        }}
        
        .greeting {{
            font-size: 18px;
            font-weight: 600;
            color: #111827;
            margin-bottom: 12px;
        }}

        .intro-text {{
            margin-bottom: 32px;
        }}

        /* Details Box */
        .details-box {{
            background-color: #f8fafc;
            border-radius: 12px;
            padding: 24px;
            margin: 0 0 32px 0;
            border: 1px solid #e2e8f0;
        }}

        .details-title {{
            font-size: 13px;
            font-weight: 700;
            color: #64748b;
            margin-bottom: 20px;
            text-transform: uppercase;
            letter-spacing: 1.2px;
        }}

        .detail-item {{
            margin-bottom: 16px;
            display: block;
        }}
        
        .detail-item:last-child {{
            margin-bottom: 0;
        }}

        .detail-label {{
            font-weight: 500;
            color: #64748b;
            font-size: 14px;
            display: inline-block;
            margin-bottom: 6px;
        }}

        .detail-value {{
            font-size: 16px;
            color: #0f172a;
            font-weight: 600;
            display: block;
        }}

        .password-value {{
            color: #2563eb;
            font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace;
            font-size: 18px;
            font-weight: 700;
            letter-spacing: 0.5px;
            background: #eff6ff;
            padding: 4px 8px;
            border-radius: 6px;
            display: inline-block;
            margin-top: 4px;
        }}

        /* Button Segment */
        .btn-wrapper {{
            margin: 32px 0;
        }}
        
        .btn {{
            background-color: #111827;
            color: #ffffff !important;
            padding: 16px 32px;
            text-decoration: none;
            border-radius: 8px;
            font-weight: 600;
            font-size: 16px;
            display: block;
            text-align: center;
            transition: background-color 0.2s ease;
        }}
        
        .btn:hover {{
            background-color: #374151;
        }}

        /* Footer Notes */
        .closing-note {{
            font-size: 15px;
            color: #4b5563;
            margin-top: 32px;
        }}
        
        .closing-note p {{
            margin: 0 0 12px 0;
        }}

        .closing-signature {{
            margin-top: 24px;
            color: #111827;
        }}

        .footer {{
            padding: 24px 40px;
            text-align: center;
            font-size: 13px;
            color: #9ca3af;
        }}

        /* Mobile Responsiveness */
        @media only screen and (max-width: 600px) {{
            .email-wrapper {{
                padding: 20px 10px;
            }}
            .email-container {{
                width: 100% !important;
                border-radius: 12px;
            }}
            .header {{
                padding: 30px 24px 16px 24px;
            }}
            .header h1 {{
                font-size: 24px;
            }}
            .content {{
                padding: 0 24px 30px 24px;
            }}
            .details-box {{
                padding: 20px;
            }}
        }}
    </style>
</head>
<body>
    <div class="email-wrapper">
        <div class="email-container">
            <!-- Header -->
            <div class="header">
                <h1>Welcome to the {resident.cluster.name}!</h1>
            </div>

            <!-- Content -->
            <div class="content">
                <div class="greeting">Dear {resident.name},</div>
                
                <div class="intro-text">
                    We're delighted to welcome you to the {resident.cluster.name}. Your account has been successfully created.
                </div>
                
                <!-- Credentials Box -->
                <div class="details-box">
                    <div class="details-title">Your Login Details</div>
                    
                    <div class="detail-item">
                        <span class="detail-label">🏢 Property:</span>
                        <div class="detail-value">{flat_desc}</div>
                    </div>
                    
                    <div class="detail-item">
                        <span class="detail-label">👤 Role:</span>
                        <div class="detail-value">{role_label}</div>
                    </div>
                    
                    <div class="detail-item">
                        <span class="detail-label">🔑 Login ID:</span>
                        <div class="detail-value">{user.username}</div>
                    <div class="detail-item">
                        <span class="detail-label">🔒 Password:</span>
                        <div class="detail-value password-value">{current_password}</div>
                    </div>
                </div>

                <div class="closing-note">
                    <p>Please log in using the above credentials. For your security, we recommend changing your password after your first login.</p>
                    <p>If you need any assistance, please contact the Facility Management Office.</p>
                </div>

                <div class="btn-wrapper">
                    <a href="{login_url}" class="btn">Log In to Your Account</a>
                </div>

                <div class="closing-note">
                    <p>Welcome aboard, and enjoy a seamless community experience!</p>
                    <div class="closing-signature">
                        Regards,<br>
                        <strong>{resident.cluster.name}</strong>
                    </div>
                </div>
            </div>
        </div>
        
        <!-- Footer -->
        <div class="footer">
            &copy; 2026 {resident.cluster.name}. All rights reserved.
        </div>
    </div>
</body>
</html>"""

    try:
        send_system_email(resident.email, "Smart City Facility Hub - Account Credentials", email_body)
        flash(f"successfyulyy email sent at {resident.email}", "success")
        log_activity('Send Credentials Email', f"Resident: {resident.name} (Email: {resident.email})")
    except Exception as e:
        flash(f"Error sending credentials email: {str(e)}", "danger")

    return redirect(url_for('masters.list_residents'))


# --- PARKING ZONE MASTER CRUD ---

@masters_bp.route('/zones')
@login_required
@roles_required('SUPER ADMIN', 'admin')
def list_zones():
    zones = ParkingZone.query.order_by(ParkingZone.name).all()
    return render_template('masters/zones.html', zones=zones)


@masters_bp.route('/zones/create', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def create_zone():
    form = ParkingZoneForm()
    form.cluster_id.choices = [(c.id, c.name) for c in Cluster.query.filter_by(status='Active').all()]
    
    if form.validate_on_submit():
        zone = ParkingZone(
            name=form.name.data,
            floor=form.floor.data,
            cluster_id=form.cluster_id.data,
            status=form.status.data
        )
        db.session.add(zone)
        db.session.commit()
        
        log_activity('Create Parking Zone', f"Name: {zone.name} (Floor: {zone.floor})")
        flash('Parking Zone created successfully!', 'success')
        return redirect(url_for('masters.list_zones'))
        
    return render_template('masters/zone_form.html', form=form, title="Create Parking Zone")


@masters_bp.route('/zones/edit/<int:id>', methods=['GET', 'POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def edit_zone(id):
    zone = ParkingZone.query.get_or_404(id)
    form = ParkingZoneForm(obj=zone)
    form.cluster_id.choices = [(c.id, c.name) for c in Cluster.query.filter_by(status='Active').all()]
    
    if form.validate_on_submit():
        zone.name = form.name.data
        zone.floor = form.floor.data
        zone.cluster_id = form.cluster_id.data
        zone.status = form.status.data
        
        db.session.commit()
        
        log_activity('Edit Parking Zone', f"Name: {zone.name}")
        flash('Parking Zone updated successfully!', 'success')
        return redirect(url_for('masters.list_zones'))
        
    return render_template('masters/zone_form.html', form=form, title="Edit Parking Zone", zone=zone)


@masters_bp.route('/zones/delete/<int:id>', methods=['POST'])
@login_required
@roles_required('SUPER ADMIN', 'admin')
def delete_zone(id):
    zone = ParkingZone.query.get_or_404(id)
    name = zone.name
    db.session.delete(zone)
    db.session.commit()
    
    log_activity('Delete Parking Zone', f"Name: {name}")
    flash('Parking Zone deleted successfully!', 'success')
    return redirect(url_for('masters.list_zones'))


