import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os

# Load .env file if it exists in the project root
def load_dotenv():
    # Resolve one level up (project root) from database/db_config.py
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env_path = os.path.join(base_dir, '.env')
    if os.path.exists(env_path):
        try:
            with open(env_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    if '=' in line:
                        key, val = line.split('=', 1)
                        key = key.strip()
                        val = val.strip().strip('"').strip("'")
                        # Only set if not already in the environment
                        if key not in os.environ:
                            os.environ[key] = val
        except Exception as e:
            print(f"Warning: Failed to load .env file: {e}")

load_dotenv()

# Determine if running locally (on localhost) vs on Vercel/Production
is_local = os.environ.get("VERCEL") is None
DEFAULT_DB_NAME = "testdb" if is_local else "smartcity"

# Try to load credentials from separate local db_credentials file (deprecated fallback)
try:
    from db_credentials import DB_HOST, DB_PORT, DB_USER, DB_PASS, DB_NAME
except ImportError:
    DB_HOST = None
    DB_PORT = None
    DB_USER = None
    DB_PASS = None
    DB_NAME = None

# Prioritize environment variables over db_credentials or defaults
DB_HOST = os.environ.get("DB_HOST", DB_HOST)
DB_PORT_RAW = os.environ.get("DB_PORT", DB_PORT)
DB_PORT = int(DB_PORT_RAW) if DB_PORT_RAW else None
DB_USER = os.environ.get("DB_USER", DB_USER)
DB_PASS = os.environ.get("DB_PASS", DB_PASS)
DB_NAME = os.environ.get("DB_NAME", DB_NAME or DEFAULT_DB_NAME)

# Build MySQL SQLAlchemy Connection URL using the loaded variables if they are present.
if DB_HOST and DB_PORT and DB_USER and DB_PASS and DB_NAME:
    DB_URL = f"mysql+pymysql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
else:
    DB_URL = ""


import certifi

# SSL context config using certifi CA bundle for secure verification
if DB_HOST in ("127.0.0.1", "localhost"):
    DB_SSL_ARGS = {}
else:
    DB_SSL_ARGS = {
        "ssl": {
            "ca": certifi.where()
        }
    }
