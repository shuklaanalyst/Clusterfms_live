import os
import sys

# Ensure project root and database directories are in the path to load db_config
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import socket

# Absolute path to local SQLite DB to prevent CWD-dependent errors
def get_default_sqlite():
    is_vercel = os.environ.get('VERCEL') is not None
    if is_vercel:
        return "sqlite:////tmp/app.db"
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    instance_dir = os.path.join(base_dir, 'instance')
    os.makedirs(instance_dir, exist_ok=True)
    db_path = os.path.join(instance_dir, 'app.db')
    if os.name == 'nt':
        return f"sqlite:///{db_path.replace(os.sep, '/')}"
    else:
        return f"sqlite:////{db_path.lstrip('/')}"

def is_db_reachable(host, port, timeout=2):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False

def extract_host_port(url):
    try:
        if '@' in url:
            netloc = url.split('@')[1].split('/')[0]
            if ':' in netloc:
                host, port = netloc.split(':')
                return host, int(port)
            else:
                return netloc, 3306
    except Exception:
        pass
    return None, None

try:
    from db_config import DB_HOST, DB_PORT, DB_URL, DB_SSL_ARGS, DB_NAME, DEFAULT_DB_NAME
    
    # Bypass reachability check if running in a test context, offline mode, or using an explicit SQLite database URL
    is_testing = 'unittest' in sys.modules or os.environ.get('TESTING') == 'True'
    is_offline = os.environ.get('OFFLINE_MODE') == 'True'
    
    is_vercel = os.environ.get('VERCEL') is not None
    default_sqlite = get_default_sqlite()
    
    env_db_url = os.environ.get('DATABASE_URL')
    if env_db_url and env_db_url.startswith('mysql://'):
        env_db_url = env_db_url.replace('mysql://', 'mysql+pymysql://', 1)
        
    target_url = env_db_url or DB_URL
    explicit_sqlite = target_url.startswith('sqlite:')
    
    if explicit_sqlite or is_testing or is_offline or is_vercel:
        # Avoid remote lookup pings (including on Vercel where socket connections might fail at startup)
        DB_URL = target_url or default_sqlite
        if is_vercel and ("app.db" in DB_URL):
            DB_URL = "sqlite:////tmp/app.db"
        if DB_URL.startswith('sqlite:'):
            DB_SSL_ARGS = {}
    else:
        # Resolve target host/port for reachability check
        host, port = extract_host_port(target_url)
        if not host:
            host, port = DB_HOST, DB_PORT
            
        if not is_db_reachable(host, port, timeout=2):
            print("Database server is unreachable. Falling back to SQLite database.")
            DB_URL = default_sqlite
            DB_SSL_ARGS = {}
        else:
            # Socket reachable. Perform active connection test to guarantee auth and SSL validity.
            from sqlalchemy import create_engine
            try:
                connect_args = {"connect_timeout": 2} if target_url.startswith("mysql") else {}
                if DB_SSL_ARGS and isinstance(DB_SSL_ARGS, dict):
                    connect_args.update(DB_SSL_ARGS)
                engine = create_engine(target_url, connect_args=connect_args)
                with engine.connect() as connection:
                    from sqlalchemy import text
                    connection.execute(text("SELECT 1"))
                DB_URL = target_url
            except Exception as e:
                print(f"Database authentication/connection test failed: {e}. Falling back to SQLite database.")
                DB_URL = default_sqlite
                DB_SSL_ARGS = {}
except (ImportError, NameError):
    # Fallback to local SQLite if db_config is missing for some reason
    is_vercel = os.environ.get('VERCEL') is not None
    default_sqlite = get_default_sqlite()
    
    env_db_url = os.environ.get('DATABASE_URL')
    if env_db_url and env_db_url.startswith('mysql://'):
        env_db_url = env_db_url.replace('mysql://', 'mysql+pymysql://', 1)
        
    DB_URL = env_db_url or default_sqlite
    if is_vercel and ("app.db" in DB_URL):
        DB_URL = "sqlite:////tmp/app.db"
    
    DB_SSL_ARGS = {}
    if not DB_URL.startswith('sqlite:'):
        try:
            import certifi
            DB_SSL_ARGS = {
                "ssl": {
                    "ca": certifi.where()
                }
            }
        except ImportError:
            pass
            
    # Determine default DB name dynamically when config is missing
    is_local = os.environ.get("VERCEL") is None
    DEFAULT_DB_NAME = "testdb" if is_local else "smartcity"
    DB_NAME = os.environ.get("DB_NAME", DEFAULT_DB_NAME)

class Config:
    # Secret Key for session management and CSRF protection
    SECRET_KEY = os.environ.get('SECRET_KEY', 'smart_city_super_secret_key_1294801')
    
    # SQLAlchemy configuration
    SQLALCHEMY_DATABASE_URI = DB_URL
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Database name configuration
    DB_NAME = os.environ.get('DB_NAME', DB_NAME)
    DEFAULT_DB_NAME = DEFAULT_DB_NAME
    
    # Configure DB connection options for production / TiDB connection stability
    # SQLite does not support remote connection options like pool_size, max_overflow, pool_timeout or connect_args ssl settings.
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_recycle': 280,
        'pool_pre_ping': True,
    }
    if not SQLALCHEMY_DATABASE_URI.startswith('sqlite:'):
        connect_arguments = DB_SSL_ARGS.copy()
        connect_arguments.update({
            "init_command": "SET SESSION time_zone='+00:00'"
        })
        SQLALCHEMY_ENGINE_OPTIONS.update({
            'pool_size': 10,           # Increased from default 5 for remote DB
            'max_overflow': 20,        # Allow burst connections
            'pool_timeout': 30,
            'connect_args': connect_arguments
        })
    
    # Session Timeout (20 minutes)
    PERMANENT_SESSION_LIFETIME = 1200

    # Production (Vercel) cookie settings for HTTPS
    if os.environ.get('VERCEL'):
        SESSION_COOKIE_SECURE = True
        SESSION_COOKIE_SAMESITE = 'Lax'
    
    # File upload configurations
    if os.environ.get('VERCEL'):
        UPLOAD_FOLDER = '/tmp/uploads'
    else:
        UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'uploads')
        
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5MB max upload size
    QR_DUPLICATE_WINDOW_MINS = int(os.environ.get('QR_DUPLICATE_WINDOW_MINS', 10))
