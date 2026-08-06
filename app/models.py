from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime, date, time, timedelta, UTC
import json
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy import event
from sqlalchemy.orm import Query
from flask import has_request_context, request, session, g
from flask_login import current_user

db = SQLAlchemy()

class Tenant(db.Model):
    __tablename__ = 'tenants'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    society_name = db.Column(db.String(100), nullable=True)
    cluster_name = db.Column(db.String(100), nullable=True)
    country = db.Column(db.String(50), nullable=True)
    state = db.Column(db.String(50), nullable=True)
    city = db.Column(db.String(50), nullable=True)
    address = db.Column(db.Text, nullable=True)
    pin_code = db.Column(db.String(15), nullable=True)
    gst_number = db.Column(db.String(25), nullable=True)
    registration_number = db.Column(db.String(50), nullable=True)
    number_of_towers = db.Column(db.Integer, default=0)
    floors_per_tower = db.Column(db.Integer, default=0)
    flats_per_floor = db.Column(db.Integer, default=0)
    default_currency = db.Column(db.String(10), default='INR')
    time_zone = db.Column(db.String(50), default='Asia/Kolkata')
    email = db.Column(db.String(100), nullable=True)
    mobile = db.Column(db.String(20), nullable=True)
    
    # White Label Details
    logo = db.Column(db.String(255), nullable=True)
    theme_color = db.Column(db.String(7), default='#0d6efd') # hex code
    secondary_color = db.Column(db.String(7), default='#6c757d') # hex code
    app_name = db.Column(db.String(100), default='Cluster FMS')
    domain = db.Column(db.String(120), nullable=True, unique=True)
    subdomain = db.Column(db.String(80), nullable=True, unique=True)
    footer = db.Column(db.String(255), nullable=True)
    privacy_policy = db.Column(db.Text, nullable=True)
    terms = db.Column(db.Text, nullable=True)
    support_details = db.Column(db.Text, nullable=True)
    
    # Subscription Management
    subscription_plan = db.Column(db.String(30), default='Trial') # Trial, Monthly, Quarterly, Half Yearly, Yearly, Lifetime
    subscription_start_date = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))
    subscription_expiry_date = db.Column(db.DateTime, nullable=True)
    payment_status = db.Column(db.String(30), default='Paid') # Paid, Unpaid
    
    # Limits
    user_limit = db.Column(db.Integer, default=1000)
    tower_limit = db.Column(db.Integer, default=10)
    storage_limit_mb = db.Column(db.Integer, default=512)
    visitor_limit = db.Column(db.Integer, default=5000)
    facility_limit = db.Column(db.Integer, default=20)
    
    # Features Enabled (JSON string of list of enabled modules)
    enabled_features = db.Column(db.Text, default='[]')
    smtp_fallback_enabled = db.Column(db.Boolean, default=True)
    
    status = db.Column(db.String(20), default='Active') # Active, Suspended, Inactive, Expired
    
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None), onupdate=lambda: datetime.now(UTC).replace(tzinfo=None))
    created_by = db.Column(db.Integer, nullable=True)
    updated_by = db.Column(db.Integer, nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    deleted_at = db.Column(db.DateTime, nullable=True)

    def get_features_list(self):
        default_features = ["visitor_mgmt", "facility_hub", "parking", "communication", "operations", "master_data", "device_integration", "theater_booking", "bus_management"]
        if not self.enabled_features:
            return default_features
        try:
            features = json.loads(self.enabled_features)
            if not features:
                return default_features
            if "theater_booking" not in features:
                features.append("theater_booking")
            if "bus_management" not in features:
                features.append("bus_management")
            return features
        except Exception:
            return default_features

    def set_features_list(self, features):
        self.enabled_features = json.dumps(features)

    def __repr__(self):
        return f"<Tenant {self.name}>"

def get_current_tenant_id():
    if not has_request_context():
        return None
        
    from flask import session, g
    from flask_login import current_user

    # 1. Check authenticated user context first (role-based overrides)
    is_developer = session.get('is_developer') or 'original_developer_user_id' in session
    
    if current_user and current_user.is_authenticated:
        is_dev = getattr(current_user, 'role', None) in ('Developer', 'Sub-Developer') or is_developer
        if is_dev:
            # Developers only filter when impersonating
            if 'impersonate_tenant_id' in session:
                return session['impersonate_tenant_id']
            return None
        # Tenant users are strictly bound to their own tenant_id
        return getattr(current_user, 'tenant_id', None)
        
    # 2. If no authenticated user, fall back to request context g.tenant_id
    if hasattr(g, 'tenant_id') and g.tenant_id is not None:
        return g.tenant_id
        
    # 3. Detect by subdomain/domain
    try:
        from flask import request
        host = request.host.split(':')[0]
        parts = host.split('.')
        if len(parts) > 1:
            subdomain = parts[0]
            if subdomain not in ('www', 'localhost', '127', '0', 'developer'):
                tenant = Tenant.query.execution_options(skip_tenant_filter=True).filter_by(subdomain=subdomain).first()
                if tenant:
                    g.tenant_id = tenant.id
                    return tenant.id
    except Exception:
        pass
            
    return None

_table_to_model_cache = None

def get_table_to_model():
    global _table_to_model_cache
    if _table_to_model_cache is None:
        models = []
        def traverse(cls):
            for sub in cls.__subclasses__():
                models.append(sub)
                traverse(sub)
        traverse(db.Model)
        
        _table_to_model_cache = {}
        for m in models:
            if hasattr(m, '__table__'):
                _table_to_model_cache[m.__table__] = m
    return _table_to_model_cache

@event.listens_for(Query, "before_compile", retval=True)
def before_compile(query):
    # Disable query compilation caching to ensure dynamic tenant filter is evaluated per-request
    query = query.execution_options(compiled_cache=None)
    
    if getattr(query, '_tenant_filtered', False):
        return query
        
    query._tenant_filtered = True
    
    if query.get_execution_options().get('skip_tenant_filter', False):
        return query
        
    tenant_id = get_current_tenant_id()
    if tenant_id is None:
        return query
        
    try:
        # Build table-to-model mapping statically or retrieve from cache
        table_to_model = get_table_to_model()
                
        # Find all models referenced in this query
        from sqlalchemy.sql import visitors
        referenced_models = set()
        
        def get_model_class(entity):
            if entity is None:
                return None
            if hasattr(entity, 'class_'):
                return entity.class_
            return entity
            
        # 1. Inspect direct column descriptions
        for desc in query.column_descriptions:
            entity = desc.get('entity')
            if entity is not None:
                model_cls = get_model_class(entity)
                if model_cls is not None:
                    referenced_models.add(model_cls)
            else:
                expr = desc.get('expr')
                if expr is not None:
                    ent = getattr(expr, 'entity', None)
                    if ent is None:
                        ent = getattr(expr, 'class_', None)
                    if ent is not None:
                        model_cls = get_model_class(ent)
                        if model_cls is not None:
                            referenced_models.add(model_cls)
                    else:
                        # Recursively find all columns referenced in the expression tree (e.g. func.count(Flat.id))
                        try:
                            nodes = visitors.iterate(expr)
                        except Exception:
                            nodes = []
                        for col in [node for node in nodes if getattr(node, '__visit_name__', None) == 'column']:
                            try:
                                if hasattr(col, 'table') and col.table in table_to_model:
                                    referenced_models.add(table_to_model[col.table])
                            except Exception:
                                pass
                        
        # 2. Inspect Joins
        if hasattr(query, '_setup_joins') and query._setup_joins:
            for join in query._setup_joins:
                target = getattr(join, 'mapper', None)
                if target is None:
                    target = getattr(join, 'entity', None)
                if target is not None:
                    model_cls = get_model_class(target)
                    if model_cls is not None:
                        referenced_models.add(model_cls)
                
                # Check for columns in the join's onclause condition
                onclause = getattr(join, 'onclause', None)
                if onclause is not None:
                    try:
                        nodes = visitors.iterate(onclause)
                    except Exception:
                        nodes = []
                    for col in [node for node in nodes if getattr(node, '__visit_name__', None) == 'column']:
                        try:
                            if hasattr(col, 'table') and col.table in table_to_model:
                                referenced_models.add(table_to_model[col.table])
                        except Exception:
                            pass
                            
        # 3. Inspect explicit FROM clauses
        if hasattr(query, '_from_obj') and query._from_obj:
            for f in query._from_obj:
                model_cls = get_model_class(f)
                try:
                    if model_cls in table_to_model.values():
                        referenced_models.add(model_cls)
                except Exception:
                    pass
                try:
                    if f in table_to_model:
                        referenced_models.add(table_to_model[f])
                except Exception:
                    pass
                if hasattr(f, 'left') and hasattr(f, 'right'):
                    for t in (getattr(f, 'left', None), getattr(f, 'right', None)):
                        t_cls = get_model_class(t)
                        try:
                            if t_cls in table_to_model.values():
                                referenced_models.add(t_cls)
                        except Exception:
                            pass
                        try:
                            if t in table_to_model:
                                referenced_models.add(table_to_model[t])
                        except Exception:
                            pass
                            
        # 4. Inspect columns in WHERE clause if present
        if hasattr(query, 'whereclause') and query.whereclause is not None:
            try:
                nodes = visitors.iterate(query.whereclause)
            except Exception:
                nodes = []
            for col in [node for node in nodes if getattr(node, '__visit_name__', None) == 'column']:
                if hasattr(col, 'table') and col.table in table_to_model:
                    referenced_models.add(table_to_model[col.table])
                    
        # Apply tenant filter to all referenced models using low-level WHERE injection
        # This bypasses SQLAlchemy's limit/offset assertion on Query.filter()
        for model in referenced_models:
            if model.__name__ == 'Tenant':
                criterion = model.id == tenant_id
            elif hasattr(model, 'tenant_id'):
                criterion = model.tenant_id == tenant_id
            else:
                continue
                
            # Use _where_criteria (works with both legacy Query and SA 2.0 select)
            if hasattr(query, '_where_criteria'):
                query._where_criteria = query._where_criteria + (criterion,)
            else:
                # Fallback: try filter with limit/offset temporarily stripped
                try:
                    saved_limit_clause = getattr(query, '_limit_clause', None)
                    saved_offset_clause = getattr(query, '_offset_clause', None)
                    if saved_limit_clause is not None:
                        query._limit_clause = None
                    if saved_offset_clause is not None:
                        query._offset_clause = None
                    query = query.filter(criterion)
                    if saved_limit_clause is not None:
                        query._limit_clause = saved_limit_clause
                    if saved_offset_clause is not None:
                        query._offset_clause = saved_offset_clause
                except Exception:
                    pass
                    
    except Exception as e:
        print(f"[DEBUG COMPILE] Exception in before_compile: {e}")
        
    return query

def validate_user_isolation(target):
    import flask
    if target.__class__.__name__ == 'User':
        # 1. Check for reserved username / role validation for tenants
        if target.username and target.username.strip().lower() == 'developer':
            if target.tenant_id is not None or (flask.has_request_context() and get_current_tenant_id() is not None):
                raise ValueError("Developer is a reserved system account and cannot be used within a tenant.")
                
        if hasattr(target, 'role') and target.role:
            role_lower = target.role.strip().lower()
            if role_lower == 'developer':
                target.role = 'Developer'
            elif role_lower == 'sub-developer':
                target.role = 'Sub-Developer'
                
            if target.role in ('Developer', 'Sub-Developer'):
                if target.tenant_id is not None or (flask.has_request_context() and get_current_tenant_id() is not None):
                    raise ValueError("Developer is a reserved system account and cannot be used within a tenant.")
                
                # If in a request context, only allow logged-in developers to manage developer roles
                if flask.has_request_context():
                    from flask_login import current_user
                    is_authed = current_user and current_user.is_authenticated
                    current_role = getattr(current_user, 'role', None) if is_authed else None
                    if current_role not in ('Developer', 'Sub-Developer'):
                        raise PermissionError("Access denied: Tenant accounts cannot create or manage Developer accounts.")
            else:
                # For tenant users, ensure they cannot escape their tenant boundary or clear tenant_id
                if flask.has_request_context():
                    t_id = get_current_tenant_id()
                    if t_id is not None:
                        if target.tenant_id is None or target.tenant_id != t_id:
                            target.tenant_id = t_id
                            
        # 2. Check for username clash with developers globally
        if target.username and flask.has_request_context():
            t_id = get_current_tenant_id()
            if t_id is not None:
                clash = User.query.execution_options(skip_tenant_filter=True).filter(
                    User.username == target.username,
                    User.role.in_(['Developer', 'Sub-Developer'])
                ).first()
                if clash and clash.id != target.id:
                    raise ValueError("This username is reserved and cannot be used.")

@event.listens_for(db.Model, 'before_insert', propagate=True)
def before_insert_listener(mapper, connection, target):
    validate_user_isolation(target)
    
    # Enforce tenant context for non-developer models
    if not (hasattr(target, 'role') and getattr(target, 'role', None) in ('Developer', 'Sub-Developer')):
        if hasattr(target, 'tenant_id'):
            tenant_id = get_current_tenant_id()
            if tenant_id is not None:
                target.tenant_id = tenant_id

@event.listens_for(db.Model, 'before_update', propagate=True)
def before_update_listener(mapper, connection, target):
    validate_user_isolation(target)
    
    if hasattr(target, 'role') and getattr(target, 'role', None) in ('Developer', 'Sub-Developer'):
        if hasattr(target, 'tenant_id'):
            target.tenant_id = None
    else:
        if hasattr(target, 'tenant_id'):
            tenant_id = get_current_tenant_id()
            if tenant_id is not None:
                target.tenant_id = tenant_id

@event.listens_for(db.Model, 'load', propagate=True)
def load_listener(target, context):
    # Enforce tenant boundary check on load
    if hasattr(target, 'role') and getattr(target, 'role', None) in ('Developer', 'Sub-Developer'):
        return
        
    if has_request_context():
        if request.path.startswith('/developer') or request.endpoint in ('auth.login', 'auth.logout', 'developer.developer_login', 'auth.reset_admin_password'):
            return
            
    tenant_id = get_current_tenant_id()
    if tenant_id is None:
        return
        
    if hasattr(target, 'tenant_id') and target.tenant_id is not None:
        if target.tenant_id != tenant_id:
            print(f"[DEBUG ISOLATION] Tenant Mismatch! Model: {target.__class__.__name__}, ID: {getattr(target, 'id', None)}, record tenant_id: {target.tenant_id}, active tenant_id: {tenant_id}")
            from flask import abort
            abort(403, description="Tenant boundary violation.")
            
class AbstractBaseModel(db.Model):
    __abstract__ = True
    
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None), index=True)
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None), onupdate=lambda: datetime.now(UTC).replace(tzinfo=None))
    created_by = db.Column(db.Integer, nullable=True)
    updated_by = db.Column(db.Integer, nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    deleted_at = db.Column(db.DateTime, nullable=True)
    
    # SaaS multi-tenancy addition
    tenant_id = db.Column(db.Integer, db.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=True, index=True)
    status = db.Column(db.String(50), default='Active', nullable=True, index=True)

class User(AbstractBaseModel, UserMixin):
    __tablename__ = 'users'
    
    __table_args__ = (
        db.UniqueConstraint('tenant_id', 'username', name='uq_user_tenant_username'),
        db.UniqueConstraint('tenant_id', 'email', name='uq_user_tenant_email'),
    )
    
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(30), nullable=False)  # Super Admin, Society Admin, Facility Manager, Resident
    email = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(20), default='Active')  # Active, Suspended
    allow_qr_regen = db.Column(db.Boolean, default=False)
    profile_picture = db.Column(db.String(255), nullable=True)
    developer_permissions = db.Column(db.Text, default='{}') # JSON string of permissions
    # created_at handled by base model
    
    # Staff / Guard profile fields
    employee_id = db.Column(db.String(50), nullable=True)
    staff_category = db.Column(db.String(100), nullable=True)
    shifts = db.Column(db.String(255), nullable=True)
    joining_date = db.Column(db.Date, nullable=True)
    exit_date = db.Column(db.Date, nullable=True)
    aadhar_attachment = db.Column(db.String(255), nullable=True)
    full_name = db.Column(db.String(100), nullable=True)
    date_of_birth = db.Column(db.Date, nullable=True)
    mobile_number = db.Column(db.String(15), nullable=True)
    
    # Relationships
    tenant = db.relationship('Tenant', backref=db.backref('users_list', lazy=True))
    resident = db.relationship('Resident', backref='user', uselist=False)
    audit_logs = db.relationship('AuditLog', backref='user', lazy=True)
    notices_created = db.relationship('Notice', backref='creator', lazy=True)

    def get_developer_permissions(self):
        if not self.developer_permissions:
            return {}
        try:
            return json.loads(self.developer_permissions)
        except Exception:
            return {}

    def set_developer_permissions(self, perms):
        self.developer_permissions = json.dumps(perms)

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"


