from app import create_app
from app.models import db, User, Resident, Cluster, Tower, Flat, Tenant

app = create_app()
with app.app_context():
    print("--- DATABASE INSPECTION ---")
    print(f"Tenants count: {Tenant.query.count()}")
    for t in Tenant.query.all():
        print(f"  Tenant: ID={t.id}, Name={t.name}")
        
    print(f"Users count: {User.query.execution_options(skip_tenant_filter=True).count()}")
    print("Sample Users:")
    for u in User.query.execution_options(skip_tenant_filter=True).limit(5).all():
        print(f"  User: ID={u.id}, Username={u.username}, Role={u.role}, TenantID={u.tenant_id}")
        
    print(f"Residents count: {Resident.query.execution_options(skip_tenant_filter=True).count()}")
    print("Sample Residents:")
    for r in Resident.query.execution_options(skip_tenant_filter=True).limit(5).all():
        print(f"  Resident: ID={r.id}, Name={r.name}, TenantID={r.tenant_id}")
        
    print(f"Clusters count: {Cluster.query.execution_options(skip_tenant_filter=True).count()}")
    print(f"Towers count: {Tower.query.execution_options(skip_tenant_filter=True).count()}")
    print(f"Flats count: {Flat.query.execution_options(skip_tenant_filter=True).count()}")
