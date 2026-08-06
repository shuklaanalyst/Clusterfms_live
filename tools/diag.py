import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os
import sys

# Ensure project root is in the path
sys.path.append(os.getcwd())

from app import create_app
from app.models import db, Tenant, Cluster, Tower, Flat, User

def run_diagnostics():
    app = create_app()
    with app.app_context():
        print(f"DATABASE URI: {app.config.get('SQLALCHEMY_DATABASE_URI')}")
        
        print("\n=== TENANTS ===")
        tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
        for t in tenants:
            print(f"Tenant ID: {t.id}, Name: {t.name}, Subdomain: {t.subdomain}")
            
        print("\n=== CLUSTERS ===")
        clusters = Cluster.query.execution_options(skip_tenant_filter=True).all()
        for c in clusters:
            print(f"Cluster: ID={c.id}, Name='{c.name}', Tenant_ID={c.tenant_id}, status={c.status}, is_active={c.is_active}")
            
        print("\n=== TOWERS ===")
        towers = Tower.query.execution_options(skip_tenant_filter=True).all()
        print(f"Total Towers: {len(towers)}")
        # Print first 10 towers as sample
        for tw in towers[:10]:
            print(f"Tower: ID={tw.id}, Name='{tw.name}', Cluster_ID={tw.cluster_id}, Tenant_ID={tw.tenant_id}, status={tw.status}, is_active={tw.is_active}")
            
        print("\n=== FLATS ===")
        flats = Flat.query.execution_options(skip_tenant_filter=True).all()
        print(f"Total Flats: {len(flats)}")
        # Print first 10 flats as sample
        for fl in flats[:10]:
            print(f"Flat: ID={fl.id}, Number='{fl.flat_number}', Tower_ID={fl.tower_id}, Cluster_ID={fl.cluster_id}, Tenant_ID={fl.tenant_id}, status={fl.status}")

if __name__ == "__main__":
    run_diagnostics()