class Cluster(AbstractBaseModel):
    __tablename__ = 'clusters'
    __table_args__ = (db.UniqueConstraint('name', 'tenant_id', name='uq_clusters_name_tenant'),)
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    is_default = db.Column(db.Boolean, default=False)
    status = db.Column(db.String(20), default='Active')  # Active, Inactive

    # Cascade deletes to preserve referential integrity
    towers = db.relationship('Tower', backref='cluster', cascade='all, delete-orphan', lazy=True)
    flats = db.relationship('Flat', backref='cluster', cascade='all, delete-orphan', lazy=True)
    residents = db.relationship('Resident', backref='cluster', cascade='all, delete-orphan', lazy=True)
    bookings = db.relationship('Booking', backref='cluster', cascade='all, delete-orphan', lazy=True)
    attendances = db.relationship('Attendance', backref='cluster', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<Cluster {self.name}>"


class Tower(AbstractBaseModel):
    __tablename__ = 'towers'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    cluster_id = db.Column(db.Integer, db.ForeignKey('clusters.id', ondelete='CASCADE'), nullable=False, index=True)
    floors_count = db.Column(db.Integer, nullable=False, default=1)
    status = db.Column(db.String(20), default='Active')  # Active, Inactive

    # Relationships
    flats = db.relationship('Flat', backref='tower', cascade='all, delete-orphan', lazy=True)
    residents = db.relationship('Resident', backref='tower', cascade='all, delete-orphan', lazy=True)
    bookings = db.relationship('Booking', backref='tower', cascade='all, delete-orphan', lazy=True)
    attendances = db.relationship('Attendance', backref='tower', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<Tower {self.name} (Cluster ID: {self.cluster_id})>"





class Flat(AbstractBaseModel):
    __tablename__ = 'flats'
    
    id = db.Column(db.Integer, primary_key=True)
    flat_number = db.Column(db.String(20), nullable=False, index=True)
    flat_type = db.Column(db.String(30), nullable=False)  # 1BHK, 2BHK, 3BHK, 4BHK, Penthouse
    area = db.Column(db.Integer, nullable=False)  # Square Feet
    owner_name = db.Column(db.String(100), nullable=True)
    status = db.Column(db.String(30), default='Vacant')  # Occupied, Vacant, Maintenance
    
    tower_id = db.Column(db.Integer, db.ForeignKey('towers.id', ondelete='CASCADE'), nullable=False, index=True)
    cluster_id = db.Column(db.Integer, db.ForeignKey('clusters.id', ondelete='CASCADE'), nullable=False, index=True)

    # Shifting from Resident Profile
    owner_name_1 = db.Column(db.String(100), nullable=True)
    owner_name_2 = db.Column(db.String(100), nullable=True)
    owner_name_3 = db.Column(db.String(100), nullable=True)
    possession_date = db.Column(db.String(30), nullable=True)
    
    # Mortgage Details
    lender_name = db.Column(db.String(150), nullable=True)
    lender_address = db.Column(db.Text, nullable=True)
    lender_pan_tan = db.Column(db.String(30), nullable=True)
    principal_amount = db.Column(db.Float, nullable=True)
    tenure = db.Column(db.String(30), nullable=True)
    owner_pan = db.Column(db.String(30), nullable=True)

    # Relationships
    residents = db.relationship('Resident', backref='flat', cascade='all, delete-orphan', lazy=True)
    bookings = db.relationship('Booking', backref='flat', cascade='all, delete-orphan', lazy=True)
    attendances = db.relationship('Attendance', backref='flat', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<Flat {self.flat_number}>"


class Resident(AbstractBaseModel):
    __tablename__ = 'residents'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    
    cluster_id = db.Column(db.Integer, db.ForeignKey('clusters.id', ondelete='CASCADE'), nullable=False, index=True)
    tower_id = db.Column(db.Integer, db.ForeignKey('towers.id', ondelete='CASCADE'), nullable=False, index=True)
    flat_id = db.Column(db.Integer, db.ForeignKey('flats.id', ondelete='CASCADE'), nullable=False, index=True)
    
    type = db.Column(db.String(20), nullable=False)  # Owner, Tenant
    mobile = db.Column(db.String(20), nullable=False, index=True)
    email = db.Column(db.String(100), nullable=False)
    
    family_members = db.Column(db.Text, nullable=True)  # Store list as JSON string
    vehicle_details = db.Column(db.Text, nullable=True)  # Store list as JSON string
    emergency_contact = db.Column(db.String(150), nullable=True)
    profile_photo = db.Column(db.String(255), nullable=True)  # File path
    status = db.Column(db.String(20), default='Active')  # Active, Inactive

    # Resident Profile Enhancements
    owner_name_1 = db.Column(db.String(100), nullable=True)
    owner_name_2 = db.Column(db.String(100), nullable=True)
    owner_name_3 = db.Column(db.String(100), nullable=True)
    possession_date = db.Column(db.String(30), nullable=True)
    agreement_start_date = db.Column(db.String(30), nullable=True)
    agreement_end_date = db.Column(db.String(30), nullable=True)
    vehicle_type = db.Column(db.String(50), nullable=True)
    parking_no = db.Column(db.String(50), nullable=True)
    pet = db.Column(db.String(10), nullable=True)

    # Mortgage Details
    lender_name = db.Column(db.String(150), nullable=True)
    lender_address = db.Column(db.Text, nullable=True)
    lender_pan_tan = db.Column(db.String(30), nullable=True)
    principal_amount = db.Column(db.Float, nullable=True)
    tenure = db.Column(db.String(30), nullable=True)
    owner_pan = db.Column(db.String(30), nullable=True)

    # Relationships
    bookings = db.relationship('Booking', backref='resident', cascade='all, delete-orphan', lazy=True)
    attendances = db.relationship('Attendance', backref='resident', cascade='all, delete-orphan', lazy=True)
    complaints = db.relationship('Complaint', backref='resident', cascade='all, delete-orphan', lazy=True)

    def get_family_members_list(self):
        if not self.family_members:
            return []
        if getattr(self, '_parsed_family_members_raw', None) == self.family_members:
            return self._parsed_family_members
        try:
            res = json.loads(self.family_members)
            self._parsed_family_members_raw = self.family_members
            self._parsed_family_members = res
            return res
        except Exception:
            return []

    def get_vehicle_details_list(self):
        if not self.vehicle_details:
            return []
        if getattr(self, '_parsed_vehicle_details_raw', None) == self.vehicle_details:
            return self._parsed_vehicle_details
        try:
            res = json.loads(self.vehicle_details)
            self._parsed_vehicle_details_raw = self.vehicle_details
            self._parsed_vehicle_details = res
            return res
        except Exception:
            return []

    def __repr__(self):
        return f"<Resident {self.name} (Flat: {self.flat_id})>"


class Facility(AbstractBaseModel):
    __tablename__ = 'facilities'
    __table_args__ = (
        db.UniqueConstraint('name', 'tenant_id', name='uq_facilities_name_tenant'),
        db.UniqueConstraint('code', 'tenant_id', name='uq_facilities_code_tenant'),
    )
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    code = db.Column(db.String(30), nullable=False, index=True)  # GYM, CLUB, PARTY, COMM, INDOOR_TT, etc.
    capacity = db.Column(db.Integer, nullable=False)
    category = db.Column(db.String(50), default='Other')
    booking_rules = db.Column(db.Text, nullable=True)
    opening_hour = db.Column(db.Time, nullable=True)
    closing_hour = db.Column(db.Time, nullable=True)
    slot_duration_mins = db.Column(db.Integer, default=60)  # e.g., 60 mins slots
    
    # BookMyShow Style Pricing & Configuration
    booking_charges = db.Column(db.Numeric(10, 2), default=0.0)
    deposit = db.Column(db.Numeric(10, 2), default=0.0)
    
    is_bookable = db.Column(db.Boolean, default=False)
    
    first_half_start = db.Column(db.Time, nullable=True, default=time(10, 0))
    first_half_end = db.Column(db.Time, nullable=True, default=time(14, 0))
    first_half_charge = db.Column(db.Numeric(10, 2), default=6000.0)
    
    second_half_start = db.Column(db.Time, nullable=True, default=time(18, 0))
    second_half_end = db.Column(db.Time, nullable=True, default=time(22, 0))
    second_half_charge = db.Column(db.Numeric(10, 2), default=6000.0)
    
    full_day_start = db.Column(db.Time, nullable=True, default=time(10, 0))
    full_day_end = db.Column(db.Time, nullable=True, default=time(22, 0))
    full_day_charge = db.Column(db.Numeric(10, 2), default=12000.0)
    
    maintenance_schedule = db.Column(db.Text, nullable=True)  # Day of week or dates
    status = db.Column(db.String(20), default='Active')  # Active, Inactive, Maintenance

    # Relationships
    bookings = db.relationship('Booking', backref='facility', cascade='all, delete-orphan', lazy=True)
    attendances = db.relationship('Attendance', backref='facility', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<Facility {self.name}>"


class Booking(AbstractBaseModel):
    __tablename__ = 'bookings'
    
    id = db.Column(db.Integer, primary_key=True)
    facility_id = db.Column(db.Integer, db.ForeignKey('facilities.id', ondelete='CASCADE'), nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=False, index=True)
    
    # Store cluster/tower/floor/flat redundancy to fulfill mandatory reports requirement efficiently
    cluster_id = db.Column(db.Integer, db.ForeignKey('clusters.id', ondelete='CASCADE'), nullable=False, index=True)
    tower_id = db.Column(db.Integer, db.ForeignKey('towers.id', ondelete='CASCADE'), nullable=False, index=True)
    flat_id = db.Column(db.Integer, db.ForeignKey('flats.id', ondelete='CASCADE'), nullable=False, index=True)
    
    event_name = db.Column(db.String(150), nullable=False)
    booking_date = db.Column(db.Date, nullable=False, index=True)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    slot_type = db.Column(db.String(50), nullable=True) # First Half, Second Half, Full Day, Custom
    applied_charge = db.Column(db.Numeric(10, 2), nullable=True)
    guests_count = db.Column(db.Integer, default=0)
    status = db.Column(db.String(30), default='Pending')  # Pending, Approved, Cancelled
    payment_status = db.Column(db.String(30), default='Unpaid')  # Unpaid, Paid, Waived
    remarks = db.Column(db.Text, nullable=True)
    document_path = db.Column(db.String(255), nullable=True)
    # created_at handled by base model

    def __repr__(self):
        return f"<Booking {self.event_name} (Facility: {self.facility_id})>"


class Attendance(AbstractBaseModel):
    __tablename__ = 'attendances'
    
    id = db.Column(db.Integer, primary_key=True)
    facility_id = db.Column(db.Integer, db.ForeignKey('facilities.id', ondelete='CASCADE'), nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=False, index=True)
    
    cluster_id = db.Column(db.Integer, db.ForeignKey('clusters.id', ondelete='CASCADE'), nullable=False, index=True)
    tower_id = db.Column(db.Integer, db.ForeignKey('towers.id', ondelete='CASCADE'), nullable=False, index=True)
    flat_id = db.Column(db.Integer, db.ForeignKey('flats.id', ondelete='CASCADE'), nullable=False, index=True)
    
    date = db.Column(db.Date, nullable=False, index=True)
    check_in = db.Column(db.Time, nullable=False)
    check_out = db.Column(db.Time, nullable=True)
    duration_mins = db.Column(db.Integer, nullable=True)
    
    attendance_source = db.Column(db.String(50), default='Manual')  # 'Manual', 'QR', 'Device'
    device_id = db.Column(db.Integer, db.ForeignKey('devices.id', ondelete='SET NULL'), nullable=True)
    capture_method = db.Column(db.String(50), nullable=True)
    sync_status = db.Column(db.String(30), default='Synced')
    vendor = db.Column(db.String(50), nullable=True)
    raw_payload = db.Column(db.Text, nullable=True)
    
    device = db.relationship('Device', backref=db.backref('attendances', lazy=True))

    def __repr__(self):
        return f"<Attendance Resident: {self.resident_id} Facility: {self.facility_id} Date: {self.date}>"


class Notice(AbstractBaseModel):
    __tablename__ = 'notices'
    
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    content = db.Column(db.Text(length=16777215), nullable=False)
    target_role = db.Column(db.String(50), default='All')  # All, Resident, Facility Manager
    created_by = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    attachment_path = db.Column(db.String(255), nullable=True)
    # created_at handled by base model

    def __repr__(self):
        return f"<Notice {self.title}>"


class AuditLog(AbstractBaseModel):
    __tablename__ = 'audit_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    username = db.Column(db.String(80), nullable=False)
    action = db.Column(db.String(255), nullable=False)
    ip_address = db.Column(db.String(45), nullable=True)
    timestamp = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))
    details = db.Column(db.Text, nullable=True)

    def __repr__(self):
        return f"<AuditLog {self.username} - {self.action}>"


class Complaint(AbstractBaseModel):
    __tablename__ = 'complaints'
    
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=False)
    
    category = db.Column(db.String(50), nullable=False)  # Plumbing, Electrical, Housekeeping, Security, General
    subject = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=False)
    
    status = db.Column(db.String(30), default='Open')  # Open, In Progress, Resolved, Closed
    priority = db.Column(db.String(20), default='Normal')  # High, Normal, Low
    resolution_notes = db.Column(db.Text, nullable=True)

    def __repr__(self):
        return f"<Complaint {self.subject} (Status: {self.status})>"


