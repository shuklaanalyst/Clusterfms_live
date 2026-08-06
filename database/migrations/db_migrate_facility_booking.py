import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

from app import create_app
from app.models import db
from sqlalchemy import text

app = create_app()

def migrate():
    with app.app_context():
        with db.engine.begin() as conn:
            # Check if is_bookable exists in facilities
            try:
                conn.execute(text("ALTER TABLE facilities ADD COLUMN is_bookable BOOLEAN DEFAULT FALSE"))
                print("Added is_bookable to facilities")
            except Exception as e:
                print(f"Skipped is_bookable: {e}")
                
            try:
                conn.execute(text("ALTER TABLE facilities ADD COLUMN first_half_charge DECIMAL(10,2) DEFAULT 6000.0"))
                print("Added first_half_charge to facilities")
            except Exception as e:
                print(f"Skipped first_half_charge: {e}")

            try:
                conn.execute(text("ALTER TABLE facilities ADD COLUMN second_half_charge DECIMAL(10,2) DEFAULT 6000.0"))
                print("Added second_half_charge to facilities")
            except Exception as e:
                print(f"Skipped second_half_charge: {e}")

            try:
                conn.execute(text("ALTER TABLE facilities ADD COLUMN full_day_start TIME DEFAULT '10:00:00'"))
                print("Added full_day_start to facilities")
            except Exception as e:
                print(f"Skipped full_day_start: {e}")

            try:
                conn.execute(text("ALTER TABLE facilities ADD COLUMN full_day_end TIME DEFAULT '22:00:00'"))
                print("Added full_day_end to facilities")
            except Exception as e:
                print(f"Skipped full_day_end: {e}")

            try:
                conn.execute(text("ALTER TABLE facilities ADD COLUMN full_day_charge DECIMAL(10,2) DEFAULT 12000.0"))
                print("Added full_day_charge to facilities")
            except Exception as e:
                print(f"Skipped full_day_charge: {e}")

            # Update existing facilities with new defaults for times (since they were added with different defaults in sqlite previously if already existed)
            conn.execute(text("UPDATE facilities SET first_half_start='10:00:00', first_half_end='14:00:00', second_half_start='18:00:00', second_half_end='22:00:00'"))
            
            # Booking changes
            try:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN slot_type VARCHAR(50)"))
                print("Added slot_type to bookings")
            except Exception as e:
                print(f"Skipped slot_type: {e}")

            try:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN applied_charge DECIMAL(10,2)"))
                print("Added applied_charge to bookings")
            except Exception as e:
                print(f"Skipped applied_charge: {e}")
                
        print("Migration completed.")

if __name__ == "__main__":
    migrate()
