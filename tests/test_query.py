import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

from app import create_app, db
from app.models import Flat, Resident

app = create_app()
with app.app_context():
    print("Listing Flat columns:")
    for column in Flat.__table__.columns:
        print(f"Flat Column: {column.name} ({column.type})")
        
    print("\nListing Resident columns:")
    for column in Resident.__table__.columns:
        print(f"Resident Column: {column.name} ({column.type})")
        
    print("\nTesting queries...")
    flats = Flat.query.limit(3).all()
    print(f"Queried {len(flats)} flats successfully.")
    
    residents = Resident.query.limit(3).all()
    print(f"Queried {len(residents)} residents successfully.")