def default_qr_expiry():
    return datetime.now(UTC).replace(tzinfo=None) + timedelta(days=365)

class QRCode(AbstractBaseModel):
    __tablename__ = 'qr_codes'
    
    id = db.Column(db.Integer, primary_key=True)
    facility_id = db.Column(db.Integer, db.ForeignKey('facilities.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=True)
    qr_token = db.Column(db.String(100), unique=True, nullable=False, index=True)
    status = db.Column(db.String(20), default='Active')  # Active, Inactive, Regenerated, Deleted
    expires_at = db.Column(db.DateTime, nullable=True, default=default_qr_expiry)
    
    # Relationships
    facility = db.relationship('Facility', backref=db.backref('qr_codes', cascade='all, delete-orphan', lazy=True))
    user = db.relationship('User', backref=db.backref('qr_codes', cascade='all, delete-orphan', lazy=True))

    @property
    def display_expiry(self):
        if self.expires_at:
            return self.expires_at
        if self.created_at:
            return self.created_at + timedelta(days=365)
        return datetime.now(UTC).replace(tzinfo=None) + timedelta(days=365)

    def __repr__(self):
        return f"<QRCode {self.qr_token} for Facility: {self.facility_id} User: {self.user_id}>"


class EmailSetting(AbstractBaseModel):
    __tablename__ = 'email_settings'
    
    id = db.Column(db.Integer, primary_key=True)
    gmail_id = db.Column(db.String(120), nullable=True)
    app_password = db.Column(db.String(255), nullable=True)  # stored encrypted
    sender_name = db.Column(db.String(100), nullable=True)
    
    # Custom SMTP Settings
    smtp_host = db.Column(db.String(120), nullable=True)
    smtp_port = db.Column(db.Integer, nullable=True)
    smtp_security = db.Column(db.String(20), nullable=True)  # SSL/TLS, STARTTLS, None
    smtp_username = db.Column(db.String(120), nullable=True)
    smtp_password = db.Column(db.String(255), nullable=True)  # stored encrypted
    from_name = db.Column(db.String(100), nullable=True)
    from_email = db.Column(db.String(120), nullable=True)

    def __repr__(self):
        return f"<EmailSetting {self.gmail_id}>"


class AppSetting(AbstractBaseModel):
    """System-wide key-value settings. Accessible only by Super Admin."""
    __tablename__ = 'app_settings'
    __table_args__ = (db.UniqueConstraint('key', 'tenant_id', name='uq_app_settings_key_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), nullable=False, index=True)
    value = db.Column(db.Text, nullable=False)

    def __repr__(self):
        return f"<AppSetting {self.key}={self.value[:40]}>"

class ServiceRequestField(AbstractBaseModel):
    __tablename__ = 'service_request_fields'
    
    id = db.Column(db.Integer, primary_key=True)
    facility_id = db.Column(db.Integer, db.ForeignKey('facilities.id', ondelete='CASCADE'), nullable=False)
    name = db.Column(db.String(100), nullable=False) # Internal identifier
    label = db.Column(db.String(150), nullable=False) # Display name
    field_type = db.Column(db.String(50), nullable=False) # Text, Number, Date, Dropdown, etc.
    is_mandatory = db.Column(db.Boolean, default=False)
    options = db.Column(db.Text, nullable=True) # JSON string for dropdown/radio choices
    default_value = db.Column(db.String(255), nullable=True)
    order = db.Column(db.Integer, default=0)
    
    facility = db.relationship('Facility', backref=db.backref('form_fields', cascade='all, delete-orphan', lazy=True))

    def __repr__(self):
        return f"<ServiceRequestField {self.label} for Facility {self.facility_id}>"


class ServiceRequest(AbstractBaseModel):
    __tablename__ = 'service_requests'
    
    id = db.Column(db.Integer, primary_key=True)
    facility_id = db.Column(db.Integer, db.ForeignKey('facilities.id', ondelete='CASCADE'), nullable=False)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=True)
    status = db.Column(db.String(30), default='Pending')  # Pending, Approved, Rejected, More Info
    approver_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    admin_remarks = db.Column(db.Text, nullable=True)
    form_data = db.Column(db.Text, nullable=False) # JSON blob containing the submitted dynamic fields
    attachment_path = db.Column(db.String(255), nullable=True)
    
    facility = db.relationship('Facility', backref=db.backref('service_requests', cascade='all, delete-orphan', lazy=True))
    resident = db.relationship('Resident', backref=db.backref('service_requests', cascade='all, delete-orphan', lazy=True))
    approver = db.relationship('User', foreign_keys=[approver_id])

    def __repr__(self):
        return f"<ServiceRequest {self.id} for Resident {self.resident_id} (Status: {self.status})>"


class DemoEnquiry(AbstractBaseModel):
    __tablename__ = 'demo_enquiries'
    
    id = db.Column(db.Integer, primary_key=True)
    society_name = db.Column(db.String(150), nullable=False)
    towers_count = db.Column(db.Integer, nullable=False)
    flats_count = db.Column(db.Integer, nullable=False)
    contact_person = db.Column(db.String(100), nullable=False)
    designation = db.Column(db.String(100), nullable=False)
    mobile = db.Column(db.String(20), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    city = db.Column(db.String(100), nullable=False)
    state = db.Column(db.String(100), nullable=False)
    society_type = db.Column(db.String(50), nullable=False)
    current_system = db.Column(db.String(150), nullable=True)
    preferred_date_time = db.Column(db.String(100), nullable=True)
    message = db.Column(db.Text, nullable=True)

    def __repr__(self):
        return f"<DemoEnquiry {self.society_name} - {self.contact_person}>"


class ContactRequest(AbstractBaseModel):
    __tablename__ = 'contact_requests'
    
    id = db.Column(db.Integer, primary_key=True)
    requester_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=False, index=True)
    requested_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=False, index=True)
    status = db.Column(db.String(30), default='Pending') # Pending, Approved, Rejected
    
    # Relationships
    requester = db.relationship('Resident', foreign_keys=[requester_id], backref=db.backref('sent_contact_requests', cascade='all, delete-orphan', lazy=True))
    requested = db.relationship('Resident', foreign_keys=[requested_id], backref=db.backref('received_contact_requests', cascade='all, delete-orphan', lazy=True))
    
    def __repr__(self):
        return f"<ContactRequest {self.id}: {self.requester_id} -> {self.requested_id} ({self.status})>"


class Notification(AbstractBaseModel):
    __tablename__ = 'notifications'
    __table_args__ = (
        db.Index('ix_notif_user_read_del', 'user_id', 'is_read', 'deleted_at'),
    )
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    link = db.Column(db.String(255), nullable=True) # URL / Route to navigate to
    is_read = db.Column(db.Boolean, default=False, index=True)
    
    # Relationship
    user = db.relationship('User', backref=db.backref('notifications', cascade='all, delete-orphan', lazy=True))
    
    def __repr__(self):
        return f"<Notification {self.id} for User {self.user_id} - Read: {self.is_read}>"


class DeviceIntegration(AbstractBaseModel):
    __tablename__ = 'device_integrations'
    __table_args__ = (db.UniqueConstraint('name', 'tenant_id', name='uq_device_integrations_name_tenant'),)
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    protocol = db.Column(db.String(30), nullable=False)  # REST API, Webhook, SOAP, GraphQL, WebSocket, MQTT, Database Sync, FTP/SFTP, Cloud API, Local Agent, etc.
    base_url = db.Column(db.String(255), nullable=True)
    endpoints = db.Column(db.Text, nullable=True)  # JSON string
    auth_type = db.Column(db.String(30), default='None')  # API Key, Bearer Token, Basic Auth, OAuth2, None
    auth_credentials = db.Column(db.Text, nullable=True)  # JSON string
    headers = db.Column(db.Text, nullable=True)  # JSON string
    http_method = db.Column(db.String(10), default='POST')
    request_mapping = db.Column(db.Text, nullable=True)  # JSON string
    response_mapping = db.Column(db.Text, nullable=True)  # JSON string
    timeout_secs = db.Column(db.Integer, default=10)
    retry_limit = db.Column(db.Integer, default=3)
    api_version = db.Column(db.String(20), default='v1')
    environment = db.Column(db.String(20), default='Production')  # Development, UAT, Production
    custom_parser_code = db.Column(db.Text, nullable=True) # User-defined python parser/mapping script

    def __repr__(self):
        return f"<DeviceIntegration {self.name} ({self.protocol})>"


class Device(AbstractBaseModel):
    __tablename__ = 'devices'
    __table_args__ = (db.UniqueConstraint('serial_no', 'tenant_id', name='uq_devices_serial_no_tenant'),)
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    company = db.Column(db.String(50), nullable=False)  # Vendor (eSSL, ZKTeco, etc.)
    model = db.Column(db.String(100), nullable=True)
    serial_no = db.Column(db.String(100), nullable=False, index=True)
    device_type = db.Column(db.String(50), nullable=False)  # Fingerprint, Face Recognition, Palm, Iris, RFID, NFC, etc.
    location_details = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(20), default='Offline')  # Online, Offline, Maintenance
    last_sync = db.Column(db.DateTime, nullable=True)
    environment = db.Column(db.String(20), default='Production')  # Development, UAT, Production
    
    # Hierarchy links
    cluster_id = db.Column(db.Integer, db.ForeignKey('clusters.id', ondelete='SET NULL'), nullable=True)
    tower_id = db.Column(db.Integer, db.ForeignKey('towers.id', ondelete='SET NULL'), nullable=True)
    
    # Integration link
    integration_id = db.Column(db.Integer, db.ForeignKey('device_integrations.id', ondelete='SET NULL'), nullable=True)
    
    # Relationships
    cluster = db.relationship('Cluster', backref=db.backref('devices', lazy=True))
    tower = db.relationship('Tower', backref=db.backref('devices', lazy=True))
    integration = db.relationship('DeviceIntegration', backref=db.backref('devices', lazy=True))

    def __repr__(self):
        return f"<Device {self.name} - S/N: {self.serial_no}>"


class DeviceLog(AbstractBaseModel):
    __tablename__ = 'device_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey('devices.id', ondelete='CASCADE'), nullable=True)
    log_type = db.Column(db.String(30), nullable=False)  # API Request, Sync, Connection, Heartbeat
    direction = db.Column(db.String(10), nullable=False)  # Inbound, Outbound
    payload = db.Column(db.Text, nullable=True)  # Raw body
    status = db.Column(db.String(20), default='Success')  # Success, Failed, Pending
    error_message = db.Column(db.Text, nullable=True)
    response_time_ms = db.Column(db.Integer, nullable=True)
    
    # Relationship
    device = db.relationship('Device', backref=db.backref('logs', cascade='all, delete-orphan', lazy=True))

    def __repr__(self):
        return f"<DeviceLog {self.log_type} - Device: {self.device_id} ({self.status})>"


class Visitor(AbstractBaseModel):
    __tablename__ = 'visitors'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    mobile = db.Column(db.String(20), nullable=False, index=True)
    gender = db.Column(db.String(20), nullable=True)
    company_name = db.Column(db.String(100), nullable=True)
    vehicle_number = db.Column(db.String(30), nullable=True)
    id_proof_type = db.Column(db.String(50), nullable=True)
    id_proof_number = db.Column(db.String(50), nullable=True)
    is_favourite = db.Column(db.Boolean, default=False)
    is_blacklisted = db.Column(db.Boolean, default=False)
    
    # Mapping for daily help / service providers
    frequent_visitor_type = db.Column(db.String(50), nullable=True)  # Maid, Cook, Driver, Caretaker, Tutor, Nurse, Laundry, Gardener, Milkman, Newspaper, Other
    working_days = db.Column(db.String(100), nullable=True)  # Comma-separated: Mon,Tue...
    pass_type = db.Column(db.String(30), nullable=True)  # Permanent, Temporary
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='SET NULL'), nullable=True)
    photo_url = db.Column(db.String(255), nullable=True)
    
    # Relationships
    resident = db.relationship('Resident', backref=db.backref('mapped_visitors', lazy=True))
    
    def __repr__(self):
        return f"<Visitor {self.name} - Mobile: {self.mobile}>"


