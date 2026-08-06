import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

"""Prints the MySQL INSERT query for Super Admin users from the app's database."""
import os, sys
sys.path.append(os.getcwd())
from app import create_app
from app.models import db, User
from sqlalchemy import text, inspect

app = create_app()
with app.app_context():
    print(f"Connected to: {app.config['SQLALCHEMY_DATABASE_URI']}\n")

    users = User.query.execution_options(skip_tenant_filter=True).filter_by(role='Super Admin').all()
    if not users:
        print("No Super Admin user found!")
        sys.exit(1)

    # Get column names from the User model's table
    mapper = inspect(User)
    columns = [c.key for c in mapper.columns]

    for u in users:
        vals = {}
        for c in columns:
            v = getattr(u, c, None)
            if v is None:
                vals[c] = "NULL"
            elif isinstance(v, (int, float)):
                vals[c] = str(v)
            elif isinstance(v, bool):
                vals[c] = "1" if v else "0"
            else:
                vals[c] = "'" + str(v).replace("'", "''") + "'"

        cols_str = ", ".join([f"`{c}`" for c in vals.keys()])
        vals_str = ", ".join(vals.values())
        print(f"INSERT INTO users ({cols_str}) VALUES ({vals_str});\n")
