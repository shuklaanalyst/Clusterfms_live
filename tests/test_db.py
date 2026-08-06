import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

from app import create_app
from app.models import db, VisitorQRPass, VisitorOTPPass, Resident
from datetime import datetime, UTC
import pytz

app = create_app()
with app.app_context():
    now_utc = datetime.now(UTC).replace(tzinfo=None)
    
    # Resolve to project root and write to diagnostics folder
    import os
    base_dir = os.path.dirname(os.path.abspath(__file__)) if '__file__' in locals() else os.getcwd()
    # If already moved to tests/, the project root is one level up
    project_root = os.path.dirname(base_dir) if os.path.basename(base_dir) == 'tests' else base_dir
    log_file = os.path.join(project_root, 'diagnostics', 'db_out.txt')
    os.makedirs(os.path.dirname(log_file), exist_ok=True)
    
    with open(log_file, 'w') as f:
        f.write(f"DIAGNOSTIC REPORT - CURRENT TIME: {datetime.now()} local, {now_utc} UTC\n\n")
        
        # Check all residents
        f.write("ALL RESIDENTS:\n")
        for r in Resident.query.all():
            f.write(f"Resident ID: {r.id}, Name: {r.name}, Flat: {r.flat.flat_number if r.flat else 'N/A'}\n")
            
        f.write("\nVisitor QR Passes:\n")
        all_qrs = VisitorQRPass.query.all()
        f.write(f"Total QR passes: {len(all_qrs)}\n")
        for p in all_qrs:
            f.write(f"Pass ID: {p.id}\n")
            f.write(f"  Visitor Name: {p.visitor_name}\n")
            f.write(f"  Resident ID: {p.resident_id}\n")
            f.write(f"  Status: {p.status}\n")
            f.write(f"  Visit Date: {p.visit_date}\n")
            f.write(f"  Expiry Time (UTC): {p.expiry_time}\n")
            f.write(f"  Is Pending? {p.status == 'Pending'}\n")
            f.write(f"  Expiry >= now_utc? {p.expiry_time >= now_utc}\n")
            f.write(f"  Filtered out by status? {p.status != 'Pending'}\n")
            f.write(f"  Filtered out by expiry? {p.expiry_time < now_utc}\n")
            f.write("-" * 30 + "\n")
            
    print("Done")