class VisitorEntry(AbstractBaseModel):
    __tablename__ = 'visitor_entries'
    
    id = db.Column(db.Integer, primary_key=True)
    visitor_id = db.Column(db.Integer, db.ForeignKey('visitors.id', ondelete='CASCADE'), nullable=False, index=True)
    visitor_type = db.Column(db.String(50), nullable=False)  # Guest, Delivery, Service Provider, Daily Help, Emergency, Walk-in
    purpose = db.Column(db.String(255), nullable=True)
    
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=False, index=True)
    flat_id = db.Column(db.Integer, db.ForeignKey('flats.id', ondelete='CASCADE'), nullable=False, index=True)
    tower_id = db.Column(db.Integer, db.ForeignKey('towers.id', ondelete='CASCADE'), nullable=False, index=True)
    cluster_id = db.Column(db.Integer, db.ForeignKey('clusters.id', ondelete='CASCADE'), nullable=False, index=True)
    
    security_guard_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    entry_time = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None), index=True)
    entry_gate = db.Column(db.String(100), nullable=True)
    
    num_visitors = db.Column(db.Integer, default=1)
    carrying_material = db.Column(db.Boolean, default=False)
    material_details = db.Column(db.Text, nullable=True)
    expected_duration_mins = db.Column(db.Integer, nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(50), default='Awaiting Approval', index=True)  # Awaiting Approval, Approved, Denied, Checked In, Checked Out, Expired, Cancelled
    
    approval_time = db.Column(db.DateTime, nullable=True)
    approval_time_limit_mins = db.Column(db.Integer, nullable=True)
    pass_id = db.Column(db.Integer, nullable=True)  # Reference to QR or OTP pass ID if any
    
    # Ring & Action Audits
    ring_start_time = db.Column(db.DateTime, nullable=True)
    ring_end_time = db.Column(db.DateTime, nullable=True)
    ring_duration = db.Column(db.Integer, nullable=True)
    resident_action = db.Column(db.String(50), nullable=True)
    action_timestamp = db.Column(db.DateTime, nullable=True)
    
    # Relationships
    visitor = db.relationship('Visitor', backref=db.backref('entries', lazy=True))
    resident = db.relationship('Resident', backref=db.backref('visitor_entries', lazy=True))
    flat = db.relationship('Flat', backref=db.backref('visitor_entries', lazy=True))
    tower = db.relationship('Tower', backref=db.backref('visitor_entries', lazy=True))
    cluster = db.relationship('Cluster', backref=db.backref('visitor_entries', lazy=True))
    guard = db.relationship('User', backref=db.backref('guard_entries', lazy=True))

    def __repr__(self):
        return f"<VisitorEntry {self.id} - Visitor: {self.visitor_id} Status: {self.status}>"


