from flask import Flask, request, g, session, abort, jsonify, redirect, url_for
from flask_wtf.csrf import CSRFProtect
from flask_login import LoginManager
from flask_bcrypt import Bcrypt
from app.config import Config
import os

# Initialize Flask extensions
csrf = CSRFProtect()
bcrypt = Bcrypt()
login_manager = LoginManager()

class CachedCluster:
    def __init__(self, cluster_obj):
        self.id = cluster_obj.id
        self.name = cluster_obj.name

# In-memory caches (populated on startup, avoid per-request DB hits, partitioned by tenant_id)
from concurrent.futures import ThreadPoolExecutor
import threading
import json
import time as _time
from datetime import datetime, timedelta, UTC

bg_executor = ThreadPoolExecutor(max_workers=4)
_cache_lock = threading.Lock()
_l1_cache = {}
_CLUSTER_CACHE_TTL = 300  # 5 minutes
_tz_cache = {'tz_name': None, 'ts': 0}

def get_cached_val(key, ttl_seconds, generator_fn):
    now = _time.time()
    global _l1_cache
    if '_l1_cache' not in globals():
        _l1_cache = {}
        
    with _cache_lock:
        l1_entry = _l1_cache.get(key)
        if l1_entry and now < l1_entry['expires_at']:
            return l1_entry['value']
            
    from app.models import CacheEntry
    db_entry = None
    try:
        db_entry = CacheEntry.query.filter_by(key=key).first()
    except Exception:
        pass
        
    if db_entry and db_entry.expires_at > datetime.now(UTC).replace(tzinfo=None):
        try:
            val = json.loads(db_entry.value)
            with _cache_lock:
                _l1_cache[key] = {
                    'value': val,
                    'expires_at': now + (db_entry.expires_at - datetime.now(UTC).replace(tzinfo=None)).total_seconds()
                }
            return val
        except Exception:
            pass
            
    val = generator_fn()
    from app.models import db
    try:
        expires_at_dt = datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=ttl_seconds)
        if not db_entry:
            db_entry = CacheEntry(key=key, value=json.dumps(val), expires_at=expires_at_dt)
            db.session.add(db_entry)
        else:
            db_entry.value = json.dumps(val)
            db_entry.expires_at = expires_at_dt
        db.session.commit()
    except Exception:
        db.session.rollback()
        
    with _cache_lock:
        _l1_cache[key] = {
            'value': val,
            'expires_at': now + ttl_seconds
        }
    return val

def clear_rwa_name_cache():
    from app.models import db, CacheEntry
    try:
        CacheEntry.query.filter_by(key="rwa_name").delete()
        db.session.commit()
    except Exception:
        db.session.rollback()
    global _l1_cache
    if '_l1_cache' in globals():
        with _cache_lock:
            _l1_cache.pop("rwa_name", None)

def clear_default_cluster_cache():
    from app.models import db, CacheEntry
    try:
        CacheEntry.query.filter(CacheEntry.key.like("default_cluster:%")).delete(synchronize_session=False)
        db.session.commit()
    except Exception:
        db.session.rollback()
    global _l1_cache
    if '_l1_cache' in globals():
        with _cache_lock:
            keys_to_del = [k for k in _l1_cache.keys() if k.startswith("default_cluster:")]
            for k in keys_to_del:
                _l1_cache.pop(k, None)

