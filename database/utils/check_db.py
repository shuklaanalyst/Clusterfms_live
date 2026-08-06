import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os, sys, shutil
sys.path.append(os.getcwd())
from app import create_app
from app.models import db, Cluster, Tower, Flat, Tenant

app = create_app()
with app.app_context():
    # Copy missing profile pic if needed
    src = os.path.join(app.config['UPLOAD_FOLDER'], 'profile_pics', 'profile_1_1782972488.jpg')
    dst = os.path.join(app.config['UPLOAD_FOLDER'], 'profile_pics', 'profile_1_1782989815.jpg')
    if os.path.exists(src):
        shutil.copy(src, dst)
        print(f"Copied {src} to {dst}")
    else:
        print(f"Source file {src} does not exist!")

    print("=== TENANTS IN DB ===")
    tenants = Tenant.query.execution_options(skip_tenant_filter=True).all()
    for t in tenants:
        print(f"Tenant: ID={t.id}, Name={t.name}, Society={t.society_name}, Subdomain={t.subdomain}")
        
    print("\n=== CLUSTERS IN DB ===")
    clusters = Cluster.query.execution_options(skip_tenant_filter=True).all()
    for c in clusters:
        print(f"Cluster: ID={c.id}, Name={c.name}, Tenant_ID={c.tenant_id}, is_active={c.is_active}, status={c.status}")
        
    print("\n=== TOWERS IN DB ===")
    towers = Tower.query.execution_options(skip_tenant_filter=True).all()
    for tw in towers:
        print(f"Tower: ID={tw.id}, Name={tw.name}, Tenant_ID={tw.tenant_id}, is_active={tw.is_active}, status={tw.status}")
        
    print("\n=== FLATS IN DB ===")
    flats = Flat.query.execution_options(skip_tenant_filter=True).all()
    print(f"Total Flats: {len(flats)}")
    if flats:
        for fl in flats[:10]:
            print(f"Flat: ID={fl.id}, Number={fl.flat_number}, Tenant_ID={fl.tenant_id}, is_active={fl.is_active}, status={fl.status}")

    print("\n=== RESIDENTS IN DB ===")
    from app.models import Resident, Cluster, Tower, Flat
    residents = Resident.query.execution_options(skip_tenant_filter=True).all()
    print(f"Total Residents: {len(residents)}")
    for res in residents:
        c = Cluster.query.execution_options(skip_tenant_filter=True).get(res.cluster_id) if res.cluster_id else None
        t = Tower.query.execution_options(skip_tenant_filter=True).get(res.tower_id) if res.tower_id else None
        fl = Flat.query.execution_options(skip_tenant_filter=True).get(res.flat_id) if res.flat_id else None
        
        c_tenant = c.tenant_id if c else None
        t_tenant = t.tenant_id if t else None
        fl_tenant = fl.tenant_id if fl else None
        
        print(f"Resident: ID={res.id}, Name={res.name}, Tenant={res.tenant_id}")
        print(f"  -> Cluster ID={res.cluster_id} (Tenant={c_tenant})")
        print(f"  -> Tower ID={res.tower_id} (Tenant={t_tenant})")
        print(f"  -> Flat ID={res.flat_id} (Tenant={fl_tenant})")