class VisitorExit(AbstractBaseModel):
    __tablename__ = 'visitor_exits'
    
    id = db.Column(db.Integer, primary_key=True)
    visitor_entry_id = db.Column(db.Integer, db.ForeignKey('visitor_entries.id', ondelete='CASCADE'), nullable=False, index=True)
    exit_time = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))
    exit_gate = db.Column(db.String(100), nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    photo_url = db.Column(db.String(255), nullable=True)
    duration_mins = db.Column(db.Integer, nullable=True)  # Calculated on check-out
    
    # Relationship
    entry = db.relationship('VisitorEntry', backref=db.backref('exit_record', uselist=False, lazy=True))
    
    def __repr__(self):
        return f"<VisitorExit Entry ID: {self.visitor_entry_id} Exit Time: {self.exit_time}>"


class VisitorApproval(AbstractBaseModel):
    __tablename__ = 'visitor_approvals'
    
    id = db.Column(db.Integer, primary_key=True)
    visitor_entry_id = db.Column(db.Integer, db.ForeignKey('visitor_entries.id', ondelete='CASCADE'), nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=False, index=True)
    status = db.Column(db.String(50), default='Pending')  # Pending, Approved, Rejected
    approval_type = db.Column(db.String(50), nullable=True)  # Once, Multiple, Time Limit
    time_limit_mins = db.Column(db.Integer, nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    actioned_at = db.Column(db.DateTime, nullable=True)
    
    # Relationships
    entry = db.relationship('VisitorEntry', backref=db.backref('approvals', lazy=True))
    resident = db.relationship('Resident', backref=db.backref('visitor_approvals', lazy=True))
    
    def __repr__(self):
        return f"<VisitorApproval Entry ID: {self.visitor_entry_id} Status: {self.status}>"


class VisitorPhoto(AbstractBaseModel):
    __tablename__ = 'visitor_photos'
    
    id = db.Column(db.Integer, primary_key=True)
    visitor_id = db.Column(db.Integer, db.ForeignKey('visitors.id', ondelete='CASCADE'), nullable=True)
    visitor_entry_id = db.Column(db.Integer, db.ForeignKey('visitor_entries.id', ondelete='CASCADE'), nullable=True)
    photo_url = db.Column(db.String(255), nullable=False)
    photo_type = db.Column(db.String(50), nullable=False)  # Entry, Exit, ID, Profile
    
    # Relationships
    visitor = db.relationship('Visitor', backref=db.backref('photos', lazy=True))
    entry = db.relationship('VisitorEntry', backref=db.backref('photos', lazy=True))
    
    def __repr__(self):
        return f"<VisitorPhoto ID: {self.id} Type: {self.photo_type}>"


class VisitorNotification(AbstractBaseModel):
    __tablename__ = 'visitor_notifications'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    visitor_entry_id = db.Column(db.Integer, db.ForeignKey('visitor_entries.id', ondelete='SET NULL'), nullable=True)
    event_type = db.Column(db.String(50), nullable=False)  # Visitor Waiting, Visitor Entered, Visitor Exited, Visitor Approved, Visitor Rejected, Delivery Arrived, Emergency Visitor
    message = db.Column(db.Text, nullable=False)
    channel = db.Column(db.String(30), nullable=False)  # App, Email, SMS, WhatsApp
    status = db.Column(db.String(30), default='Sent')  # Sent, Pending, Failed
    sent_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))
    
    # Relationships
    user = db.relationship('User', backref=db.backref('visitor_notifications', lazy=True))
    entry = db.relationship('VisitorEntry', backref=db.backref('notifications', lazy=True))
    
    def __repr__(self):
        return f"<VisitorNotification ID: {self.id} Event: {self.event_type} Channel: {self.channel}>"


class VisitorAudit(AbstractBaseModel):
    __tablename__ = 'visitor_audits'
    
    id = db.Column(db.Integer, primary_key=True)
    visitor_entry_id = db.Column(db.Integer, db.ForeignKey('visitor_entries.id', ondelete='SET NULL'), nullable=True)
    action = db.Column(db.String(100), nullable=False)  # Created Entry, Approved Entry, Checked Out, etc.
    action_by_role = db.Column(db.String(30), nullable=False)  # Security Guard, Resident, Admin
    device = db.Column(db.String(255), nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)
    browser = db.Column(db.String(255), nullable=True)
    gps_coordinates = db.Column(db.String(100), nullable=True)
    details = db.Column(db.Text, nullable=True)
    
    # Relationship
    entry = db.relationship('VisitorEntry', backref=db.backref('audits', lazy=True))
    
    def __repr__(self):
        return f"<VisitorAudit Action: {self.action} Role: {self.action_by_role}>"


class VisitorBlacklist(AbstractBaseModel):
    __tablename__ = 'visitor_blacklists'
    __table_args__ = (db.UniqueConstraint('mobile', 'tenant_id', name='uq_visitor_blacklists_mobile_tenant'),)
    
    id = db.Column(db.Integer, primary_key=True)
    visitor_id = db.Column(db.Integer, db.ForeignKey('visitors.id', ondelete='SET NULL'), nullable=True)
    name = db.Column(db.String(100), nullable=False)
    mobile = db.Column(db.String(20), nullable=False)
    reason = db.Column(db.Text, nullable=False)
    blocked_date = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))
    blocked_by = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    photo_url = db.Column(db.String(255), nullable=True)
    id_proof = db.Column(db.String(100), nullable=True)
    
    # Relationships
    visitor = db.relationship('Visitor', backref=db.backref('blacklist_record', uselist=False, lazy=True))
    blocker = db.relationship('User', backref=db.backref('blocked_visitors', lazy=True))
    
    def __repr__(self):
        return f"<VisitorBlacklist Name: {self.name} Mobile: {self.mobile}>"


class VisitorQRPass(AbstractBaseModel):
    __tablename__ = 'visitor_qr_passes'
    
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=False)
    visitor_name = db.Column(db.String(100), nullable=False)
    mobile = db.Column(db.String(20), nullable=True)
    visit_date = db.Column(db.Date, nullable=False)
    visit_time = db.Column(db.Time, nullable=True)
    expiry_time = db.Column(db.DateTime, nullable=False)
    purpose = db.Column(db.String(255), nullable=True)
    pass_type = db.Column(db.String(50), default='One Time')  # One Time, Frequent, Multiple, Family, Event
    qr_code_token = db.Column(db.String(100), unique=True, nullable=False, index=True)
    otp_code = db.Column(db.String(6), nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(30), default='Pending')  # Pending, Approved, Expired, Cancelled
    
    # Relationships
    resident = db.relationship('Resident', backref=db.backref('qr_passes', lazy=True))
    
    def __repr__(self):
        return f"<VisitorQRPass Visitor: {self.visitor_name} Token: {self.qr_code_token}>"


class VisitorOTPPass(AbstractBaseModel):
    __tablename__ = 'visitor_otp_passes'
    
    id = db.Column(db.Integer, primary_key=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=False)
    visitor_name = db.Column(db.String(100), nullable=False)
    mobile = db.Column(db.String(20), nullable=True)
    visit_date = db.Column(db.Date, nullable=False)
    visit_time = db.Column(db.Time, nullable=True)
    expiry_time = db.Column(db.DateTime, nullable=False)
    purpose = db.Column(db.String(255), nullable=True)
    pass_type = db.Column(db.String(50), default='One Time')  # One Time, Frequent, Multiple, Family, Event
    otp_code = db.Column(db.String(6), nullable=False)
    remarks = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(30), default='Pending')  # Pending, Approved, Expired, Cancelled
    
    # Relationships
    resident = db.relationship('Resident', backref=db.backref('otp_passes', lazy=True))
    
    def __repr__(self):
        return f"<VisitorOTPPass Visitor: {self.visitor_name} OTP: {self.otp_code}>"


class VisitorSetting(AbstractBaseModel):
    __tablename__ = 'visitor_settings'
    __table_args__ = (db.UniqueConstraint('key', 'tenant_id', name='uq_visitor_settings_key_tenant'),)
    
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), nullable=False, index=True)
    value = db.Column(db.Text, nullable=False)
    
    def __repr__(self):
        return f"<VisitorSetting {self.key} = {self.value[:30]}>"


class RoleMenuPermission(AbstractBaseModel):
    __tablename__ = 'role_menu_permissions'
    __table_args__ = (
        db.Index('ix_role_menu_perm_role_key', 'role', 'menu_key'),
    )
    
    id = db.Column(db.Integer, primary_key=True)
    role = db.Column(db.String(30), nullable=False)   # 'SUPER ADMIN', 'admin', 'Security Guard', 'users'
    menu_key = db.Column(db.String(50), nullable=False)
    is_visible = db.Column(db.Boolean, default=True, nullable=False)

    def __repr__(self):
        return f"<RoleMenuPermission {self.role} -> {self.menu_key}: {self.is_visible}>"


class ParkingSlot(AbstractBaseModel):
    __tablename__ = 'parking_slots'
    __table_args__ = (db.UniqueConstraint('slot_number', 'tenant_id', name='uq_parking_slots_slot_number_tenant'),)
    
    id = db.Column(db.Integer, primary_key=True)
    slot_number = db.Column(db.String(50), nullable=False, index=True)
    floor = db.Column(db.String(30), nullable=False, index=True)
    zone = db.Column(db.String(30), nullable=True)
    parking_type = db.Column(db.String(50), nullable=False)  # Resident, Visitor, EV
    status = db.Column(db.String(30), default='Available', index=True)   # Available, Occupied, Reserved, Blocked
    assigned_resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='SET NULL'), nullable=True, index=True)
    cluster_id = db.Column(db.Integer, db.ForeignKey('clusters.id', ondelete='SET NULL'), nullable=True, index=True)
    _assigned_vehicle_number = db.Column('assigned_vehicle_number', db.String(30), nullable=True)
    assigned_date = db.Column(db.DateTime, nullable=True)
    ownership_type = db.Column(db.String(30), default='Own', nullable=True)
    monthly_rent = db.Column(db.Float, nullable=True)

    @hybrid_property
    def assigned_vehicle_number(self):
        if self.resident:
            vehs = self.resident.get_vehicle_details_list()
            if vehs:
                primary = vehs[0]
                num = primary.get('number', '').strip()
                t = primary.get('type', '').strip()
                std_types = {'CAR', 'SUV', 'SEDAN', 'HATCHBACK', 'BIKE', 'SCOOTER', '2 WHEELER', '4 WHEELER', 'EV', 'NA', 'NONE', ''}
                if num and num.upper() != 'NA':
                    return num.upper()
                elif t and t.upper() not in std_types:
                    return t.upper()
                else:
                    return (num or t or 'NA').upper()
        return self._assigned_vehicle_number

    @assigned_vehicle_number.setter
    def assigned_vehicle_number(self, value):
        self._assigned_vehicle_number = value

    @assigned_vehicle_number.expression
    def assigned_vehicle_number(cls):
        return cls._assigned_vehicle_number

    # Relationships
    resident = db.relationship('Resident', backref=db.backref('assigned_slots', lazy=True))
    cluster = db.relationship('Cluster', backref=db.backref('parking_slots', lazy=True))

    def __repr__(self):
        return f"<ParkingSlot {self.slot_number} Status: {self.status}>"