class XSessionCookieMiddleware:
    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        if 'HTTP_X_SESSION_COOKIE' in environ:
            val = environ['HTTP_X_SESSION_COOKIE']
            print(f"[WSGI MIDDLEWARE] Found HTTP_X_SESSION_COOKIE: {val}")
            environ['HTTP_COOKIE'] = val
        return self.wsgi_app(environ, start_response)


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    
    app.wsgi_app = XSessionCookieMiddleware(app.wsgi_app)
    
    # Ensure upload folder exists
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    os.makedirs(os.path.join(app.config['UPLOAD_FOLDER'], 'profile_pics'), exist_ok=True)
    
    from app.models import db, User, Resident, ParkingSlot, ParkingTransaction, ParkingSetting, Survey, SurveyField, SurveyFieldOption, SurveyResponse, SurveyResponseDetail
    from flask_cors import CORS
    import re
    CORS(
        app,
        origins=[re.compile(r"https?://.*")],
        supports_credentials=True,
        expose_headers=['X-Session-Cookie', 'Set-Cookie'],
        allow_headers="*"
    )
    db.init_app(app)
    try:
        from flask_migrate import Migrate
        Migrate(app, db)
    except ImportError:
        pass
    
    # Auto-migration check for new users columns
    if os.environ.get('SKIP_STARTUP_MIGRATIONS') != 'True':
        with app.app_context():
            try:
                with db.engine.connect() as conn:
                    try:
                        conn.execute(db.text("ALTER TABLE users ADD COLUMN full_name VARCHAR(100);"))
                        conn.commit()
                    except Exception:
                        pass
                    try:
                        conn.execute(db.text("ALTER TABLE users ADD COLUMN date_of_birth DATE;"))
                        conn.commit()
                    except Exception:
                        pass
                    try:
                        conn.execute(db.text("ALTER TABLE users ADD COLUMN mobile_number VARCHAR(15);"))
                        conn.commit()
                    except Exception:
                        pass
            except Exception as e:
                print(f"Startup migration helper note: {e}")
            
    csrf.init_app(app)
    bcrypt.init_app(app)
 
    @app.after_request
    def expose_session_cookie(response):
        try:
            from flask import session
            if not response.headers.get('Set-Cookie'):
                app.session_interface.save_session(app, session, response)
                
            session_val = None
            set_cookie = response.headers.get('Set-Cookie')
            if set_cookie:
                import re
                match = re.search(r'(session=[^;]+)', set_cookie)
                if match:
                    session_val = match.group(1)
            
            if not session_val:
                try:
                    req_session = request.cookies.get('session')
                    if req_session:
                        session_val = f"session={req_session}"
                except Exception:
                    pass
                    
            if session_val:
                print(f"[BACKEND EXPOSE] Exposing X-Session-Cookie: {session_val}")
                response.headers['X-Session-Cookie'] = session_val
                
                # Robustness fallback for cross-origin web browsers:
                if response.is_json:
                    try:
                        import json
                        data = response.get_json()
                        if isinstance(data, dict):
                            data['session_token'] = session_val
                            response.set_data(json.dumps(data))
                            print(f"[BACKEND EXPOSE] Injected session_token into JSON body successfully")
                    except Exception as json_err:
                        print(f"Error injecting session token to JSON: {json_err}")

                exposed = response.headers.get('Access-Control-Expose-Headers', '')
                headers_to_expose = ['X-Session-Cookie', 'Set-Cookie']
                if exposed:
                    current_exposed = [h.strip() for h in exposed.split(',')]
                    for h in headers_to_expose:
                        if h not in current_exposed:
                            current_exposed.append(h)
                    response.headers['Access-Control-Expose-Headers'] = ', '.join(current_exposed)
                else:
                    response.headers['Access-Control-Expose-Headers'] = ', '.join(headers_to_expose)
        except Exception as e:
            app.logger.error(f"Error in expose_session_cookie: {e}")
        return response
    
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    login_manager.login_message_category = 'info'
    
    @login_manager.unauthorized_handler
    def unauthorized():
        if (request.headers.get('Accept') == 'application/json' or 
            request.headers.get('Content-Type') == 'application/json' or 
            '/api/' in request.path or 
            '/create' in request.path or
            request.path.startswith('/visitors/entry/')):
            return jsonify({'success': False, 'message': 'Authentication required.'}), 401
        return redirect(url_for('auth.login'))
        
    @login_manager.user_loader
    def load_user(user_id):
        from sqlalchemy.orm import joinedload
        return User.query.execution_options(skip_tenant_filter=True).options(
            joinedload(User.resident).joinedload(Resident.cluster),
            joinedload(User.resident).joinedload(Resident.tower),
            joinedload(User.resident).joinedload(Resident.flat),
        ).get(int(user_id))
        
    # Register Modular Blueprints
    from app.routes.auth import auth_bp
    from app.routes.main import main_bp
    from app.routes.masters import masters_bp
    from app.routes.bookings import bookings_bp
    from app.routes.attendance import attendance_bp
    from app.routes.reports import reports_bp
    from app.routes.api import api_bp
    from app.routes.excel import excel_bp
    from app.routes.helpdesk import helpdesk_bp
    from app.routes.communication import communication_bp
    from app.routes.service_requests import service_requests_bp
    from app.routes.directory import directory_bp
    from app.routes.devices import device_bp
    from app.routes.visitor import visitor_bp
    from app.routes.user_accounts import user_accounts_bp
    from app.routes.parking import parking_bp
    
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(masters_bp, url_prefix='/masters')
    app.register_blueprint(bookings_bp, url_prefix='/bookings')
    app.register_blueprint(attendance_bp, url_prefix='/attendance')
    app.register_blueprint(reports_bp, url_prefix='/reports')
    app.register_blueprint(api_bp, url_prefix='/api')
    app.register_blueprint(excel_bp, url_prefix='/excel')
    app.register_blueprint(helpdesk_bp)
    app.register_blueprint(communication_bp)
    app.register_blueprint(service_requests_bp, url_prefix='/service-requests')
    app.register_blueprint(directory_bp, url_prefix='/directory')
    app.register_blueprint(device_bp, url_prefix='/devices')
    app.register_blueprint(visitor_bp, url_prefix='/visitors')
    app.register_blueprint(user_accounts_bp, url_prefix='/masters/users')
    app.register_blueprint(parking_bp, url_prefix='/parking')
    
    from app.routes.survey import survey_bp
    app.register_blueprint(survey_bp, url_prefix='/surveys')
    
    from app.routes.staff_attendance import staff_attendance_bp
    app.register_blueprint(staff_attendance_bp, url_prefix='/staff-attendance')
    
    from app.routes.developer import developer_bp
    app.register_blueprint(developer_bp, url_prefix='/developer')
    
    from app.routes.payments import payments_bp
    app.register_blueprint(payments_bp, url_prefix='/payments')
    
    from app.routes.theater import theater_bp
    app.register_blueprint(theater_bp, url_prefix='/theater')

    from app.routes.bus import bus_bp
    app.register_blueprint(bus_bp, url_prefix='/bus')

    
    @app.before_request
    def resolve_tenant():
        if request.endpoint == 'static' or request.path.startswith('/static/'):
            return
            
        tenant_id = None
        is_dev_path = request.path.startswith('/developer')
        
        # Subdomain resolution disabled - tenant context is derived solely from the logged-in user session
        host_tenant_id = None
        
        # 2. Authenticated user checks
        from flask_login import current_user, logout_user
        from flask import redirect, flash, url_for, abort
        
        if current_user and current_user.is_authenticated:
            is_curr_dev = getattr(current_user, 'role', None) in ('Developer', 'Sub-Developer')
            
            if is_curr_dev:
                # Developer / Sub-Developer session
                if 'impersonate_tenant_id' in session:
                    tenant_id = session['impersonate_tenant_id']
                else:
                    tenant_id = None
                    # Redirect developer to dashboard if they wander off to tenant pages
                    if not is_dev_path:
                        allowed_dev_endpoints = (
                            'auth.login', 'auth.logout', 'static', 
                            'auth.settings', 'auth.login_history', 'auth.login_history_data', 'auth.change_password',
                            'auth.upload_profile_picture', 'auth.delete_profile_picture',
                            'serve_sw', 'serve_manifest', 'serve_offline'
                        )
                        if request.endpoint and request.endpoint not in allowed_dev_endpoints:
                            return redirect(url_for('developer.dashboard'))
            else:
                # Regular tenant user session
                tenant_id = getattr(current_user, 'tenant_id', None)
        else:
            tenant_id = None
            
        # 3. Populate g context
        if tenant_id:
            from app.models import Tenant
            g.tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(tenant_id)
            if not g.tenant:
                # Resolved tenant does not exist in DB
                tenant_id = None
                g.tenant = None
                if current_user and current_user.is_authenticated:
                    logout_user()
            else:
                g.tenant_id = tenant_id
        else:
            g.tenant = None
            g.tenant_id = None
            
        # 4. Expiry / Subscription checks (only for resolved tenant contexts and non-developers)
        if g.tenant and g.tenant_id:
            if g.tenant.status in ('Suspended', 'Inactive', 'Expired'):
                is_dev = current_user and current_user.is_authenticated and getattr(current_user, 'role', None) in ('Developer', 'Sub-Developer')
                if not is_dev and request.endpoint not in ('auth.login', 'auth.logout', 'static'):
                    from flask import render_template_string
                    return render_template_string("""
                    <html>
                    <head><title>Account Suspended</title><link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css"></head>
                    <body class="d-flex align-items-center justify-content-center vh-100 bg-light">
                        <div class="card p-5 text-center shadow-lg" style="max-width: 500px;">
                            <h1 class="text-danger mb-4">Access Restricted</h1>
                            <p class="lead">Your society's FMS portal has been suspended or expired.</p>
                            <p class="text-muted mb-4">Please contact your system administrator or platform support for subscription renewals.</p>
                            {% if current_user.is_authenticated %}
                                <a href="/logout" class="btn btn-outline-secondary">Log Out</a>
                            {% endif %}
                        </div>
                    </body>
                    </html>
                    """), 403

            # --- FEATURE TOGGLE ENFORCEMENT ---
            blueprint_module_map = {
                'visitor': 'visitor_mgmt',
                'bookings': 'facility_hub',
                'parking': 'parking',
                'communication': 'communication',
                'helpdesk': 'communication',
                'attendance': 'operations',
                'devices': 'device_integration',
                'masters': 'master_data',
                'user_accounts': 'master_data',
                'survey': 'communication',
                'theater': 'theater_booking',
                'bus': 'bus_management'
            }
            if request.blueprint in blueprint_module_map:
                module_name = blueprint_module_map[request.blueprint]
                enabled_features = g.tenant.get_features_list()
                if module_name not in enabled_features:
                    is_dev = current_user and current_user.is_authenticated and getattr(current_user, 'role', None) in ('Developer', 'Sub-Developer')
                    if not is_dev:
                        abort(403)
    
    # Fallback routes for PWA assets (essential for local dev and direct Flask hosting)
    # Overwrite default static file handler directly to avoid AssertionError
    original_static = app.view_functions['static']
    def serve_static(filename):
        try:
            file_path = os.path.join(app.root_path, 'static', filename)
            abs_path = os.path.abspath(file_path)
            abs_static_folder = os.path.abspath(os.path.join(app.root_path, 'static'))
            if not abs_path.lower().startswith(abs_static_folder.lower()):
                abort(403)
                
            with open(abs_path, 'rb') as f:
                content = f.read()
                
            from flask import make_response
            response = make_response(content)
            
            ext = os.path.splitext(filename)[1].lower()
            mime_types = {
                '.css': 'text/css; charset=utf-8',
                '.js': 'application/javascript; charset=utf-8',
                '.json': 'application/json',
                '.png': 'image/png',
                '.jpg': 'image/jpeg',
                '.jpeg': 'image/jpeg',
                '.gif': 'image/gif',
                '.svg': 'image/svg+xml',
                '.webp': 'image/webp',
                '.ico': 'image/x-icon',
                '.woff': 'font/woff',
                '.woff2': 'font/woff2',
                '.ttf': 'font/ttf',
                '.otf': 'font/otf',
                '.txt': 'text/plain; charset=utf-8'
            }
            response.headers['Content-Type'] = mime_types.get(ext, 'application/octet-stream')
            response.headers['Cache-Control'] = 'public, max-age=31536000'
            return response
        except Exception as e:
            app.logger.error(f"Error serving static file {filename} directly: {e}")
            return original_static(filename=filename)
            
    app.view_functions['static'] = serve_static

    def read_static_file_safe(filename, extra_headers=None):
        try:
            file_path = os.path.join(app.root_path, 'static', filename)
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            from flask import make_response
            response = make_response(content)
            if filename.endswith('.html'):
                response.headers['Content-Type'] = 'text/html; charset=utf-8'
            elif filename.endswith('.js'):
                response.headers['Content-Type'] = 'application/javascript; charset=utf-8'
            elif filename.endswith('.json'):
                response.headers['Content-Type'] = 'application/json; charset=utf-8'
            response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            if extra_headers:
                for k, v in extra_headers.items():
                    response.headers[k] = v
            return response
        except Exception as read_err:
            app.logger.error(f"Error reading static file {filename} directly: {read_err}")
            response = app.send_static_file(filename)
            response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            if extra_headers:
                for k, v in extra_headers.items():
                    response.headers[k] = v
            return response

    @app.route('/sw.js')
    def serve_sw():
        return read_static_file_safe('sw.js', {'Service-Worker-Allowed': '/'})

    @app.route('/manifest.json')
    def serve_manifest():
        return read_static_file_safe('manifest.json')

    @app.route('/offline.html')
    def serve_offline():
        return read_static_file_safe('offline.html')

    from sqlalchemy.exc import OperationalError

    @app.errorhandler(403)
    def handle_403(e):
        if (request.headers.get('Accept') == 'application/json' or
                request.headers.get('Content-Type', '').startswith('application/json') or
                '/api/' in request.path):
            return jsonify({'success': False, 'message': 'Access denied. You do not have permission to perform this action.'}), 403
        return str(e), 403

    @app.errorhandler(OperationalError)

    def handle_db_error(e):
        from flask import jsonify, render_template_string
        app.logger.error(f"Database connection error: {e}")
        
        # Check if JSON response is expected
        if request.path.startswith('/api/') or request.headers.get('X-Requested-With') == 'XMLHttpRequest' or (request.accept_mimetypes.accept_json and not request.accept_mimetypes.accept_html):
            return jsonify({
                'success': False,
                'error': "We couldn't connect to Cluster FMS. Either your internet connection is unavailable or the server is not running."
            }), 503
            
        try:
            response = read_static_file_safe('offline.html')
            return response, 503
        except Exception:
            return render_template_string("""
                <!DOCTYPE html>
                <html>
                <head>
                    <title>Connection Error</title>
                    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
                </head>
                <body class="bg-light d-flex align-items-center justify-content-center vh-100">
                    <div class="text-center p-5 bg-white rounded shadow-sm" style="max-width: 500px;">
                        <h3 class="text-danger mb-3">Connection Error</h3>
                        <p class="text-muted">We couldn't connect to Cluster FMS. Either your internet connection is unavailable or the server is not running.</p>
                    </div>
                </body>
                </html>
            """), 503
    
    @app.errorhandler(403)
    def forbidden_error(error):
        from flask import jsonify, render_template_string
        # Check if JSON response is expected
        if request.path.startswith('/api/') or request.headers.get('X-Requested-With') == 'XMLHttpRequest' or (request.accept_mimetypes.accept_json and not request.accept_mimetypes.accept_html):
            return jsonify({
                'success': False,
                'error': "Access denied: You do not have permission to access this resource."
            }), 403
            
        return render_template_string("""
            <!DOCTYPE html>
            <html>
            <head>
                <title>Access Restricted</title>
                <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
            </head>
            <body class="bg-light d-flex align-items-center justify-content-center vh-100">
                <div class="text-center p-5 bg-white rounded shadow-sm" style="max-width: 500px; border: 1px solid rgba(0,0,0,0.08);">
                    <div class="text-danger fs-1 mb-3">🔒</div>
                    <h3 class="text-danger mb-3 fw-bold">Access Restricted</h3>
                    <p class="text-muted mb-4">You do not have permission to access this resource or feature. Please check your subscription or contact support.</p>
                    <a href="/" class="btn btn-primary px-4" style="border-radius: 8px;">Back to Dashboard</a>
                </div>
            </body>
            </html>
        """), 403

    # Inject active page variable for sidebar active states
    @app.context_processor
    def inject_now():
        import time as _time
        from datetime import datetime, UTC
        from app.models import Cluster
        from app.models import get_current_tenant_id
        tenant_id = get_current_tenant_id() or 0

        # --- Cached default_cluster (refreshes every 5 minutes, partitioned by tenant_id) ---
        def load_default_cluster():
            db_obj = None
            if tenant_id:
                db_obj = Cluster.query.filter_by(tenant_id=tenant_id, is_default=True).first()
            if not db_obj:
                db_obj = Cluster.query.filter_by(is_default=True).first()
            if db_obj:
                return {'id': db_obj.id, 'name': db_obj.name}
            return None

        cluster_data = get_cached_val(f"default_cluster:{tenant_id}", 300, load_default_cluster)
        
        class DummyCluster:
            def __init__(self, data):
                self.id = data.get('id')
                self.name = data.get('name')
        cached_cluster = DummyCluster(cluster_data) if cluster_data else None

        # --- Cached rwa_name (refreshes every 5 minutes, partitioned by tenant_id) ---
        def load_rwa_name():
            from app.models import AppSetting
            rwa_row = AppSetting.query.filter_by(key='rwa_name').first()
            return rwa_row.value if rwa_row else ''

        cached_rwa_name = get_cached_val("rwa_name", 300, load_rwa_name)

        unread_count = 0
        try:
            from flask_login import current_user
            if current_user and current_user.is_authenticated:
                from app.models import Notification
                unread_count = Notification.query.filter_by(user_id=current_user.id, is_read=False).filter(Notification.deleted_at == None).count()
        except Exception:
            unread_count = 0

        # Retrieve platform-wide branding settings
        from app.models import AppSetting
        platform_logo = ''
        platform_favicon = ''
        platform_portal_name = 'Cluster FMS'
        platform_login_branding = ''
        try:
            logo_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='platform_logo', tenant_id=None).first()
            if logo_row:
                platform_logo = logo_row.value
            fav_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='platform_favicon', tenant_id=None).first()
            if fav_row:
                platform_favicon = fav_row.value
            portal_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='platform_portal_name', tenant_id=None).first()
            if portal_row:
                platform_portal_name = portal_row.value
            branding_row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='platform_login_branding', tenant_id=None).first()
            if branding_row:
                platform_login_branding = branding_row.value
        except Exception:
            pass

        from app.utils.permissions import has_menu_permission
        from flask import g
        tenant_obj = getattr(g, 'tenant', None)

        return {
            'now': datetime.now(UTC).replace(tzinfo=None),
            'current_year': datetime.now(UTC).year,
            'default_cluster': cached_cluster,
            'unread_notifications_count': unread_count,
            'has_menu_permission': has_menu_permission,
            'rwa_name': tenant_obj.society_name or tenant_obj.name if tenant_obj else cached_rwa_name,
            'tenant': tenant_obj,
            'app_name': tenant_obj.app_name if tenant_obj else platform_portal_name,
            'theme_color': tenant_obj.theme_color if tenant_obj else '#0d6efd',
            'secondary_color': tenant_obj.secondary_color if tenant_obj else '#6c757d',
            'footer_text': tenant_obj.footer if tenant_obj else '',
            'platform_logo': platform_logo,
            'platform_favicon': platform_favicon,
            'platform_portal_name': platform_portal_name,
            'platform_login_branding': platform_login_branding
        }


    # Register global 'localtime' Jinja2 filter using configured system timezone
    def localtime_filter(dt, fmt='%d %b %Y, %I:%M %p'):
        if not dt:
            return ''
        try:
            import pytz
            import time as _t
            global _tz_cache
            now = _t.time()
            if not _tz_cache['tz_name'] or (now - _tz_cache['ts'] > 300):
                from app.models import AppSetting as _AS
                tz_row = _AS.query.filter_by(key='system_timezone').first()
                _tz_cache['tz_name'] = tz_row.value if tz_row else 'Asia/Kolkata'
                _tz_cache['ts'] = now
            tz = pytz.timezone(_tz_cache['tz_name'])
            local_dt = dt.replace(tzinfo=pytz.utc).astimezone(tz)
            return local_dt.strftime(fmt)
        except Exception:
            return dt.strftime(fmt) if dt else ''

    app.jinja_env.filters['localtime'] = localtime_filter
    app.jinja_env.filters['chr'] = chr

    # Create all tables on startup
    try:
        if os.environ.get('SKIP_STARTUP_MIGRATIONS') == 'True':
            raise RuntimeError("Bypass migrations")
        with app.app_context():
            db.create_all()
            
            # Run schema migrations/updates if they do not exist
            from sqlalchemy import text
            for col_query in [
                "ALTER TABLE notices ADD COLUMN attachment_path VARCHAR(255) NULL",
                "ALTER TABLE service_requests ADD COLUMN attachment_path VARCHAR(255) NULL",
                "ALTER TABLE notices MODIFY COLUMN content MEDIUMTEXT",
                "ALTER TABLE users ADD COLUMN employee_id VARCHAR(50) NULL",
                "ALTER TABLE users ADD COLUMN staff_category VARCHAR(100) NULL",
                "ALTER TABLE users ADD COLUMN shifts VARCHAR(255) NULL",
                "ALTER TABLE users ADD COLUMN joining_date DATE NULL",
                "ALTER TABLE users ADD COLUMN exit_date DATE NULL",
                "ALTER TABLE users ADD COLUMN aadhar_attachment VARCHAR(255) NULL",
                "ALTER TABLE users ADD COLUMN department VARCHAR(100) NULL",
                # Theater booking module column migrations
                "ALTER TABLE theater_bookings ADD COLUMN qr_code_path VARCHAR(255) NULL",
                "ALTER TABLE theater_bookings ADD COLUMN cancellation_reason TEXT NULL",
                "ALTER TABLE theater_bookings ADD COLUMN cancelled_at DATETIME NULL",
                "ALTER TABLE theater_bookings ADD COLUMN refund_amount DECIMAL(10,2) DEFAULT 0.0",
                "ALTER TABLE theater_bookings ADD COLUMN refund_status VARCHAR(30) DEFAULT 'None'",
                "ALTER TABLE show_schedules ADD COLUMN end_date DATE NULL",
                # Payment gateway config column migrations
                "ALTER TABLE payment_gateway_configs ADD COLUMN webhook_secret VARCHAR(255) NULL",
                "ALTER TABLE payment_gateway_configs ADD COLUMN is_test_mode BOOLEAN DEFAULT 1",
                # Seat locks table column migrations
                "ALTER TABLE seat_locks ADD COLUMN resident_id INTEGER NULL",
            ]:
                try:
                    db.session.execute(text(col_query))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
            
            # --- START MULTI-TENANT MIGRATION ---
            from sqlalchemy import inspect
            from app.models import Tenant
            
            # Ensure default tenant exists
            try:
                default_tenant = Tenant.query.execution_options(skip_tenant_filter=True).get(1)
                if not default_tenant:
                    default_tenant = Tenant(
                        id=1,
                        name="Default Tenant",
                        society_name="Cluster FMS Society",
                        cluster_name="Alpha Cluster",
                        subdomain="default",
                        app_name="Cluster FMS",
                        status="Active",
                        enabled_features='["visitor_mgmt", "facility_hub", "parking", "communication", "operations", "device_integration", "master_data"]'
                    )
                    db.session.add(default_tenant)
                    db.session.commit()
                    print("Default Tenant (ID=1) created.")
            except Exception as e:
                db.session.rollback()
                print(f"Error initializing default tenant: {e}")

            # Ensure default developer user exists
            try:
                from app.models import User
                from werkzeug.security import generate_password_hash
                dev_user = User.query.execution_options(skip_tenant_filter=True).filter_by(username='developer', tenant_id=None).first()
                if not dev_user:
                    dev_user = User(
                        username='developer',
                        email='clusterfms@gmail.com',
                        password_hash=generate_password_hash('developer123'),
                        role='Developer',
                        status='Active',
                        tenant_id=None,
                        is_active=True
                    )
                    db.session.add(dev_user)
                    db.session.commit()
                    print("Default Developer user created.")
            except Exception as e:
                db.session.rollback()
                print(f"Error initializing default developer user: {e}")


            # Alter existing tables to add tenant_id and status if missing
            try:
                # Helper function to safely backfill tenant_id row by row to prevent duplicate entry unique constraint violations
                def safe_backfill_tenant_id(table_name, pk_col):
                    try:
                        rows = db.session.execute(db.text(f"SELECT {pk_col} FROM {table_name} WHERE tenant_id IS NULL")).fetchall()
                        for r in rows:
                            pk_val = r[0]
                            try:
                                with db.session.begin_nested():
                                    db.session.execute(
                                        db.text(f"UPDATE {table_name} SET tenant_id = 1 WHERE {pk_col} = :pk_val"),
                                        {"pk_val": pk_val}
                                    )
                                db.session.commit()
                            except Exception:
                                # The savepoint transaction was automatically rolled back.
                                # Clean up the conflicting NULL row.
                                try:
                                    db.session.execute(
                                        db.text(f"DELETE FROM {table_name} WHERE {pk_col} = :pk_val"),
                                        {"pk_val": pk_val}
                                    )
                                    db.session.commit()
                                    print(f"Deduplicated conflicting NULL tenant row in {table_name} ({pk_col}={pk_val})")
                                except Exception as del_err:
                                    db.session.rollback()
                                    print(f"Failed to delete conflicting row in {table_name}: {del_err}")
                    except Exception as backfill_err:
                        print(f"Failed safe backfill query for {table_name}: {backfill_err}")

                inspector = inspect(db.engine)
                table_names = inspector.get_table_names()
                for table_name in table_names:
                    if table_name == 'tenants':
                        continue
                    
                    columns = [c['name'] for c in inspector.get_columns(table_name)]
                    
                    # Add tenant_id
                    if 'tenant_id' not in columns:
                        try:
                            db.session.execute(db.text(f"ALTER TABLE {table_name} ADD COLUMN tenant_id INTEGER REFERENCES tenants(id) ON DELETE CASCADE"))
                            db.session.commit()
                            print(f"Added tenant_id column to {table_name}")
                        except Exception as ex:
                            db.session.rollback()
                            print(f"Failed to add tenant_id to {table_name}: {ex}")
                            
                    # Add status
                    if 'status' not in columns:
                        try:
                            db.session.execute(db.text(f"ALTER TABLE {table_name} ADD COLUMN status VARCHAR(50) DEFAULT 'Active'"))
                            db.session.commit()
                            print(f"Added status column to {table_name}")
                        except Exception as ex:
                            db.session.rollback()
                            print(f"Failed to add status to {table_name}: {ex}")
                            
                    # Migrate existing records to Default Tenant (ID=1)
                    if 'id' in columns:
                        safe_backfill_tenant_id(table_name, 'id')
                    else:
                        try:
                            db.session.execute(db.text(f"UPDATE {table_name} SET tenant_id = 1 WHERE tenant_id IS NULL"))
                            db.session.commit()
                        except Exception as ex:
                            db.session.rollback()
                            print(f"Failed to backfill tenant_id in {table_name}: {ex}")
            except Exception as e:
                print(f"Error during schema migration: {e}")
            # --- END MULTI-TENANT MIGRATION ---
            try:
                db.session.execute(db.text("ALTER TABLE parking_slots ADD COLUMN ownership_type VARCHAR(30) DEFAULT 'Own'"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE parking_slots ADD COLUMN cluster_id INTEGER REFERENCES clusters(id) ON DELETE SET NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE parking_slots ADD COLUMN monthly_rent FLOAT"))
                db.session.commit()
                print("Added monthly_rent column to parking_slots table.")
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("UPDATE parking_slots SET floor = 'Open' WHERE UPPER(floor) LIKE '%OPEN AREA%' OR UPPER(floor) = 'OPEN PARKING'"))
                db.session.execute(db.text("UPDATE parking_slots SET floor = 'LG' WHERE UPPER(floor) IN ('LOWER GROUND -LG', 'LOWER GROUND-LG', 'LOWER GROUND')"))
                db.session.execute(db.text("UPDATE parking_slots SET floor = 'UG' WHERE UPPER(floor) IN ('UPPER GROUND -UG', 'UPPER GROUND-UG', 'UPPER GROUND')"))
                db.session.execute(db.text("UPDATE parking_slots SET floor = 'P1' WHERE UPPER(floor) IN ('PARKING-P1', 'PARKING P1', 'PARKING FLOOR 1')"))
                
                db.session.execute(db.text("UPDATE parking_slots SET zone = 'Open' WHERE UPPER(zone) LIKE '%OPEN AREA%' OR UPPER(zone) = 'OPEN PARKING'"))
                db.session.execute(db.text("UPDATE parking_slots SET zone = 'LG' WHERE UPPER(zone) IN ('LOWER GROUND -LG', 'LOWER GROUND-LG', 'LOWER GROUND')"))
                db.session.execute(db.text("UPDATE parking_slots SET zone = 'UG' WHERE UPPER(zone) IN ('UPPER GROUND -UG', 'UPPER GROUND-UG', 'UPPER GROUND')"))
                db.session.execute(db.text("UPDATE parking_slots SET zone = 'P1' WHERE UPPER(zone) IN ('PARKING-P1', 'PARKING P1', 'PARKING FLOOR 1')"))
                
                db.session.execute(db.text("UPDATE parking_zones SET floor = 'Open' WHERE UPPER(floor) LIKE '%OPEN AREA%' OR UPPER(floor) = 'OPEN PARKING'"))
                db.session.execute(db.text("UPDATE parking_zones SET floor = 'LG' WHERE UPPER(floor) IN ('LOWER GROUND -LG', 'LOWER GROUND-LG', 'LOWER GROUND')"))
                db.session.execute(db.text("UPDATE parking_zones SET floor = 'UG' WHERE UPPER(floor) IN ('UPPER GROUND -UG', 'UPPER GROUND-UG', 'UPPER GROUND')"))
                db.session.execute(db.text("UPDATE parking_zones SET floor = 'P1' WHERE UPPER(floor) IN ('PARKING-P1', 'PARKING P1', 'PARKING FLOOR 1')"))
                
                db.session.execute(db.text("UPDATE parking_zones SET name = 'Open' WHERE UPPER(name) LIKE '%OPEN AREA%' OR UPPER(name) = 'OPEN PARKING'"))
                db.session.execute(db.text("UPDATE parking_zones SET name = 'LG' WHERE UPPER(name) IN ('LOWER GROUND -LG', 'LOWER GROUND-LG', 'LOWER GROUND')"))
                db.session.execute(db.text("UPDATE parking_zones SET name = 'UG' WHERE UPPER(name) IN ('UPPER GROUND -UG', 'UPPER GROUND-UG', 'UPPER GROUND')"))
                db.session.execute(db.text("UPDATE parking_zones SET name = 'P1' WHERE UPPER(name) IN ('PARKING-P1', 'PARKING P1', 'PARKING FLOOR 1')"))
                db.session.commit()
                print("Synced all existing floor/zone names to standard short codes.")
            except Exception as e:
                db.session.rollback()
                print(f"Failed to sync floor/zone names: {e}")
            try:
                db.session.execute(db.text("ALTER TABLE users ADD COLUMN profile_picture VARCHAR(255) DEFAULT NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE users ADD COLUMN developer_permissions TEXT DEFAULT NULL"))
                db.session.commit()
                print("Added developer_permissions column to users table.")
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("UPDATE users SET role = 'Developer' WHERE LOWER(role) = 'developer'"))
                db.session.execute(db.text("UPDATE users SET role = 'Sub-Developer' WHERE LOWER(role) = 'sub-developer'"))
                db.session.execute(db.text("UPDATE users SET tenant_id = NULL WHERE role IN ('Developer', 'Sub-Developer')"))
                db.session.commit()
                print("Normalized developer roles and cleared tenant_id.")
            except Exception as e:
                db.session.rollback()
                print(f"Failed to normalize developer roles or clear tenant_id: {e}")

            # --- START RESIDENT ENHANCEMENTS MIGRATION ---
            for col_name, col_type in [
                ("owner_name_1", "VARCHAR(100) DEFAULT NULL"),
                ("owner_name_2", "VARCHAR(100) DEFAULT NULL"),
                ("owner_name_3", "VARCHAR(100) DEFAULT NULL"),
                ("possession_date", "VARCHAR(30) DEFAULT NULL"),
                ("agreement_start_date", "VARCHAR(30) DEFAULT NULL"),
                ("agreement_end_date", "VARCHAR(30) DEFAULT NULL"),
                ("vehicle_type", "VARCHAR(50) DEFAULT NULL"),
                ("parking_no", "VARCHAR(50) DEFAULT NULL"),
                ("pet", "VARCHAR(10) DEFAULT NULL"),
                ("lender_name", "VARCHAR(150) DEFAULT NULL"),
                ("lender_address", "TEXT DEFAULT NULL"),
                ("lender_pan_tan", "VARCHAR(30) DEFAULT NULL"),
                ("principal_amount", "REAL DEFAULT NULL"),
                ("tenure", "VARCHAR(30) DEFAULT NULL"),
                ("owner_pan", "VARCHAR(30) DEFAULT NULL")
            ]:
                try:
                    db.session.execute(db.text(f"ALTER TABLE residents ADD COLUMN {col_name} {col_type}"))
                    db.session.commit()
                    print(f"Added column {col_name} to residents table.")
                except Exception:
                    db.session.rollback()
            # --- END RESIDENT ENHANCEMENTS MIGRATION ---

            # --- START FLAT ENHANCEMENTS MIGRATION ---
            for col_name, col_type in [
                 ("owner_name_1", "VARCHAR(100) DEFAULT NULL"),
                 ("owner_name_2", "VARCHAR(100) DEFAULT NULL"),
                 ("owner_name_3", "VARCHAR(100) DEFAULT NULL"),
                 ("possession_date", "VARCHAR(30) DEFAULT NULL"),
                 ("lender_name", "VARCHAR(150) DEFAULT NULL"),
                 ("lender_address", "TEXT DEFAULT NULL"),
                 ("lender_pan_tan", "VARCHAR(30) DEFAULT NULL"),
                 ("principal_amount", "REAL DEFAULT NULL"),
                 ("tenure", "VARCHAR(30) DEFAULT NULL"),
                 ("owner_pan", "VARCHAR(30) DEFAULT NULL")
            ]:
                 try:
                     db.session.execute(db.text(f"ALTER TABLE flats ADD COLUMN {col_name} {col_type}"))
                     db.session.commit()
                     print(f"Added column {col_name} to flats table.")
                 except Exception:
                     db.session.rollback()
            # --- END FLAT ENHANCEMENTS MIGRATION ---

            try:
                db.session.execute(db.text("ALTER TABLE app_settings DROP INDEX ix_app_settings_key"))
                db.session.commit()
                print("Dropped old global unique index ix_app_settings_key.")
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE app_settings ADD UNIQUE INDEX uq_app_settings_key_tenant (`key`, tenant_id)"))
                db.session.commit()
                print("Created composite unique index uq_app_settings_key_tenant.")
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE clusters DROP INDEX ix_clusters_name"))
                db.session.commit()
                print("Dropped old global unique index ix_clusters_name.")
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE clusters ADD UNIQUE INDEX uq_clusters_name_tenant (`name`, tenant_id)"))
                db.session.commit()
                print("Created composite unique index uq_clusters_name_tenant.")
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE facilities DROP INDEX ix_facilities_name"))
                db.session.commit()
                print("Dropped old global unique index ix_facilities_name.")
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE facilities DROP INDEX code"))
                db.session.commit()
                print("Dropped old global unique index code.")
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE facilities ADD UNIQUE INDEX uq_facilities_name_tenant (`name`, tenant_id)"))
                db.session.commit()
                print("Created composite unique index uq_facilities_name_tenant.")
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE facilities ADD UNIQUE INDEX uq_facilities_code_tenant (`code`, tenant_id)"))
                db.session.commit()
                print("Created composite unique index uq_facilities_code_tenant.")
            except Exception:
                db.session.rollback()
            # Modify facilities timing columns to be nullable (for MySQL)
            for col in ['opening_hour', 'closing_hour', 'first_half_start', 'first_half_end', 'second_half_start', 'second_half_end', 'full_day_start', 'full_day_end']:
                try:
                    db.session.execute(db.text(f"ALTER TABLE facilities MODIFY COLUMN {col} TIME NULL"))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE bookings ADD COLUMN document_path VARCHAR(255) DEFAULT NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE visitor_entries ADD COLUMN ring_start_time DATETIME DEFAULT NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE visitor_entries ADD COLUMN ring_end_time DATETIME DEFAULT NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE visitor_entries ADD COLUMN ring_duration INTEGER DEFAULT NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE visitor_entries ADD COLUMN resident_action VARCHAR(50) DEFAULT NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE visitor_entries ADD COLUMN action_timestamp DATETIME DEFAULT NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            
            # --- SaaS Multi-tenant settings / slot unique key migrations ---
            # 1. parking_settings
            try:
                db.session.execute(db.text("ALTER TABLE parking_settings DROP INDEX ix_parking_settings_key"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE parking_settings DROP INDEX key"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE parking_settings ADD CONSTRAINT uq_parking_settings_key_tenant UNIQUE (key, tenant_id)"))
                db.session.commit()
            except Exception:
                db.session.rollback()

            # 2. visitor_settings
            try:
                db.session.execute(db.text("ALTER TABLE visitor_settings DROP INDEX ix_visitor_settings_key"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE visitor_settings DROP INDEX key"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE visitor_settings ADD CONSTRAINT uq_visitor_settings_key_tenant UNIQUE (key, tenant_id)"))
                db.session.commit()
            except Exception:
                db.session.rollback()

            # 3. visitor_blacklists
            try:
                db.session.execute(db.text("ALTER TABLE visitor_blacklists DROP INDEX ix_visitor_blacklists_mobile"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE visitor_blacklists DROP INDEX mobile"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE visitor_blacklists ADD CONSTRAINT uq_visitor_blacklists_mobile_tenant UNIQUE (mobile, tenant_id)"))
                db.session.commit()
            except Exception:
                db.session.rollback()

            # 4. parking_slots
            try:
                db.session.execute(db.text("ALTER TABLE parking_slots DROP INDEX ix_parking_slots_slot_number"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE parking_slots DROP INDEX slot_number"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE parking_slots ADD CONSTRAINT uq_parking_slots_slot_number_tenant UNIQUE (slot_number, tenant_id)"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE tenants ADD COLUMN smtp_fallback_enabled BOOLEAN DEFAULT 1"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            for col_name, col_type in [
                ("smtp_host", "VARCHAR(120)"),
                ("smtp_port", "INTEGER"),
                ("smtp_security", "VARCHAR(20)"),
                ("smtp_username", "VARCHAR(120)"),
                ("smtp_password", "VARCHAR(255)"),
                ("from_name", "VARCHAR(100)"),
                ("from_email", "VARCHAR(120)")
            ]:
                try:
                    db.session.execute(db.text(f"ALTER TABLE email_settings ADD COLUMN {col_name} {col_type}"))
                    db.session.commit()
                except Exception:
                    db.session.rollback()
            try:
                upload_base = app.config.get('UPLOAD_FOLDER')
                if not upload_base:
                    upload_base = os.path.join(app.root_path, 'static', 'uploads')
                bookings_dir = os.path.join(upload_base, 'bookings')
                if not os.path.exists(bookings_dir):
                    os.makedirs(bookings_dir)
            except Exception as e:
                print(f"Error creating bookings upload dir: {e}")

            # 5. devices and device_integrations multi-tenant migrations
            try:
                db.session.execute(db.text("DROP INDEX IF EXISTS ix_devices_serial_no"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("DROP INDEX IF EXISTS uq_devices_serial_no"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("CREATE UNIQUE INDEX IF NOT EXISTS uq_devices_serial_no_tenant ON devices (serial_no, tenant_id)"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("CREATE UNIQUE INDEX IF NOT EXISTS uq_device_integrations_name_tenant ON device_integrations (name, tenant_id)"))
                db.session.commit()
            except Exception:
                db.session.rollback()
            try:
                db.session.execute(db.text("ALTER TABLE device_integrations ADD COLUMN custom_parser_code TEXT DEFAULT NULL"))
                db.session.commit()
            except Exception:
                db.session.rollback()

            # Seed RoleMenuPermissions incrementally for new/missing keys
            try:
                from app.models import RoleMenuPermission
                from app.utils.permissions import MENUS
                
                # Fetch all existing permissions in a single query
                existing_perms = RoleMenuPermission.query.all()
                existing_set = {(p.role, p.menu_key) for p in existing_perms}
                
                new_perms_added = False
                for parent_key, parent_val in MENUS.items():
                    for role, visible in parent_val['defaults'].items():
                        if (role, parent_key) not in existing_set:
                            perm = RoleMenuPermission(role=role, menu_key=parent_key, is_visible=visible)
                            db.session.add(perm)
                            new_perms_added = True
                    if 'children' in parent_val:
                        for child_key, child_val in parent_val['children'].items():
                            for role, visible in child_val['defaults'].items():
                                if (role, child_key) not in existing_set:
                                    perm = RoleMenuPermission(role=role, menu_key=child_key, is_visible=visible)
                                    db.session.add(perm)
                                    new_perms_added = True
                # Force update Security Guard and Staff permissions for staff_attendance_report
                for r in ['Security Guard', 'Staff']:
                    perm = RoleMenuPermission.query.filter_by(role=r, menu_key='staff_attendance_report').first()
                    if perm:
                        if not perm.is_visible:
                            perm.is_visible = True
                            new_perms_added = True
                    else:
                        perm = RoleMenuPermission(role=r, menu_key='staff_attendance_report', is_visible=True)
                        db.session.add(perm)
                        new_perms_added = True

                if new_perms_added:
                    db.session.commit()
                    print("Auto-seeded default role menu permissions.")
            except Exception as e:
                print(f"Error seeding menu permissions: {e}")

            # If permissions are already seeded, assume the database is initialized and skip count/migration lookups
            db_already_initialized = len(existing_perms) > 0
            if not db_already_initialized:
                # Seed default parking settings & slots if empty
                try:
                    from app.models import ParkingSetting, ParkingSlot
                    if ParkingSetting.query.count() == 0:
                        defaults = {
                            'vehicle_limit_per_flat': '2',
                            'visitor_slot_limit': '15',
                            'overnight_parking_allowed': 'Yes',
                            'overnight_charge': '100',
                            'visitor_prefixes': 'V,VIS'
                        }
                        for k, v in defaults.items():
                            s = ParkingSetting(key=k, value=v)
                            db.session.add(s)
                        db.session.commit()
                        
                    if ParkingSlot.query.count() == 0:
                        slots = []
                        # Resident slots
                        for i in range(1, 11):
                            slots.append(ParkingSlot(slot_number=f"P1-R{i:02d}", floor="P1", zone="P1", parking_type="Resident", status="Available", assigned_vehicle_number="MH12AB1234"))
                        for i in range(1, 6):
                            slots.append(ParkingSlot(slot_number=f"LG-R{i:02d}", floor="LG", parking_type="Resident", status="Available", assigned_vehicle_number="MH12AB1234"))
                        # Visitor slots
                        for i in range(1, 6):
                            slots.append(ParkingSlot(slot_number=f"UG-V{i:02d}", floor="UG", parking_type="Visitor", status="Available", assigned_vehicle_number="MH12AB1234"))
                        for i in range(1, 6):
                            slots.append(ParkingSlot(slot_number=f"OPEN-V{i:02d}", floor="Open", parking_type="Visitor", status="Available", assigned_vehicle_number="MH12AB1234"))
                        # EV slots
                        slots.append(ParkingSlot(slot_number="UG-EV01", floor="UG", parking_type="EV", status="Available", assigned_vehicle_number="MH12AB1234"))
                        
                        for s in slots:
                            db.session.add(s)
                        db.session.commit()
                        print("Auto-seeded default parking slots and settings.")

                    # Migration for existing B1 floor slots -> P1 with zone P1
                    b1_slots = ParkingSlot.query.filter((ParkingSlot.floor == 'B1') | (ParkingSlot.slot_number.like('B1-%'))).all()
                    if b1_slots:
                        for s in b1_slots:
                            s.floor = 'P1'
                            s.zone = 'P1'
                            if s.slot_number.startswith('B1-'):
                                s.slot_number = s.slot_number.replace('B1-', 'P1-')
                    
                    # Ensure all slots have an assigned_vehicle_number
                    all_s = ParkingSlot.query.filter(ParkingSlot.assigned_vehicle_number == None).all()
                    for s in all_s:
                        s.assigned_vehicle_number = "MH12AB1234"
                        
                    db.session.commit()
                    print("Migrated existing slots and ensured assigned vehicle numbers.")
                    
                    try:
                        from app.models import Cluster, Tower, Flat, Tenant
                        
                        # 1. Backfill missing tenant_id on Towers from their parent Cluster
                        towers_to_repair = Tower.query.execution_options(skip_tenant_filter=True).filter(Tower.tenant_id.is_(None)).all()
                        for tw in towers_to_repair:
                            if tw.cluster and tw.cluster.tenant_id:
                                tw.tenant_id = tw.cluster.tenant_id
                                
                        # 2. Backfill missing tenant_id on Flats from their parent Cluster
                        flats_to_repair = Flat.query.execution_options(skip_tenant_filter=True).filter(Flat.tenant_id.is_(None)).all()
                        for fl in flats_to_repair:
                            if fl.cluster and fl.cluster.tenant_id:
                                fl.tenant_id = fl.cluster.tenant_id
                                
                        # 3. Ensure is_active is set to True for all Clusters, Towers, and Flats
                        db.session.query(Cluster).execution_options(skip_tenant_filter=True).filter((Cluster.is_active == False) | (Cluster.is_active.is_(None))).update({Cluster.is_active: True}, synchronize_session=False)
                        db.session.query(Tower).execution_options(skip_tenant_filter=True).filter((Tower.is_active == False) | (Tower.is_active.is_(None))).update({Tower.is_active: True}, synchronize_session=False)
                        db.session.query(Flat).execution_options(skip_tenant_filter=True).filter((Flat.is_active == False) | (Flat.is_active.is_(None))).update({Flat.is_active: True}, synchronize_session=False)
                        
                        db.session.commit()
                        print("Startup Repair: Backfilled missing tenant_id and set is_active=True on SaaS models.")
                    except Exception as repair_err:
                        db.session.rollback()
                        print(f"SaaS data repair error: {repair_err}")
                except Exception as e:
                    print(f"Error seeding/migrating parking data: {e}")

                try:
                    from werkzeug.security import generate_password_hash
                    # Always ensure a Developer user exists for this platform
                    try:
                        # Clean up and delete any Developer account in tenant databases
                        bad_dev_users = User.query.execution_options(skip_tenant_filter=True).filter(
                            (User.tenant_id.isnot(None)) & 
                            ((User.username.ilike('developer')) | (User.role.in_(['Developer', 'Sub-Developer'])))
                        ).all()
                        if bad_dev_users:
                            from app.models import AuditLog
                            bad_ids = [u.id for u in bad_dev_users]
                            AuditLog.query.execution_options(skip_tenant_filter=True).filter(AuditLog.user_id.in_(bad_ids)).delete(synchronize_session=False)
                            for bad_u in bad_dev_users:
                                if bad_u.resident:
                                    db.session.delete(bad_u.resident)
                                db.session.delete(bad_u)
                            db.session.commit()
                            print(f"Startup clean: Removed {len(bad_dev_users)} Developer users from tenant databases.")

                        # Query by username or email to prevent IntegrityError / Duplicate Entry issues
                        dev_user = User.query.execution_options(skip_tenant_filter=True).filter(
                            (User.username == 'developer') | (User.email == 'clusterfms@gmail.com')
                        ).first()
                        if not dev_user:
                            dev_user = User(
                                username='developer',
                                email='clusterfms@gmail.com',
                                password_hash=generate_password_hash('developer123'),
                                role='Developer',
                                status='Active'
                            )
                            dev_user.tenant_id = None  # Explicitly set after init to bypass before_insert
                            db.session.add(dev_user)
                            db.session.commit()
                            print("Platform Developer account ('developer' / 'developer123') created.")
                        else:
                            # Ensure the developer credentials, role, and tenant boundaries are correct
                            if dev_user.role != 'Developer' or dev_user.tenant_id is not None or dev_user.username != 'developer' or dev_user.email != 'clusterfms@gmail.com':
                                dev_user.role = 'Developer'
                                dev_user.tenant_id = None
                                dev_user.username = 'developer'
                                dev_user.email = 'clusterfms@gmail.com'
                                dev_user.password_hash = generate_password_hash('developer123')
                                db.session.commit()
                                print(f"Corrected Developer user credentials, role, and tenant_id (ID={dev_user.id}).")
                            else:
                                print(f"Developer user already exists and is configured correctly (ID={dev_user.id}).")
                    except Exception as dev_err:
                        db.session.rollback()
                        print(f"Error creating developer user: {dev_err}")
                        
                    pass
                        
                    if User.query.execution_options(skip_tenant_filter=True).count() <= 1:
                        users = [
                            User(username='admin', email='superadmin@smartcity.com', password_hash=generate_password_hash('Welcome@1'), role='SUPER ADMIN', status='Active', tenant_id=1),
                            User(username='Society Admin', email='societyadmin@smartcity.com', password_hash=generate_password_hash('society123'), role='admin', status='Active', tenant_id=1),
                            User(username='society', email='society@smartcity.com', password_hash=generate_password_hash('society123'), role='admin', status='Active', tenant_id=1),
                            User(username='9876543210', email='amit.kumar@gmail.com', password_hash=generate_password_hash('9876543210'), role='users', status='Active', tenant_id=1),
                            User(username='guard', email='guard@smartcity.com', password_hash=generate_password_hash('guard123'), role='Security Guard', status='Active', tenant_id=1)
                        ]
                        for u in users:
                            db.session.add(u)
                        db.session.commit()
                        print("Database was empty. Auto-seeded default users.")
                except Exception as e:
                    print(f"Error during auto-seeding users: {e}")
                    
            # Sync occupancy status for all existing flats dynamically on startup
            try:
                from app.models import Flat, Resident
                flats = Flat.query.execution_options(skip_tenant_filter=True).all()
                for flat in flats:
                    latest_active_resident = Resident.query.execution_options(skip_tenant_filter=True)\
                                                           .filter_by(flat_id=flat.id, status='Active')\
                                                           .order_by(Resident.id.desc()).first()
                    if latest_active_resident:
                        if latest_active_resident.type in ('Owner', 'Tenant'):
                            flat.status = latest_active_resident.type
                        else:
                            flat.status = 'Occupied'
                    else:
                        flat.status = 'Vacant'
                db.session.commit()
                print("Startup: Synced occupancy status for all existing flats.")
            except Exception as sync_err:
                db.session.rollback()
                print(f"Error syncing flat occupancy status on startup: {sync_err}")
    except RuntimeError as re_err:
        if str(re_err) == "Bypass migrations":
            print("Database initialization and migrations bypassed via environment.")
        else:
            print(f"Database initialization failed: {re_err}")
    except Exception as e:
        print(f"Database initialization failed: {e}")

    @app.before_request
    def generate_pdf_guide_on_first_request():
        if getattr(app, '_pdf_generated', False):
            return
        app._pdf_generated = True
        
        import os
        import sys
        pdf_path = os.path.join(app.root_path, "static", "docs", "Custom_API_Profiles_User_Guide.pdf")
        if not os.path.exists(pdf_path):
            try:
                os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
                sys_path_root = os.path.dirname(app.root_path)
                if sys_path_root not in sys.path:
                    sys.path.append(sys_path_root)
                from generate_pdf_guide import build_pdf
                build_pdf(pdf_path)
                app.logger.info("PDF Connection Guide successfully compiled on startup/first request.")
            except Exception as e:
                app.logger.error(f"Failed to generate user guide PDF dynamically: {e}")

    return app
