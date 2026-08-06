import os
import sys
from flask import Flask
import traceback

# Add the project root to the python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Define a top-level Flask app instance so Vercel can statically detect it.
app = Flask(__name__)

try:
    # Use alias to avoid shadowing the 'app' package with the 'app' variable above
    from app import create_app as _create_app
    app = _create_app()
except Exception as e:
    tb_str = traceback.format_exc()
    print("CRITICAL: Failed to import and create Flask app:", file=sys.stderr)
    print(tb_str, file=sys.stderr)
    
    # Register fallback routes on the top-level 'app' instance defined above
    @app.route('/', defaults={'path': ''})
    @app.route('/<path:path>')
    def catch_all(path):
        return f"""
        <html>
            <head>
                <title>Application Startup Error</title>
                <style>
                    body {{ font-family: monospace; padding: 20px; background-color: #1a1a1a; color: #ff6b6b; line-height: 1.5; }}
                    h1 {{ color: #ffffff; border-bottom: 1px solid #ff6b6b; padding-bottom: 10px; }}
                    pre {{ background-color: #2b2b2b; padding: 15px; border-radius: 5px; overflow-x: auto; color: #f8f8f2; }}
                </style>
            </head>
            <body>
                <h1>Application Startup Error (500)</h1>
                <p>The serverless function failed to initialize. Here is the traceback:</p>
                <pre>{tb_str}</pre>
            </body>
        </html>
        """, 500