class ParkingTransaction(AbstractBaseModel):
    __tablename__ = 'parking_transactions'
    
    id = db.Column(db.Integer, primary_key=True)
    slot_id = db.Column(db.Integer, db.ForeignKey('parking_slots.id', ondelete='CASCADE'), nullable=True, index=True)
    vehicle_number = db.Column(db.String(30), nullable=False, index=True)
    vehicle_type = db.Column(db.String(30), nullable=True)
    user_type = db.Column(db.String(30), nullable=False)  # Resident, Visitor
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='SET NULL'), nullable=True, index=True)
    visitor_entry_id = db.Column(db.Integer, db.ForeignKey('visitor_entries.id', ondelete='SET NULL'), nullable=True, index=True)
    entry_time = db.Column(db.DateTime, default=lambda: datetime.utcnow(), index=True)
    exit_time = db.Column(db.DateTime, nullable=True)
    duration_mins = db.Column(db.Integer, nullable=True)
    status = db.Column(db.String(30), default='Active', index=True)   # Active, Completed
    remarks = db.Column(db.Text, nullable=True)
    guard_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)

    # Relationships
    slot = db.relationship('ParkingSlot', backref=db.backref('transactions', lazy=True))
    resident = db.relationship('Resident', backref=db.backref('parking_transactions', lazy=True))
    visitor_entry = db.relationship('VisitorEntry', backref=db.backref('parking_transactions', lazy=True))
    guard = db.relationship('User', backref=db.backref('parking_guard_actions', lazy=True))

    def __repr__(self):
        return f"<ParkingTransaction Slot: {self.slot_id} Vehicle: {self.vehicle_number} Status: {self.status}>"


class ParkingSetting(AbstractBaseModel):
    __tablename__ = 'parking_settings'
    __table_args__ = (db.UniqueConstraint('key', 'tenant_id', name='uq_parking_settings_key_tenant'),)
    
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), nullable=False, index=True)
    value = db.Column(db.Text, nullable=False)

    def __repr__(self):
        return f"<ParkingSetting {self.key} = {self.value[:30]}>"


class ParkingZone(AbstractBaseModel):
    __tablename__ = 'parking_zones'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False, index=True)
    floor = db.Column(db.String(30), nullable=False)  # LG, UG, P1, Open
    cluster_id = db.Column(db.Integer, db.ForeignKey('clusters.id', ondelete='CASCADE'), nullable=False, index=True)
    status = db.Column(db.String(20), default='Active')  # Active, Inactive
    
    # Relationship
    cluster = db.relationship('Cluster', backref=db.backref('parking_zones', cascade='all, delete-orphan', lazy=True))
    
    def __repr__(self):
        return f"<ParkingZone {self.name} Floor: {self.floor}>"


class Survey(AbstractBaseModel):
    __tablename__ = 'surveys'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True)
    start_date = db.Column(db.DateTime, nullable=True)
    end_date = db.Column(db.DateTime, nullable=True)
    is_anonymous = db.Column(db.Boolean, default=False)
    allow_multiple_responses = db.Column(db.Boolean, default=False)
    thank_you_message = db.Column(db.Text, nullable=True, default="Thank you for completing the survey.")
    token = db.Column(db.String(64), unique=True, index=True, nullable=False)

    # Relationships
    fields = db.relationship('SurveyField', backref='survey', lazy=True, cascade="all, delete-orphan", order_by="SurveyField.display_order")
    responses = db.relationship('SurveyResponse', backref='survey', lazy=True, cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Survey {self.name}>"


class SurveyField(AbstractBaseModel):
    __tablename__ = 'survey_fields'
    
    id = db.Column(db.Integer, primary_key=True)
    survey_id = db.Column(db.Integer, db.ForeignKey('surveys.id', ondelete='CASCADE'), nullable=False, index=True)
    label = db.Column(db.String(255), nullable=False)
    field_type = db.Column(db.String(50), nullable=False)  # text, textarea, number, decimal, email, mobile, date, time, datetime, dropdown, multiselect, radio, checkbox, yes_no, rating, file, signature, address, section_header, hidden
    placeholder = db.Column(db.String(255), nullable=True)
    is_required = db.Column(db.Boolean, default=False)
    default_value = db.Column(db.Text, nullable=True)
    min_value = db.Column(db.String(50), nullable=True)
    max_value = db.Column(db.String(50), nullable=True)
    conditional_visibility = db.Column(db.Text, nullable=True)  # JSON string
    display_order = db.Column(db.Integer, default=0)

    # Relationships
    options = db.relationship('SurveyFieldOption', backref='field', lazy=True, cascade="all, delete-orphan", order_by="SurveyFieldOption.display_order")
    details = db.relationship('SurveyResponseDetail', backref='field', lazy=True, cascade="all, delete-orphan")

    def __repr__(self):
        return f"<SurveyField {self.label} ({self.field_type})>"


class SurveyFieldOption(AbstractBaseModel):
    __tablename__ = 'survey_field_options'
    
    id = db.Column(db.Integer, primary_key=True)
    field_id = db.Column(db.Integer, db.ForeignKey('survey_fields.id', ondelete='CASCADE'), nullable=False, index=True)
    option_value = db.Column(db.String(255), nullable=False)
    display_order = db.Column(db.Integer, default=0)

    def __repr__(self):
        return f"<SurveyFieldOption {self.option_value}>"


class SurveyResponse(AbstractBaseModel):
    __tablename__ = 'survey_responses'
    
    id = db.Column(db.Integer, primary_key=True)
    survey_id = db.Column(db.Integer, db.ForeignKey('surveys.id', ondelete='CASCADE'), nullable=False, index=True)
    submission_date = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))
    ip_address = db.Column(db.String(45), nullable=True)
    browser = db.Column(db.String(100), nullable=True)
    device = db.Column(db.String(100), nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)

    # Relationships
    details = db.relationship('SurveyResponseDetail', backref='response', lazy=True, cascade="all, delete-orphan")

    def __repr__(self):
        return f"<SurveyResponse {self.id} for Survey: {self.survey_id}>"


class SurveyResponseDetail(AbstractBaseModel):
    __tablename__ = 'survey_response_details'
    
    id = db.Column(db.Integer, primary_key=True)
    response_id = db.Column(db.Integer, db.ForeignKey('survey_responses.id', ondelete='CASCADE'), nullable=False, index=True)
    field_id = db.Column(db.Integer, db.ForeignKey('survey_fields.id', ondelete='CASCADE'), nullable=False, index=True)
    value = db.Column(db.Text, nullable=True)

    def __repr__(self):
        return f"<SurveyResponseDetail Field: {self.field_id} Value: {self.value[:30] if self.value else ''}>"


class UserAttendance(AbstractBaseModel):
    __tablename__ = 'user_attendances'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=True, index=True)
    
    date = db.Column(db.Date, nullable=False, index=True)
    check_in_time = db.Column(db.DateTime, nullable=False)
    check_in_lat = db.Column(db.Float, nullable=True)
    check_in_lng = db.Column(db.Float, nullable=True)
    check_in_accuracy = db.Column(db.Float, nullable=True)
    check_in_ip = db.Column(db.String(45), nullable=True)
    check_in_device = db.Column(db.String(255), nullable=True)
    
    check_out_time = db.Column(db.DateTime, nullable=True)
    check_out_lat = db.Column(db.Float, nullable=True)
    check_out_lng = db.Column(db.Float, nullable=True)
    check_out_accuracy = db.Column(db.Float, nullable=True)
    
    working_duration_mins = db.Column(db.Integer, nullable=True)
    status = db.Column(db.String(30), default='Present')  # Present, Absent, Half Day, etc.
    edit_remark = db.Column(db.Text, nullable=True)
    edited_by_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))
    
    # Relationships
    user = db.relationship('User', foreign_keys=[user_id], backref=db.backref('attendance_logs', lazy=True, cascade='all, delete-orphan'))
    edited_by = db.relationship('User', foreign_keys=[edited_by_id])
    tenant = db.relationship('Tenant', backref=db.backref('user_attendances', lazy=True, cascade='all, delete-orphan'))

    def __repr__(self):
        return f"<UserAttendance User: {self.user_id} Date: {self.date}>"


# ==============================================================================
# UNIVERSAL PAYMENT GATEWAY MODELS
# ==============================================================================

class PaymentGatewayConfig(AbstractBaseModel):
    __tablename__ = 'payment_gateway_configs'
    __table_args__ = (db.UniqueConstraint('gateway_name', 'tenant_id', name='uq_payment_gw_name_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    gateway_name = db.Column(db.String(50), nullable=False)  # Razorpay, Stripe, Cashfree, Paytm, Manual_UPI
    merchant_id = db.Column(db.String(100), nullable=True)
    api_key = db.Column(db.String(255), nullable=True)
    api_secret = db.Column(db.String(255), nullable=True)
    webhook_secret = db.Column(db.String(255), nullable=True)
    currency = db.Column(db.String(10), default='INR')
    enabled_methods = db.Column(db.Text, default='UPI,Cards,NetBanking,Wallets,EMI')
    is_test_mode = db.Column(db.Boolean, default=True)
    status = db.Column(db.String(20), default='Active')  # Active, Inactive

    def get_enabled_methods_list(self):
        if not self.enabled_methods:
            return ['UPI', 'Cards', 'NetBanking', 'Wallets', 'EMI']
        try:
            return [m.strip() for m in self.enabled_methods.split(',') if m.strip()]
        except Exception:
            return ['UPI', 'Cards', 'NetBanking', 'Wallets', 'EMI']

    def get_masked_api_secret(self):
        if not self.api_secret:
            return ""
        if len(self.api_secret) <= 8:
            return "••••••••"
        return f"••••••••{self.api_secret[-4:]}"

    def get_masked_webhook_secret(self):
        if not self.webhook_secret:
            return ""
        if len(self.webhook_secret) <= 8:
            return "••••••••"
        return f"••••••••{self.webhook_secret[-4:]}"

    def get_webhook_url(self, host_url):
        gw_slug = (self.gateway_name or '').lower().replace(' ', '_')
        base = host_url.rstrip('/')
        return f"{base}/payments/webhook/{gw_slug}"

    def __repr__(self):
        return f"<PaymentGatewayConfig {self.gateway_name} Status: {self.status}>"


class PaymentTransaction(AbstractBaseModel):
    __tablename__ = 'payment_transactions'

    id = db.Column(db.Integer, primary_key=True)
    transaction_ref = db.Column(db.String(64), unique=True, nullable=False, index=True)
    module_name = db.Column(db.String(50), nullable=False, index=True)  # Theater Booking, Facility Hub, Maintenance, Parking, Membership
    reference_id = db.Column(db.String(100), nullable=False, index=True)  # Booking ID or Entity Reference
    gateway_name = db.Column(db.String(50), default='Manual_UPI')
    gateway_order_id = db.Column(db.String(100), nullable=True, index=True)
    gateway_payment_id = db.Column(db.String(100), nullable=True, index=True)
    gateway_signature = db.Column(db.String(255), nullable=True)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    currency = db.Column(db.String(10), default='INR')
    tax_amount = db.Column(db.Numeric(10, 2), default=0.0)
    convenience_fee = db.Column(db.Numeric(10, 2), default=0.0)
    payment_method = db.Column(db.String(50), default='UPI')  # UPI, Card, NetBanking, Wallet, Cash, Mock
    status = db.Column(db.String(30), default='Pending', index=True)  # Pending, Paid, Failed, Refunded, Cancelled
    paid_at = db.Column(db.DateTime, nullable=True)
    webhook_payload = db.Column(db.Text, nullable=True)
    refund_status = db.Column(db.String(30), default='None')  # None, Requested, Processed, Failed
    refund_amount = db.Column(db.Numeric(10, 2), default=0.0)
    refund_reason = db.Column(db.Text, nullable=True)

    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='SET NULL'), nullable=True)

    # Relationships
    user = db.relationship('User', backref=db.backref('payment_transactions', lazy=True))
    resident = db.relationship('Resident', backref=db.backref('payment_transactions', lazy=True))

    def __repr__(self):
        return f"<PaymentTransaction {self.transaction_ref} ({self.module_name}) Status: {self.status}>"


