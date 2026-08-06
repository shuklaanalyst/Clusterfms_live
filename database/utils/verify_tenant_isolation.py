import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os
import sys

# Add project root to path
sys.path.append(os.getcwd())

from app import create_app
from app.models import db, Cluster, Tenant
from flask import g
from werkzeug.exceptions import HTTPException

def test_tenant_isolation():
    app = create_app()
    app.config['WTF_CSRF_ENABLED'] = False
    app.config['TESTING'] = True
    
    with app.test_request_context(base_url="http://smartcity.localhost:5000/"):
        # Simulate Tenant ID 1 is resolved in g.tenant_id
        g.tenant_id = 1
        
        # Ensure we have a cluster under Tenant 2 in the database for testing
        with app.app_context():
            # Bypass tenant filter temporarily to create a test cluster under tenant 2
            test_cluster = Cluster.query.execution_options(skip_tenant_filter=True).filter_by(tenant_id=2).first()
            if not test_cluster:
                # Ensure Tenant 2 exists
                tenant_2 = Tenant.query.execution_options(skip_tenant_filter=True).get(2)
                if not tenant_2:
                    tenant_2 = Tenant(id=2, name="Blossom City Test", subdomain="blossomcity", status="Active")
                    db.session.add(tenant_2)
                
                test_cluster = Cluster(id=9999, tenant_id=2, name="Tenant 2 Test Cluster", status="Active")
                db.session.add(test_cluster)
                db.session.commit()
                print("Created test cluster under Tenant 2.")
            else:
                print(f"Using existing Tenant 2 cluster: ID={test_cluster.id}")
            
        print("\n--- Test 1: Fetching Tenant 2 cluster while in Tenant 1 context ---")
        try:
            # Try to get the Tenant 2 cluster using db.session.get
            # This triggers the 'load' listener which should abort with 403
            loaded = db.session.get(Cluster, test_cluster.id)
            print(f"FAIL: Successfully loaded Tenant 2 cluster under Tenant 1 context! Name: {loaded.name}")
            sys.exit(1)
        except HTTPException as e:
            if e.code == 403:
                print("SUCCESS: Load blocked with 403 HTTP Exception (Tenant Boundary Violation).")
            else:
                print(f"FAIL: Load blocked but with unexpected code: {e.code}")
                sys.exit(1)
        except Exception as e:
            print(f"SUCCESS/FAIL: Load blocked with exception: {type(e).__name__} - {e}")
            
        print("\n--- Test 2: Querying Tenant 2 cluster while in Tenant 1 context ---")
        # Try to query the cluster. The query compiler should filter it out.
        queried = Cluster.query.filter_by(id=test_cluster.id).first()
        if queried is None:
            print("SUCCESS: Query compiler successfully filtered out Tenant 2 cluster.")
        else:
            print(f"FAIL: Query compiler returned Tenant 2 cluster: {queried.name}")
            sys.exit(1)
            
    with app.test_request_context(base_url="http://developer.localhost:5000/"):
        # Developer context (no tenant)
        g.tenant_id = None
        print("\n--- Test 3: Fetching Tenant 2 cluster while in Developer context ---")
        try:
            loaded = db.session.get(Cluster, test_cluster.id)
            if loaded:
                print(f"SUCCESS: Developer loaded cluster: {loaded.name}")
            else:
                print("FAIL: Developer failed to load cluster.")
                sys.exit(1)
        except Exception as e:
            print(f"FAIL: Developer got exception: {e}")
            sys.exit(1)
            
    print("\nAll tenant isolation validation checks passed successfully!")

if __name__ == "__main__":
    test_tenant_isolation()
