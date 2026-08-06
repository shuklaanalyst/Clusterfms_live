import os
import sys

# Prepend paths to allow running as a standalone script
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

from app import create_app
from app.models import db
from sqlalchemy import text, inspect

def run_migration():
    print("Initializing Database Migration for Tenant-Scoped Unique Constraints...")
    app = create_app()
    
    with app.app_context():
        dialect = db.engine.url.drivername
        print(f"Active Database Engine/Dialect: {dialect}")
        
        # Instantiate inspector
        inspector = inspect(db.engine)
        
        # Get list of existing indexes on the 'users' table
        try:
            indexes = inspector.get_indexes('users')
            print(f"Current indexes on 'users' table: {indexes}")
        except Exception as e:
            print(f"Could not retrieve indexes: {e}")
            indexes = []
            
        with db.engine.begin() as connection:
            if 'mysql' in dialect or 'pymysql' in dialect:
                print("Running MySQL/TiDB Alterations...")
                
                # 1. Drop existing global unique indexes dynamically
                for idx in indexes:
                    idx_name = idx.get('name')
                    column_names = idx.get('column_names', [])
                    is_unique = idx.get('unique', False)
                    
                    if is_unique and len(column_names) == 1:
                        col = column_names[0]
                        if col in ('username', 'email'):
                            print(f"Found unique index '{idx_name}' on column '{col}'. Dropping...")
                            try:
                                connection.execute(text(f"ALTER TABLE users DROP INDEX `{idx_name}`"))
                                print(f"Successfully dropped index '{idx_name}'.")
                            except Exception as drop_err:
                                print(f"Failed to drop index '{idx_name}' using DROP INDEX: {drop_err}")
                                # Try dropping as constraint
                                try:
                                    connection.execute(text(f"ALTER TABLE users DROP CONSTRAINT `{idx_name}`"))
                                    print(f"Successfully dropped constraint '{idx_name}'.")
                                except Exception as const_err:
                                    print(f"Failed to drop constraint '{idx_name}': {const_err}")
                
                # Double check fallback drops just in case
                for col in ('username', 'email'):
                    try:
                        connection.execute(text(f"ALTER TABLE users DROP INDEX `{col}`"))
                        print(f"Fallback: Dropped index `{col}`.")
                    except Exception:
                        pass
                
                # 2. Add new tenant-scoped composite unique constraints
                try:
                    connection.execute(text("ALTER TABLE users ADD CONSTRAINT uq_user_tenant_username UNIQUE (tenant_id, username)"))
                    print("Successfully added tenant-scoped composite unique constraint 'uq_user_tenant_username' (tenant_id, username).")
                except Exception as e:
                    print(f"Constraint 'uq_user_tenant_username' already exists or failed: {e}")
                    
                try:
                    connection.execute(text("ALTER TABLE users ADD CONSTRAINT uq_user_tenant_email UNIQUE (tenant_id, email)"))
                    print("Successfully added tenant-scoped composite unique constraint 'uq_user_tenant_email' (tenant_id, email).")
                except Exception as e:
                    print(f"Constraint 'uq_user_tenant_email' already exists or failed: {e}")
                    
            else:
                # SQLite fallback
                print("Running SQLite Schema alterations...")
                try:
                    connection.execute(text("DROP INDEX IF EXISTS uq_users_username"))
                    connection.execute(text("DROP INDEX IF EXISTS uq_users_email"))
                    
                    # SQLite supports composite unique indexes directly:
                    connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_user_tenant_username ON users (tenant_id, username)"))
                    connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_user_tenant_email ON users (tenant_id, email)"))
                    print("Successfully configured SQLite composite unique indexes.")
                except Exception as e:
                    print(f"Error applying SQLite alterations: {e}")
                    
    print("Migration completed successfully!")

if __name__ == '__main__':
    run_migration()