# ==============================================================================
# THEATER BOOKING MODULE MODELS
# ==============================================================================

class Theater(AbstractBaseModel):
    __tablename__ = 'theaters'
    __table_args__ = (db.UniqueConstraint('name', 'tenant_id', name='uq_theater_name_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, index=True)
    location = db.Column(db.String(255), nullable=True)  # Clubhouse Wing B, Main Auditorium, etc.
    contact_number = db.Column(db.String(20), nullable=True)
    description = db.Column(db.Text, nullable=True)
    total_screens = db.Column(db.Integer, default=1)
    status = db.Column(db.String(20), default='Active')  # Active, Inactive, Maintenance

    screens = db.relationship('TheaterScreen', backref='theater', cascade='all, delete-orphan', lazy=True)
    schedules = db.relationship('ShowSchedule', backref='theater', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<Theater {self.name}>"


class TheaterScreen(AbstractBaseModel):
    __tablename__ = 'theater_screens'
    __table_args__ = (db.UniqueConstraint('theater_id', 'screen_number', 'tenant_id', name='uq_screen_num_theater_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    theater_id = db.Column(db.Integer, db.ForeignKey('theaters.id', ondelete='CASCADE'), nullable=False, index=True)
    screen_name = db.Column(db.String(80), nullable=False)  # Screen 1, Audi 2, Gold Screen
    screen_number = db.Column(db.Integer, nullable=False)
    total_seats = db.Column(db.Integer, default=0)
    row_count = db.Column(db.Integer, default=8)
    column_count = db.Column(db.Integer, default=10)
    screen_type = db.Column(db.String(30), default='2D')  # 2D, 3D, IMAX, Dolby Atmos
    status = db.Column(db.String(20), default='Active')  # Active, Inactive, Maintenance

    seats = db.relationship('ScreenSeat', backref='screen', cascade='all, delete-orphan', lazy=True)
    schedules = db.relationship('ShowSchedule', backref='screen', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<TheaterScreen {self.screen_name} (Theater {self.theater_id})>"


class SeatCategory(AbstractBaseModel):
    __tablename__ = 'seat_categories'
    __table_args__ = (db.UniqueConstraint('name', 'tenant_id', name='uq_seat_cat_name_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False)  # Regular, Executive, Premium, Recliner, VIP
    color_code = db.Column(db.String(7), default='#0d6efd')  # Hex code for UI representation
    default_price = db.Column(db.Numeric(10, 2), default=150.0)
    display_order = db.Column(db.Integer, default=0)
    status = db.Column(db.String(20), default='Active')

    def __repr__(self):
        return f"<SeatCategory {self.name} Price: {self.default_price}>"


class ScreenSeat(AbstractBaseModel):
    __tablename__ = 'screen_seats'

    id = db.Column(db.Integer, primary_key=True)
    screen_id = db.Column(db.Integer, db.ForeignKey('theater_screens.id', ondelete='CASCADE'), nullable=False, index=True)
    seat_number = db.Column(db.String(20), nullable=False)  # e.g., A1, A2, B10
    row_label = db.Column(db.String(10), nullable=False)   # e.g., A, B, C
    col_number = db.Column(db.Integer, nullable=False)      # e.g., 1, 2, 3
    category_id = db.Column(db.Integer, db.ForeignKey('seat_categories.id', ondelete='SET NULL'), nullable=True)
    is_blocked = db.Column(db.Boolean, default=False)
    is_accessible = db.Column(db.Boolean, default=False)
    status = db.Column(db.String(20), default='Active')

    category = db.relationship('SeatCategory', backref='seats', lazy=True)

    def __repr__(self):
        return f"<ScreenSeat {self.seat_number} Screen: {self.screen_id}>"


class MovieShow(AbstractBaseModel):
    __tablename__ = 'movie_shows'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    genre = db.Column(db.String(100), default='General')  # Action, Comedy, Drama, Sci-Fi, Animation, etc.
    duration_mins = db.Column(db.Integer, default=120)
    language = db.Column(db.String(50), default='Hindi')
    rating = db.Column(db.String(20), default='U/A 13+')
    poster_url = db.Column(db.String(255), nullable=True)
    banner_url = db.Column(db.String(255), nullable=True)
    trailer_url = db.Column(db.String(255), nullable=True)
    release_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(30), default='Now Showing')  # Upcoming, Now Showing, Ended

    schedules = db.relationship('ShowSchedule', backref='movie', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<MovieShow {self.title}>"


class ShowSchedule(AbstractBaseModel):
    __tablename__ = 'show_schedules'

    id = db.Column(db.Integer, primary_key=True)
    movie_id = db.Column(db.Integer, db.ForeignKey('movie_shows.id', ondelete='CASCADE'), nullable=False, index=True)
    theater_id = db.Column(db.Integer, db.ForeignKey('theaters.id', ondelete='CASCADE'), nullable=False, index=True)
    screen_id = db.Column(db.Integer, db.ForeignKey('theater_screens.id', ondelete='CASCADE'), nullable=False, index=True)
    show_date = db.Column(db.Date, nullable=False, index=True)
    end_date = db.Column(db.Date, nullable=True, index=True)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    base_price_modifier = db.Column(db.Numeric(10, 2), default=0.0)
    status = db.Column(db.String(30), default='Scheduled')  # Scheduled, Housefull, Cancelled, Completed

    def get_end_date(self):
        return self.end_date or self.show_date

    pricings = db.relationship('ShowSeatPricing', backref='schedule', cascade='all, delete-orphan', lazy=True)
    locks = db.relationship('SeatLock', backref='schedule', cascade='all, delete-orphan', lazy=True)
    bookings = db.relationship('TheaterBooking', backref='schedule', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<ShowSchedule Movie: {self.movie_id} Date: {self.show_date} Time: {self.start_time}>"


class ShowSeatPricing(AbstractBaseModel):
    __tablename__ = 'show_seat_pricings'

    id = db.Column(db.Integer, primary_key=True)
    schedule_id = db.Column(db.Integer, db.ForeignKey('show_schedules.id', ondelete='CASCADE'), nullable=False, index=True)
    category_id = db.Column(db.Integer, db.ForeignKey('seat_categories.id', ondelete='CASCADE'), nullable=False, index=True)
    price = db.Column(db.Numeric(10, 2), nullable=False)

    category = db.relationship('SeatCategory')

    def __repr__(self):
        return f"<ShowSeatPricing Schedule: {self.schedule_id} Cat: {self.category_id} Price: {self.price}>"


class SeatLock(AbstractBaseModel):
    __tablename__ = 'seat_locks'

    id = db.Column(db.Integer, primary_key=True)
    schedule_id = db.Column(db.Integer, db.ForeignKey('show_schedules.id', ondelete='CASCADE'), nullable=False, index=True)
    seat_id = db.Column(db.Integer, db.ForeignKey('screen_seats.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='SET NULL'), nullable=True)
    lock_token = db.Column(db.String(100), nullable=False, index=True)
    locked_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None))
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    status = db.Column(db.String(20), default='Active')  # Active, Released, Converted

    seat = db.relationship('ScreenSeat')
    user = db.relationship('User')
    resident = db.relationship('Resident')

    def __repr__(self):
        return f"<SeatLock Seat: {self.seat_id} Token: {self.lock_token} Status: {self.status}>"


class TheaterBooking(AbstractBaseModel):
    __tablename__ = 'theater_bookings'

    id = db.Column(db.Integer, primary_key=True)
    booking_reference = db.Column(db.String(50), unique=True, nullable=False, index=True)
    schedule_id = db.Column(db.Integer, db.ForeignKey('show_schedules.id', ondelete='CASCADE'), nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='CASCADE'), nullable=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    payment_transaction_id = db.Column(db.Integer, db.ForeignKey('payment_transactions.id', ondelete='SET NULL'), nullable=True)

    total_seats_count = db.Column(db.Integer, default=1)
    base_amount = db.Column(db.Numeric(10, 2), nullable=False)
    taxes_amount = db.Column(db.Numeric(10, 2), default=0.0)
    convenience_fee = db.Column(db.Numeric(10, 2), default=0.0)
    total_amount = db.Column(db.Numeric(10, 2), nullable=False)

    payment_status = db.Column(db.String(30), default='Unpaid', index=True)  # Unpaid, Paid, Failed, Refunded
    booking_status = db.Column(db.String(30), default='Confirmed', index=True)  # Confirmed, Cancelled, Expired
    qr_code_token = db.Column(db.String(100), unique=True, nullable=False, index=True)
    qr_code_path = db.Column(db.String(255), nullable=True)

    cancellation_reason = db.Column(db.Text, nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)
    refund_amount = db.Column(db.Numeric(10, 2), default=0.0)
    refund_status = db.Column(db.String(30), default='None')  # None, Requested, Processed, Rejected

    resident = db.relationship('Resident', backref=db.backref('theater_bookings', lazy=True))
    user = db.relationship('User', backref=db.backref('theater_bookings', lazy=True))
    payment_transaction = db.relationship('PaymentTransaction', backref=db.backref('theater_booking', uselist=False, lazy=True))
    items = db.relationship('TheaterBookingItem', backref='booking', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<TheaterBooking {self.booking_reference} Total: {self.total_amount}>"


class TheaterBookingItem(AbstractBaseModel):
    __tablename__ = 'theater_booking_items'

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey('theater_bookings.id', ondelete='CASCADE'), nullable=False, index=True)
    seat_id = db.Column(db.Integer, db.ForeignKey('screen_seats.id', ondelete='CASCADE'), nullable=False)
    seat_number = db.Column(db.String(20), nullable=False)
    category_name = db.Column(db.String(50), nullable=False)
    price = db.Column(db.Numeric(10, 2), nullable=False)

    seat = db.relationship('ScreenSeat')

    def __repr__(self):
        return f"<TheaterBookingItem Booking: {self.booking_id} Seat: {self.seat_number}>"


class TheaterSetting(AbstractBaseModel):
    __tablename__ = 'theater_settings'
    __table_args__ = (db.UniqueConstraint('key', 'tenant_id', name='uq_theater_settings_key_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), nullable=False, index=True)
    value = db.Column(db.Text, nullable=False)

    def __repr__(self):
        return f"<TheaterSetting {self.key} = {self.value[:30]}>"


# ==============================================================================
# BUS MANAGEMENT SYSTEM MODULE MODELS
# ==============================================================================

class BusVendor(AbstractBaseModel):
    __tablename__ = 'bus_vendors'
    __table_args__ = (db.UniqueConstraint('vendor_name', 'tenant_id', name='uq_bus_vendor_name_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    vendor_name = db.Column(db.String(120), nullable=False, index=True)
    contact_person = db.Column(db.String(100), nullable=True)
    phone = db.Column(db.String(20), nullable=True)
    email = db.Column(db.String(120), nullable=True)
    address = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), default='Active')  # Active, Inactive

    buses = db.relationship('Bus', backref='vendor', cascade='all, delete-orphan', lazy=True)

    def __repr__(self):
        return f"<BusVendor {self.vendor_name}>"


class Bus(AbstractBaseModel):
    __tablename__ = 'buses'
    __table_args__ = (db.UniqueConstraint('registration_number', 'tenant_id', name='uq_bus_reg_num_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    bus_number = db.Column(db.String(50), nullable=False, index=True)
    registration_number = db.Column(db.String(50), nullable=False, index=True)
    seating_capacity = db.Column(db.Integer, default=40, nullable=False)
    bus_type = db.Column(db.String(30), default='AC Standard')  # AC Standard, Non-AC Standard, Electric Mini, Shuttle, Deluxe
    vendor_id = db.Column(db.Integer, db.ForeignKey('bus_vendors.id', ondelete='SET NULL'), nullable=True, index=True)
    driver_name = db.Column(db.String(100), nullable=True)
    driver_phone = db.Column(db.String(20), nullable=True)
    status = db.Column(db.String(20), default='Active')  # Active, Inactive, Maintenance

    schedules = db.relationship('BusSchedule', backref='bus', lazy=True)

    def __repr__(self):
        return f"<Bus {self.bus_number} ({self.registration_number})>"


class BusRoute(AbstractBaseModel):
    __tablename__ = 'bus_routes'
    __table_args__ = (db.UniqueConstraint('route_code', 'tenant_id', name='uq_bus_route_code_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    route_code = db.Column(db.String(30), nullable=False, index=True)
    route_name = db.Column(db.String(150), nullable=False, index=True)
    start_point = db.Column(db.String(100), nullable=False)
    end_point = db.Column(db.String(100), nullable=False)
    distance_km = db.Column(db.Numeric(6, 2), default=0.0)
    estimated_duration_mins = db.Column(db.Integer, default=30)
    status = db.Column(db.String(20), default='Active')  # Active, Inactive

    stops = db.relationship('BusStop', backref='route', cascade='all, delete-orphan', lazy=True, order_by='BusStop.stop_sequence.asc()')
    schedules = db.relationship('BusSchedule', backref='route', cascade='all, delete-orphan', lazy=True)
    passes = db.relationship('BusPass', backref='route', lazy=True)

    def __repr__(self):
        return f"<BusRoute {self.route_code}: {self.route_name}>"


class BusStop(AbstractBaseModel):
    __tablename__ = 'bus_stops'

    id = db.Column(db.Integer, primary_key=True)
    route_id = db.Column(db.Integer, db.ForeignKey('bus_routes.id', ondelete='CASCADE'), nullable=False, index=True)
    stop_name = db.Column(db.String(100), nullable=False)
    stop_sequence = db.Column(db.Integer, default=1, nullable=False)
    distance_from_start_km = db.Column(db.Numeric(6, 2), default=0.0)
    fare_from_origin = db.Column(db.Numeric(10, 2), default=20.0, nullable=False)
    status = db.Column(db.String(20), default='Active')

    def __repr__(self):
        return f"<BusStop {self.stop_sequence}. {self.stop_name} (Route: {self.route_id})>"


class BusSchedule(AbstractBaseModel):
    __tablename__ = 'bus_schedules'

    id = db.Column(db.Integer, primary_key=True)
    route_id = db.Column(db.Integer, db.ForeignKey('bus_routes.id', ondelete='CASCADE'), nullable=False, index=True)
    bus_id = db.Column(db.Integer, db.ForeignKey('buses.id', ondelete='SET NULL'), nullable=True, index=True)
    departure_time = db.Column(db.Time, nullable=False)
    arrival_time = db.Column(db.Time, nullable=False)
    operating_days = db.Column(db.String(100), default='Mon,Tue,Wed,Thu,Fri,Sat,Sun')  # CSV of operating days
    status = db.Column(db.String(20), default='Scheduled')  # Scheduled, Cancelled, Completed

    tickets = db.relationship('BusTicket', backref='schedule', lazy=True)

    def get_days_list(self):
        if not self.operating_days:
            return []
        return [d.strip() for d in self.operating_days.split(',') if d.strip()]

    def __repr__(self):
        return f"<BusSchedule Route: {self.route_id} Dep: {self.departure_time}>"


class BusPassPackage(AbstractBaseModel):
    __tablename__ = 'bus_pass_packages'
    __table_args__ = (db.UniqueConstraint('package_name', 'tenant_id', name='uq_bus_pass_pkg_name_tenant'),)

    id = db.Column(db.Integer, primary_key=True)
    package_name = db.Column(db.String(100), nullable=False)
    pass_type = db.Column(db.String(30), default='Monthly')  # Daily, Weekly, Monthly, Quarterly, Custom
    duration_days = db.Column(db.Integer, default=30, nullable=False)
    price = db.Column(db.Numeric(10, 2), nullable=False)
    discount_percent = db.Column(db.Numeric(5, 2), default=0.0)
    description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), default='Active')

    passes = db.relationship('BusPass', backref='package', lazy=True)

    def __repr__(self):
        return f"<BusPassPackage {self.package_name} ({self.pass_type}) ₹{self.price}>"


class BusTicket(AbstractBaseModel):
    __tablename__ = 'bus_tickets'

    id = db.Column(db.Integer, primary_key=True)
    ticket_ref = db.Column(db.String(50), unique=True, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='SET NULL'), nullable=True, index=True)
    schedule_id = db.Column(db.Integer, db.ForeignKey('bus_schedules.id', ondelete='CASCADE'), nullable=False, index=True)
    origin_stop_id = db.Column(db.Integer, db.ForeignKey('bus_stops.id', ondelete='SET NULL'), nullable=True)
    destination_stop_id = db.Column(db.Integer, db.ForeignKey('bus_stops.id', ondelete='SET NULL'), nullable=True)
    payment_transaction_id = db.Column(db.Integer, db.ForeignKey('payment_transactions.id', ondelete='SET NULL'), nullable=True)

    travel_date = db.Column(db.Date, nullable=False, index=True)
    total_passengers = db.Column(db.Integer, default=1, nullable=False)
    base_amount = db.Column(db.Numeric(10, 2), nullable=False)
    taxes_amount = db.Column(db.Numeric(10, 2), default=0.0)
    total_amount = db.Column(db.Numeric(10, 2), nullable=False)

    payment_status = db.Column(db.String(30), default='Unpaid', index=True)  # Unpaid, Paid, Refunded
    booking_status = db.Column(db.String(30), default='Confirmed', index=True)  # Confirmed, Cancelled, Used
    qr_code_token = db.Column(db.String(100), unique=True, nullable=False, index=True)

    is_used = db.Column(db.Boolean, default=False, index=True)
    scanned_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship('User', backref=db.backref('bus_tickets', lazy=True))
    resident = db.relationship('Resident', backref=db.backref('bus_tickets', lazy=True))
    origin_stop = db.relationship('BusStop', foreign_keys=[origin_stop_id])
    destination_stop = db.relationship('BusStop', foreign_keys=[destination_stop_id])
    payment_transaction = db.relationship('PaymentTransaction', backref=db.backref('bus_ticket', uselist=False, lazy=True))

    def __repr__(self):
        return f"<BusTicket {self.ticket_ref} Date: {self.travel_date} Total: ₹{self.total_amount}>"


class BusPass(AbstractBaseModel):
    __tablename__ = 'bus_passes'

    id = db.Column(db.Integer, primary_key=True)
    pass_ref = db.Column(db.String(50), unique=True, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    resident_id = db.Column(db.Integer, db.ForeignKey('residents.id', ondelete='SET NULL'), nullable=True, index=True)
    route_id = db.Column(db.Integer, db.ForeignKey('bus_routes.id', ondelete='SET NULL'), nullable=True, index=True)
    pass_package_id = db.Column(db.Integer, db.ForeignKey('bus_pass_packages.id', ondelete='SET NULL'), nullable=True, index=True)
    payment_transaction_id = db.Column(db.Integer, db.ForeignKey('payment_transactions.id', ondelete='SET NULL'), nullable=True)

    start_date = db.Column(db.Date, nullable=False, index=True)
    end_date = db.Column(db.Date, nullable=False, index=True)
    price = db.Column(db.Numeric(10, 2), nullable=False)
    payment_status = db.Column(db.String(30), default='Unpaid', index=True)  # Unpaid, Paid, Refunded
    status = db.Column(db.String(30), default='Active', index=True)  # Active, Expired, Cancelled
    qr_code_token = db.Column(db.String(100), unique=True, nullable=False, index=True)

    user = db.relationship('User', backref=db.backref('bus_passes', lazy=True))
    resident = db.relationship('Resident', backref=db.backref('bus_passes', lazy=True))
    payment_transaction = db.relationship('PaymentTransaction', backref=db.backref('bus_pass', uselist=False, lazy=True))

    def is_currently_valid(self, check_date=None):
        if not check_date:
            check_date = date.today()
        return self.status == 'Active' and self.payment_status == 'Paid' and (self.start_date <= check_date <= self.end_date)

    def __repr__(self):
        return f"<BusPass {self.pass_ref} {self.start_date} to {self.end_date}>"


class BusScanLog(AbstractBaseModel):
    __tablename__ = 'bus_scan_logs'

    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(20), nullable=False, index=True)  # Ticket, Pass
    entity_reference = db.Column(db.String(50), nullable=False, index=True)
    scanned_by_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    scanned_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC).replace(tzinfo=None), index=True)
    scan_result = db.Column(db.String(30), nullable=False, index=True)  # Valid, Expired, Already Used, Invalid Route, Invalid Date
    remarks = db.Column(db.String(255), nullable=True)

    scanned_by = db.relationship('User')

    def __repr__(self):
        return f"<BusScanLog {self.entity_type} {self.entity_reference}: {self.scan_result}>"


class CacheEntry(db.Model):
    __tablename__ = 'cache_entries'
    
    key = db.Column(db.String(255), primary_key=True)
    value = db.Column(db.Text, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)

    def __init__(self, key, value, expires_at):
        self.key = key
        self.value = value
        self.expires_at = expires_at

    def __repr__(self):
        return f"<CacheEntry {self.key}>"






