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
from app.models import db, Cluster, Tower, Flat, Resident, User, Booking, Attendance, ParkingSlot, VisitorEntry

def fix_data():
    app = create_app()
    with app.app_context():
        print("Starting data repair: checking clusters with tenant_id = 2...")
        
        # Find all clusters with tenant_id = 2 whose name is NOT Blossom City's default
        incorrect_clusters = Cluster.query.execution_options(skip_tenant_filter=True).filter(
            Cluster.tenant_id == 2,
            Cluster.name != "BLOSSOM CITY",
            Cluster.name != "Blossom City"
        ).all()
        
        if not incorrect_clusters:
            print("No misaligned clusters found under Tenant 2.")
            return
            
        print(f"Found {len(incorrect_clusters)} misaligned clusters. Repairing associated hierarchies...")
        
        for cluster in incorrect_clusters:
            print(f"\nRepairing Cluster: ID={cluster.id}, Name='{cluster.name}'")
            
            # 1. Update Cluster
            cluster.tenant_id = 1
            
            # 2. Update Towers
            towers = Tower.query.execution_options(skip_tenant_filter=True).filter_by(cluster_id=cluster.id).all()
            for tw in towers:
                tw.tenant_id = 1
                print(f"  -> Fixed Tower: ID={tw.id}, Name='{tw.name}'")
                
            # 3. Update Flats
            flats = Flat.query.execution_options(skip_tenant_filter=True).filter_by(cluster_id=cluster.id).all()
            for fl in flats:
                fl.tenant_id = 1
                
            print(f"  -> Fixed {len(flats)} Flats.")
                
            # 4. Update Residents and their User accounts
            residents = Resident.query.execution_options(skip_tenant_filter=True).filter_by(cluster_id=cluster.id).all()
            user_ids = []
            for r in residents:
                r.tenant_id = 1
                if r.user_id:
                    user_ids.append(r.user_id)
            print(f"  -> Fixed {len(residents)} Residents.")
            
            if user_ids:
                users = User.query.execution_options(skip_tenant_filter=True).filter(User.id.in_(user_ids)).all()
                for u in users:
                    if u.role not in ('Developer', 'Sub-Developer'):
                        u.tenant_id = 1
                print(f"  -> Fixed {len(users)} associated User accounts.")
                
            # 5. Update bookings, attendances, visitor entries, and parking slots
            bookings_count = Booking.query.execution_options(skip_tenant_filter=True).filter_by(cluster_id=cluster.id).update(
                {Booking.tenant_id: 1}, synchronize_session=False
            )
            attendances_count = Attendance.query.execution_options(skip_tenant_filter=True).filter_by(cluster_id=cluster.id).update(
                {Attendance.tenant_id: 1}, synchronize_session=False
            )
            visitor_entries_count = VisitorEntry.query.execution_options(skip_tenant_filter=True).filter_by(cluster_id=cluster.id).update(
                {VisitorEntry.tenant_id: 1}, synchronize_session=False
            )
            parking_slots_count = ParkingSlot.query.execution_options(skip_tenant_filter=True).filter_by(cluster_id=cluster.id).update(
                {ParkingSlot.tenant_id: 1}, synchronize_session=False
            )
            
            print(f"  -> Fixed Bookings: {bookings_count}, Attendances: {attendances_count}, Visitor Entries: {visitor_entries_count}, Parking Slots: {parking_slots_count}")
            
        db.session.commit()
        print("\nData repair committed successfully.")

if __name__ == "__main__":
    fix_data()
