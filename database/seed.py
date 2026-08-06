import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import sys
import os
from datetime import datetime, date, time, timedelta
from werkzeug.security import generate_password_hash
import json
import random

# Ensure app is in path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app import create_app
from app.models import db, User, Cluster, Tower, Flat, Resident, Facility, Booking, Attendance, Notice

def seed_database():
    app = create_app()
    with app.app_context():
        print("Starting Database seeding...")
        
        # 1. Drop all tables and recreate them to ensure schema matches current models
        print("Dropping all existing database tables...")
        try:
            db.session.execute(db.text("SET FOREIGN_KEY_CHECKS = 0;"))
            for table in reversed(db.metadata.sorted_tables):
                db.session.execute(db.text(f"DROP TABLE IF EXISTS `{table.name}`;"))
            db.session.execute(db.text("DROP TABLE IF EXISTS floors;"))
            db.session.execute(db.text("SET FOREIGN_KEY_CHECKS = 1;"))
            db.session.commit()
        except Exception as e:
            print(f"Error dropping tables: {e}")
            try:
                db.session.rollback()
            except Exception:
                pass
            
        print("Recreating database tables...")
        db.create_all()
        print("Database tables verified.")

        # 2. Seed Users & Roles
        print("Seeding administrative users...")
        users_to_create = [
            {
                'username': 'admin',
                'email': 'superadmin@smartcity.com',
                'password': 'Welcome@1',
                'role': 'SUPER ADMIN'
            },
            {
                'username': 'Society Admin',
                'email': 'societyadmin@smartcity.com',
                'password': 'society123',
                'role': 'admin'
            },
            {
                'username': 'society',
                'email': 'society@smartcity.com',
                'password': 'society123',
                'role': 'admin'
            },
            {
                'username': '9876543210',  # Mobile number as username for Resident
                'email': 'amit.kumar@gmail.com',
                'password': '9876543210',
                'role': 'users'
            },
            {
                'username': 'guard',
                'email': 'guard@smartcity.com',
                'password': 'guard123',
                'role': 'Security Guard'
            }
        ]

        seeded_users = {}
        usernames_to_keep = [u['username'] for u in users_to_create]
        for user in User.query.all():
            if user.username not in usernames_to_keep and user.role != 'users' and user.role != 'Resident':
                db.session.delete(user)
        db.session.commit()

        for u_data in users_to_create:
            user = User.query.filter_by(username=u_data['username']).first()
            if not user:
                user = User(
                    username=u_data['username'],
                    email=u_data['email'],
                    password_hash=generate_password_hash(u_data['password']),
                    role=u_data['role'],
                    status='Active'
                )
                db.session.add(user)
                db.session.commit()
                print(f"Created User: {u_data['username']} ({u_data['role']})")
            else:
                user.role = u_data['role']
                user.email = u_data['email']
                user.password_hash = generate_password_hash(u_data['password'])
                db.session.commit()
                print(f"Updated User: {u_data['username']} to role ({u_data['role']})")
            seeded_users[u_data['role']] = user

        # 3. Seed Clusters
        print("Seeding Clusters...")
        cluster_names = ["SMART CITY"]
        clusters = {}
        for name in cluster_names:
            c = Cluster.query.filter_by(name=name).first()
            if not c:
                c = Cluster(name=name, description="Smart City RWA Residential Block", is_default=True, status="Active")
                db.session.add(c)
                db.session.commit()
                print(f"Created Cluster: {name}")
            clusters[name] = c

        # 4. Seed Towers (12 in SMART CITY)
        print("Seeding Towers (12 in SMART CITY)...")
        tower_names = [f"T{i}" for i in range(1, 13)]
        
        towers = {}
        cluster = clusters["SMART CITY"]
        for t_name in tower_names:
            t = Tower.query.filter_by(name=t_name, cluster_id=cluster.id).first()
            if not t:
                t = Tower(name=t_name, cluster_id=cluster.id, floors_count=21, status="Active")
                db.session.add(t)
                db.session.commit()
                print(f"Created Tower: {t_name} in SMART CITY")
            towers[t_name] = t

        # 5. Seed Flats (Mandatory 1,200 Flats)
        print("Seeding Flats (generating 1,200 flats exactly)...")
        
        flat_config_check = Flat.query.count()
        if flat_config_check == 1116:
            print("Flats already fully seeded. Skipping flat generation.")
        else:
            Flat.query.delete()
            db.session.commit()

            flat_types = ["1BHK", "2BHK", "3BHK", "4BHK", "Penthouse"]
            flat_areas = {
                "1BHK": 650,
                "2BHK": 1050,
                "3BHK": 1500,
                "4BHK": 2100,
                "Penthouse": 3500
            }
            
            flat_count = 0
            for t_name, tower in towers.items():
                cluster = tower.cluster
                print(f"Generating flats for {tower.name}...")
                
                # Determine if tower has 79 or 121 flats
                if t_name in ('T3', 'T5', 'T9', 'T12'):
                    total_flats = 121
                else:
                    total_flats = 79
                
                flat_numbers = []
                if total_flats == 79:
                    for f in range(1, 21):
                        if f in (6, 11, 17):
                            flat_numbers.extend([f'{f}02', f'{f}03', f'{f}04'])
                        else:
                            flat_numbers.extend([f'{f}01', f'{f}02', f'{f}03', f'{f}04'])
                    flat_numbers.extend(['P2001', 'P2004'])
                elif total_flats == 121:
                    for f in range(1, 21):
                        if f in (6, 11, 17):
                            flat_numbers.extend([f'{f}02', f'{f}03', f'{f}04', f'{f}05', f'{f}06'])
                        else:
                            flat_numbers.extend([f'{f}01', f'{f}02', f'{f}03', f'{f}04', f'{f}05', f'{f}06'])
                    flat_numbers.extend(['P2001', 'P2004', 'P2005', 'P2006'])
                
                for flat_num in flat_numbers:
                    if flat_num.startswith('P'):
                        f_type = "Penthouse"
                    else:
                        f_floor = int(flat_num[:-2])
                        if f_floor >= 16:
                            f_type = "4BHK"
                        elif f_floor >= 11:
                            f_type = "3BHK"
                        elif f_floor >= 6:
                            f_type = "2BHK"
                        else:
                            f_type = "1BHK"
                            
                    flat = Flat(
                        flat_number=flat_num,
                        flat_type=f_type,
                        area=flat_areas[f_type],
                        owner_name=f"Owner {t_name}-{flat_num}",
                        status="Vacant",
                        tower_id=tower.id,
                        cluster_id=cluster.id
                    )
                    db.session.add(flat)
                    flat_count += 1
                db.session.commit()
            print(f"Seeded {flat_count} Flats successfully (Target: 1116).")

        # 6. Seed Facilities
        print("Seeding Common Facilities...")
        facilities_to_seed = [
            {
                'name': 'Fitness Center -Gym',
                'code': 'GYM',
                'capacity': 30,
                'rules': 'Wear athletic shoes. Wipe machines down after use.',
                'open': time(6, 0),
                'close': time(22, 0),
                'duration': 60,
                'schedule': 'Every Monday Morning'
            },
            {
                'name': 'Central Clubhouse Lounge',
                'code': 'CLUB',
                'capacity': 50,
                'rules': 'Prior registration is required. Maintain silence.',
                'open': time(8, 0),
                'close': time(21, 0),
                'duration': 120,
                'schedule': 'Second Tuesday of Month'
            },
            {
                'name': 'Grand Party Hall',
                'code': 'PARTY',
                'capacity': 150,
                'rules': 'Events must end by 23:00. Catering and decoration rules apply.',
                'open': time(10, 0),
                'close': time(23, 0),
                'duration': 240,
                'schedule': 'As per request'
            },
            {
                'name': 'Community Hall',
                'code': 'COMM',
                'capacity': 200,
                'rules': 'No commercial retail allowed.',
                'open': time(9, 0),
                'close': time(22, 0),
                'duration': 180,
                'schedule': 'None'
            },
            {
                'name': 'Indoor Table Tennis Arena',
                'code': 'INDOOR_TT',
                'capacity': 4,
                'rules': 'Max 30 mins per session if players are waiting.',
                'open': time(9, 0),
                'close': time(20, 0),
                'duration': 30,
                'schedule': 'None'
            },
            {
                'name': 'Indoor Pool Table Lounge',
                'code': 'INDOOR_POOL',
                'capacity': 4,
                'rules': 'Food/drinks strictly banned near table.',
                'open': time(9, 0),
                'close': time(20, 0),
                'duration': 45,
                'schedule': 'Every Wednesday Morning'
            },
            {
                'name': 'Indoor Chess Room',
                'code': 'INDOOR_CHESS',
                'capacity': 6,
                'rules': 'Maintain pin-drop silence.',
                'open': time(9, 0),
                'close': time(20, 0),
                'duration': 60,
                'schedule': 'None'
            },
            {
                'name': 'Indoor Carrom Room',
                'code': 'INDOOR_CARROM',
                'capacity': 8,
                'rules': 'Use powder sparingly.',
                'open': time(9, 0),
                'close': time(20, 0),
                'duration': 45,
                'schedule': 'None'
            }
        ]

        seeded_facilities = {}
        for f_data in facilities_to_seed:
            facility = Facility.query.filter_by(code=f_data['code']).first()
            if not facility:
                facility = Facility(
                    name=f_data['name'],
                    code=f_data['code'],
                    capacity=f_data['capacity'],
                    booking_rules=f_data['rules'],
                    opening_hour=f_data['open'],
                    closing_hour=f_data['close'],
                    slot_duration_mins=f_data['duration'],
                    maintenance_schedule=f_data['schedule'],
                    status='Active'
                )
                db.session.add(facility)
                db.session.commit()
                print(f"Created Facility: {f_data['name']}")
            seeded_facilities[f_data['code']] = facility

        # 7. Seed Sample Residents
        print("Seeding Resident profiles...")
        test_flat = Flat.query.filter_by(flat_number="101").first()
        resident_user = seeded_users.get('users')
        
        main_resident = Resident.query.filter_by(mobile="9876543210").first()
        if not main_resident and test_flat:
            main_resident = Resident(
                name="Amit Kumar",
                user_id=resident_user.id,
                cluster_id=test_flat.cluster_id,
                tower_id=test_flat.tower_id,
                flat_id=test_flat.id,
                type="Owner",
                mobile="9876543210",
                email="amit.kumar@gmail.com",
                family_members=json.dumps([{"name": "Sunita Devi", "age": "40", "relation": "Wife"}]),
                vehicle_details=json.dumps([{"type": "SUV", "number": "MH-12-AB-1234"}]),
                emergency_contact="Brother: Ramesh (9876543211)",
                status="Active"
            )
            db.session.add(main_resident)
            test_flat.status = "Occupied"
            db.session.commit()
            print("Seeded main resident: Amit Kumar (Flat 101)")

        mock_residents_details = [
            ("Ranish Shukla", "SMART CITY", "T2", "302", "9876543212"),
            ("Priya Sharma", "SMART CITY", "T4", "504", "9876543213"),
            ("Vikram Singh", "SMART CITY", "T7", "1002", "9876543214"),
            ("Neha Gupta", "SMART CITY", "T10", "1404", "9876543215")
        ]

        mock_residents = []
        if main_resident:
            mock_residents.append(main_resident)
            
        for name, c_name, t_name, flat_num, mob in mock_residents_details:
            res_exists = Resident.query.filter_by(mobile=mob).first()
            if not res_exists:
                flat = Flat.query.filter_by(flat_number=flat_num, owner_name=f"Owner {t_name}-{flat_num}").first()
                if flat:
                    user = User(
                        username=mob,
                        email=f"{name.lower().replace(' ', '')}@gmail.com",
                        password_hash=generate_password_hash(mob),
                        role='users',
                        status='Active'
                    )
                    db.session.add(user)
                    db.session.commit()

                    res = Resident(
                        name=name,
                        user_id=user.id,
                        cluster_id=flat.cluster_id,
                        tower_id=flat.tower_id,
                        flat_id=flat.id,
                        type="Tenant",
                        mobile=mob,
                        email=f"{name.lower().replace(' ', '')}@gmail.com",
                        vehicle_details=json.dumps([{"type": "NA", "number": "NA"}]),
                        status="Active"
                    )
                    db.session.add(res)
                    flat.status = "Occupied"
                    db.session.commit()
                    mock_residents.append(res)
                    print(f"Seeded Resident: {name} (Flat {flat_num})")
            else:
                mock_residents.append(res_exists)

        # 8. Seed Bookings
        print("Seeding Booking records...")
        if Booking.query.count() == 0 and mock_residents:
            today = date.today()
            
            party_facility = seeded_facilities.get('PARTY')
            if party_facility and len(mock_residents) > 0:
                res = mock_residents[0]
                b1 = Booking(
                    facility_id=party_facility.id,
                    resident_id=res.id,
                    cluster_id=res.cluster_id,
                    tower_id=res.tower_id,
                    flat_id=res.flat_id,
                    event_name="Birthday Party Celebration",
                    booking_date=today + timedelta(days=5),
                    start_time=time(18, 0),
                    end_time=time(22, 0),
                    guests_count=80,
                    status="Approved",
                    payment_status="Unpaid"
                )
                db.session.add(b1)
                
            comm_facility = seeded_facilities.get('COMM')
            if comm_facility and len(mock_residents) > 1:
                res = mock_residents[1]
                b2 = Booking(
                    facility_id=comm_facility.id,
                    resident_id=res.id,
                    cluster_id=res.cluster_id,
                    tower_id=res.tower_id,
                    flat_id=res.flat_id,
                    event_name="Yoga Workshop",
                    booking_date=today + timedelta(days=10),
                    start_time=time(9, 0),
                    end_time=time(11, 0),
                    guests_count=15,
                    status="Pending",
                    payment_status="Unpaid"
                )
                db.session.add(b2)
                
            tt_facility = seeded_facilities.get('INDOOR_TT')
            if tt_facility and len(mock_residents) > 2:
                res = mock_residents[2]
                b3 = Booking(
                    facility_id=tt_facility.id,
                    resident_id=res.id,
                    cluster_id=res.cluster_id,
                    tower_id=res.tower_id,
                    flat_id=res.flat_id,
                    event_name="Singles Practice",
                    booking_date=today - timedelta(days=1),
                    start_time=time(16, 0),
                    end_time=time(17, 0),
                    guests_count=2,
                    status="Approved",
                    payment_status="Waived"
                )
                db.session.add(b3)
                
            db.session.commit()
            print("Seeded sample bookings.")

        # 9. Seed Gym and Club House Attendance Logs
        print("Seeding Attendance Logs...")
        if Attendance.query.count() == 0 and mock_residents:
            today = date.today()
            gym_fac = seeded_facilities.get('GYM')
            club_fac = seeded_facilities.get('CLUB')
            
            for i in range(7):
                log_day = today - timedelta(days=i)
                users_count = random.randint(3, 10)
                
                for _ in range(users_count):
                    res = random.choice(mock_residents)
                    h_check_in = random.randint(6, 11)
                    m_check_in = random.choice([0, 15, 30, 45])
                    dur = random.randint(45, 90)
                    
                    check_in_time = time(h_check_in, m_check_in)
                    check_in_dt = datetime.combine(log_day, check_in_time)
                    check_out_dt = check_in_dt + timedelta(minutes=dur)
                    
                    attendance = Attendance(
                        facility_id=gym_fac.id,
                        resident_id=res.id,
                        cluster_id=res.cluster_id,
                        tower_id=res.tower_id,
                        flat_id=res.flat_id,
                        date=log_day,
                        check_in=check_in_time,
                        check_out=check_out_dt.time(),
                        duration_mins=dur
                    )
                    db.session.add(attendance)
                    
            if gym_fac and main_resident:
                active_log = Attendance(
                    facility_id=gym_fac.id,
                    resident_id=main_resident.id,
                    cluster_id=main_resident.cluster_id,
                    tower_id=main_resident.tower_id,
                    flat_id=main_resident.flat_id,
                    date=today,
                    check_in=time(datetime.now().hour, 0),
                    check_out=None,
                    duration_mins=None
                )
                db.session.add(active_log)
                
            db.session.commit()
            print("Seeded attendance logs.")

        # 10. Seed Notices
        print("Seeding Notices...")
        if Notice.query.count() == 0:
            creator_user = seeded_users.get('SUPER ADMIN')
            
            notices_data = [
                {
                    'title': 'Monsoon Pest Control Treatment',
                    'content': 'Please note that the annual pest control treatment for the common areas, club house and play zones will be conducted this Saturday between 09:00 AM and 04:00 PM. Kindly keep balcony doors closed.',
                    'role': 'All'
                },
                {
                    'title': 'New Facility Operational Timings',
                    'content': 'We have revised the opening hours for the Gym and Indoor Games rooms to accommodate morning workers. The gym will now open at 05:30 AM instead of 06:00 AM.',
                    'role': 'All'
                },
                {
                    'title': 'Gym Maintenance Block Dates',
                    'content': 'The gym will remain closed on 25th June for quarterly equipment servicing. We apologize for the inconvenience.',
                    'role': 'users'
                }
            ]
            
            for n in notices_data:
                notice = Notice(
                    title=n['title'],
                    content=n['content'],
                    target_role=n['role'],
                    created_by=creator_user.id
                )
                db.session.add(notice)
            db.session.commit()
            print("Seeded notices.")

        print("Seeding Completed Successfully!")

if __name__ == '__main__':
    seed_database()
