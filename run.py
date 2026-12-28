import os
import sys

_venv_site = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.venv', 'Lib', 'site-packages')
if sys.prefix == sys.base_prefix and os.path.isdir(_venv_site) and _venv_site not in sys.path:
    sys.path.insert(0, _venv_site)

from app import create_app

app = create_app()

if __name__ == '__main__':
    db_uri = app.config.get('SQLALCHEMY_DATABASE_URI', '')
    if db_uri.startswith('sqlite:'):
        db_name = db_uri.split('/')[-1]
    else:
        # Extract name from MySQL / TiDB URL
        db_name = db_uri.split('/')[-1].split('?')[0]
        
    print(f"\n=============================================")
    print(f" PORTAL CONNECTED WITH DATABASE: {db_name}")
    print(f"=============================================\n")
    
    app.run(debug=True, port=5000)
    # Force reload comment
