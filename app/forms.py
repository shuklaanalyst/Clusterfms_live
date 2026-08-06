from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, TextAreaField, SelectField, IntegerField, TimeField, DateField, SubmitField, BooleanField, DecimalField, FloatField
from wtforms.validators import DataRequired, Email, Length, EqualTo, Optional, NumberRange, ValidationError
from app.utils.helpers import validate_indian_vehicle_number

# email-validator v2 is stricter — disable deliverability DNS check for dev
class SafeEmail:
    def __init__(self, message=None, check_deliverability=False):
        self.message = message
        self.check_deliverability = check_deliverability
        try:
            self.email_validator = Email(message=message, check_deliverability=check_deliverability)
        except Exception:
            self.email_validator = None

    def __call__(self, form, field):
        if not field.data:
            return
        if self.email_validator:
            try:
                return self.email_validator(form, field)
            except Exception as e:
                # Catch the "Install 'email_validator'" exception and fallback to regex validation
                if "email_validator" in str(e) or "Install" in str(e):
                    import re
                    from wtforms.validators import ValidationError
                    email_regex = r'^[\w\.-]+@[\w\.-]+\.\w+$'
                    if not re.match(email_regex, field.data):
                        raise ValidationError(self.message or 'Invalid email address.')
                else:
                    raise
        else:
            import re
            from wtforms.validators import ValidationError
            email_regex = r'^[\w\.-]+@[\w\.-]+\.\w+$'
            if not re.match(email_regex, field.data):
                raise ValidationError(self.message or 'Invalid email address.')

_email_validator = SafeEmail(check_deliverability=False)


class LoginForm(FlaskForm):
    tenant_id = IntegerField('Tenant ID', validators=[DataRequired()])
    username = StringField('Username', validators=[DataRequired(), Length(min=4, max=80)])
    password = PasswordField('Password', validators=[DataRequired(), Length(min=6, max=120)])
    submit = SubmitField('Sign In')


class DeveloperLoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired(), Length(min=4, max=80)])
    password = PasswordField('Password', validators=[DataRequired(), Length(min=6, max=120)])
    submit = SubmitField('Sign In')


class ChangePasswordForm(FlaskForm):
    old_password = PasswordField('Current Password', validators=[DataRequired()])
    new_password = PasswordField('New Password', validators=[DataRequired(), Length(min=6, max=120)])
    confirm_password = PasswordField('Confirm New Password', validators=[
        DataRequired(), EqualTo('new_password', message='Passwords must match')
    ])
    submit = SubmitField('Update Password')


class ClusterForm(FlaskForm):
    name = StringField('Cluster Name', validators=[DataRequired(), Length(max=100)])
    description = TextAreaField('Description', validators=[Optional()])
    is_default = BooleanField('Set as Default Cluster', default=False)
    status = SelectField('Status', choices=[('Active', 'Active'), ('Inactive', 'Inactive')], default='Active')
    submit = SubmitField('Save Cluster')


class TowerForm(FlaskForm):
    name = StringField('Tower Name', validators=[DataRequired(), Length(max=100)])
    cluster_id = SelectField('Cluster', coerce=int, validators=[DataRequired()])
    floors_count = IntegerField('Number of Floors', validators=[DataRequired(), NumberRange(min=1, max=100)])
    status = SelectField('Status', choices=[('Active', 'Active'), ('Inactive', 'Inactive')], default='Active')
    submit = SubmitField('Save Tower')


class FlatForm(FlaskForm):
    flat_number = StringField('Flat Number', validators=[DataRequired(), Length(max=20)])
    flat_type = SelectField('Flat Type', choices=[
        ('1BHK', '1 BHK'), ('2BHK', '2 BHK'), ('3BHK', '3 BHK'), 
        ('4BHK', '4 BHK'), ('Penthouse', 'Penthouse')
    ], validators=[DataRequired()])
    area = IntegerField('Area (Sq. Ft.)', validators=[DataRequired(), NumberRange(min=100, max=10000)])
    owner_name = StringField('Owner Name', validators=[Optional(), Length(max=100)])
    status = SelectField('Status', choices=[
        ('Occupied', 'Occupied'), ('Vacant', 'Vacant'), ('Maintenance', 'Under Maintenance')
    ], default='Vacant')
    
    cluster_id = SelectField('Cluster', coerce=lambda x: int(x) if (isinstance(x, int) or (isinstance(x, str) and x.isdigit())) else x, validators=[DataRequired()])
    tower_id = SelectField('Tower', coerce=lambda x: int(x) if (isinstance(x, int) or (isinstance(x, str) and x.isdigit())) else x, validators=[DataRequired()])
    
    # Shifting from Resident form
    owner_name_1 = StringField('Name of Owner as per Agreement - 1', validators=[DataRequired(message="Name of Owner as per Agreement - 1 is required."), Length(max=100)])
    owner_name_2 = StringField('Name of Owner as per Agreement - 2', validators=[Optional(), Length(max=100)])
    owner_name_3 = StringField('Name of Owner as per Agreement - 3', validators=[Optional(), Length(max=100)])
    possession_date = StringField('Date of Possession', validators=[Optional()])
    
    # Mortgage Details
    lender_name = StringField('Lender/Mortgagee Name', validators=[Optional(), Length(max=150)])
    lender_address = TextAreaField('Lender/Mortgagee Address', validators=[Optional()])
    lender_pan_tan = StringField('Lender PAN / TAN', validators=[Optional(), Length(max=30)])
    principal_amount = FloatField('Principal Amount (in Lakhs)', validators=[Optional()])
    tenure = StringField('Tenure', validators=[Optional(), Length(max=30)])
    owner_pan = StringField('Owner PAN Card', validators=[Optional(), Length(max=30)])

    submit = SubmitField('Save Flat')

    def validate_possession_date(self, field):
        val = field.data.strip() if field.data else ''
        if not val or val.upper() == 'NA':
            return
        import datetime
        for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%Y/%m/%d', '%d/%m/%Y'):
            try:
                datetime.datetime.strptime(val, fmt)
                return
            except ValueError:
                pass
        raise ValidationError("Invalid Date format. Use YYYY-MM-DD or select/enter NA.")


class ResidentForm(FlaskForm):
    name = StringField('Resident Name', validators=[DataRequired(), Length(max=100)])
    type = SelectField('Type', choices=[('Owner', 'Owner'), ('Tenant', 'Tenant')], validators=[DataRequired()])
    mobile = StringField('Mobile Number', validators=[DataRequired(), Length(min=10, max=20)])
    email = StringField('Email Address', validators=[Optional(), _email_validator, Length(max=100)])
    login_id_type = SelectField('Login ID Option', choices=[('mobile', 'Mobile Number'), ('email', 'Email Address')], default='mobile', validators=[DataRequired()])
    role = SelectField('User Role', choices=[('users', 'User'), ('admin', 'Admin')], default='users', validators=[DataRequired()])
    
    cluster_id = SelectField('Cluster', coerce=lambda x: int(x) if (isinstance(x, int) or (isinstance(x, str) and x.isdigit())) else x, validators=[DataRequired()])
    tower_id = SelectField('Tower', coerce=lambda x: int(x) if (isinstance(x, int) or (isinstance(x, str) and x.isdigit())) else x, validators=[DataRequired()])
    flat_id = SelectField('Flat', coerce=lambda x: int(x) if (isinstance(x, int) or (isinstance(x, str) and x.isdigit())) else x, validators=[DataRequired()])
    
    emergency_contact = StringField('Emergency Contact Details', validators=[Optional(), Length(max=150)])
    family_members_raw = StringField('Family Members (Name - Age - Relation, comma separated)', validators=[Optional()])
    vehicle_details_raw = StringField('Vehicles Registered (Type - Number, comma separated)', validators=[DataRequired(message='Vehicle Details is required. Enter NA if no vehicle.')])
    status = SelectField('Status', choices=[('Active', 'Active'), ('Inactive', 'Inactive')], default='Active')

    # Resident Profile Enhancements Additions
    agreement_start_date = StringField('Start date of Agreement', validators=[Optional()])
    agreement_end_date = StringField('End date of agreement', validators=[Optional()])
    vehicle_type = SelectField('No of Vehicle ( 4W+2W)', choices=[('0', '0'), ('1', '1'), ('2', '2'), ('3', '3'), ('4', '4'), ('5', '5')], default='0', validators=[DataRequired()])
    parking_no = StringField('Parking No', validators=[DataRequired()])
    pet = SelectField('Pet', choices=[('No', 'No'), ('Yes', 'Yes')], default='No', validators=[DataRequired()])

    submit = SubmitField('Save Resident')

    def validate_agreement_start_date(self, field):
        val = field.data.strip() if field.data else ''
        if not val or val.upper() == 'NA':
            return
        import datetime
        for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%Y/%m/%d', '%d/%m/%Y'):
            try:
                datetime.datetime.strptime(val, fmt)
                return
            except ValueError:
                pass
        raise ValidationError("Invalid Date format. Use DD-MM-YYYY or select/enter NA.")

    def validate_agreement_end_date(self, field):
        val = field.data.strip() if field.data else ''
        if not val or val.upper() == 'NA':
            return
        import datetime
        for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%Y/%m/%d', '%d/%m/%Y'):
            try:
                datetime.datetime.strptime(val, fmt)
                return
            except ValueError:
                pass
        raise ValidationError("Invalid Date format. Use DD-MM-YYYY or select/enter NA.")

    def validate_vehicle_details_raw(self, field):
        if not field.data or not field.data.strip():
            raise ValidationError('Vehicle Details is required. Enter NA if no vehicle.')
        
        raw_items = field.data.replace('\n', ',').split(',')
        for line in raw_items:
            line_str = line.strip()
            if not line_str:
                continue
            if line_str.upper() == 'NA':
                continue
            # Strict Type-Number format required (e.g. SUV-MH12AB1234)
            if '-' not in line_str:
                raise ValidationError(f"Invalid format: '{line_str}'. Use Type-Number format (e.g. SUV-MH12AB1234) or NA.")
            
            parts = line_str.split('-', 1)  # Split on first dash only
            v_type = parts[0].strip()
            v_number = parts[1].strip() if len(parts) > 1 else ''
            
            if not v_type:
                raise ValidationError(f"Vehicle type is missing. Use Type-Number format (e.g. SUV-MH12AB1234).")
            if not v_number:
                raise ValidationError(f"Vehicle number is missing. Use Type-Number format (e.g. SUV-MH12AB1234).")
            
            if not validate_indian_vehicle_number(v_number):
                raise ValidationError(f"Invalid vehicle number: '{v_number}'. Use standard format (e.g. SUV-MH12AB1234) or NA.")


class FacilityForm(FlaskForm):
    name = StringField('Facility Name', validators=[DataRequired(), Length(max=100)])
    code = SelectField('Facility Code', choices=[
        ('GYM', 'GYM'),
        ('CLUB', 'CLUB'),
        ('COMM', 'COMM'),
        ('INDOOR_CARROM', 'INDOOR_CARROM'),
        ('INDOOR_CHESS', 'INDOOR_CHESS'),
        ('INDOOR_POOL', 'INDOOR_POOL'),
        ('SWIM_POOL', 'SWIM_POOL'),
        ('LOUNGE', 'LOUNGE'),
        ('INDOOR_LUDO', 'INDOOR_LUDO'),
        ('INDOOR_TT', 'INDOOR_TT'),
        ('UNO', 'UNO'),
        ('CARD', 'CARD'),
        ('THEATER', 'THEATER'),
        ('BUS', 'BUS')
    ], validators=[DataRequired()])
    category = SelectField('Category', choices=[
        ('Party Hall', 'Party Hall'), ('Gym', 'Gym'), ('Indoor Games', 'Indoor Games'),
        ('Swimming Pool', 'Swimming Pool'), ('Badminton Court', 'Badminton Court'),
        ('Yoga Hall', 'Yoga Hall'), ('Terrace', 'Terrace'), ('Multipurpose Hall', 'Multipurpose Hall'),
        ('Other', 'Other')
    ], default='Other')
    capacity = IntegerField('Slot Capacity (Residents)', validators=[DataRequired(), NumberRange(min=1)])
    
    is_bookable = BooleanField('Booking Enabled', default=False)
    booking_charges = DecimalField('Booking Charges (INR)', validators=[Optional(), NumberRange(min=0)])
    deposit = DecimalField('Deposit Amount (INR)', validators=[Optional(), NumberRange(min=0)])
    
    opening_hour = TimeField('Opening Hours', validators=[Optional()])
    closing_hour = TimeField('Closing Hours', validators=[Optional()])
    
    first_half_start = TimeField('First Half Start', validators=[Optional()])
    first_half_end = TimeField('First Half End', validators=[Optional()])
    first_half_charge = DecimalField('First Half Charge (INR)', default=6000.0, validators=[Optional(), NumberRange(min=0)])
    
    second_half_start = TimeField('Second Half Start', validators=[Optional()])
    second_half_end = TimeField('Second Half End', validators=[Optional()])
    second_half_charge = DecimalField('Second Half Charge (INR)', default=6000.0, validators=[Optional(), NumberRange(min=0)])
    
    full_day_start = TimeField('Full Day Start', validators=[Optional()])
    full_day_end = TimeField('Full Day End', validators=[Optional()])
    full_day_charge = DecimalField('Full Day Charge (INR)', default=12000.0, validators=[Optional(), NumberRange(min=0)])
    
    slot_duration_mins = IntegerField('Slot Duration (Minutes)', validators=[Optional(), NumberRange(min=15, max=1440)])
    booking_rules = TextAreaField('Booking Rules', validators=[Optional()])
    maintenance_schedule = StringField('Maintenance Schedule Details', validators=[Optional()])
    status = SelectField('Status', choices=[
        ('Active', 'Active'), ('Inactive', 'Inactive'), ('Maintenance', 'Maintenance')
    ], default='Active')
    submit = SubmitField('Save Facility')


class BookingForm(FlaskForm):
    facility_id = SelectField('Facility', coerce=int, validators=[DataRequired()])
    event_name = SelectField('Event / Purpose Name', choices=[
        ('Birthday Party', 'Birthday Party'),
        ('Anniversary', 'Anniversary'),
        ('Marriage / Wedding', 'Marriage / Wedding'),
        ('Engagement', 'Engagement'),
        ('Reception', 'Reception'),
        ('Baby Shower', 'Baby Shower'),
        ('Naming Ceremony', 'Naming Ceremony'),
        ('House Warming', 'House Warming'),
        ('AGM Meeting', 'AGM Meeting'),
        ('Society Meeting', 'Society Meeting'),
        ('Committee Meeting', 'Committee Meeting'),
        ('General Event', 'General Event'),
        ('Festival Celebration', 'Festival Celebration'),
        ('Cultural Event', 'Cultural Event'),
        ('Religious Function', 'Religious Function'),
        ('Yoga Session', 'Yoga Session'),
        ('Fitness Workshop', 'Fitness Workshop'),
        ('Health Camp', 'Health Camp'),
        ('Blood Donation Camp', 'Blood Donation Camp'),
        ('Seminar', 'Seminar'),
        ('Training Session', 'Training Session'),
        ('Workshop', 'Workshop'),
        ('Kids Activity', 'Kids Activity'),
        ('Sports Event', 'Sports Event'),
        ('Music Event', 'Music Event'),
        ('Dance Event', 'Dance Event'),
        ('Movie Night', 'Movie Night'),
        ('Community Gathering', 'Community Gathering'),
        ('Farewell Party', 'Farewell Party'),
        ('Welcome Party', 'Welcome Party'),
        ('Corporate Event', 'Corporate Event')
    ], validators=[DataRequired()])
    booking_date = DateField('Booking Date', validators=[DataRequired()])
    slot_type = SelectField('Booking Slot', choices=[
        ('First Half', 'First Half'),
        ('Second Half', 'Second Half'),
        ('Full Day', 'Full Day')
    ], validators=[DataRequired()])
    guests_count = IntegerField('Number of Guests', validators=[Optional(), NumberRange(min=0)])
    remarks = TextAreaField('Remarks', validators=[Optional()])
    submit = SubmitField('Submit Booking Request')


class NoticeForm(FlaskForm):
    title = StringField('Title', validators=[DataRequired(), Length(max=150)])
    content = TextAreaField('Content', validators=[DataRequired()])
    target_role = SelectField('Target Role', choices=[
        ('All', 'All Users & Admins'), 
        ('users', 'Users Only'), 
        ('admin', 'Admins Only')
    ], default='All')
    submit = SubmitField('Post Notice')


class AdminResetPasswordForm(FlaskForm):
    user_id = SelectField('Select User', coerce=int, validators=[DataRequired()])
    new_password = PasswordField('New Password', validators=[DataRequired(), Length(min=6, max=120)])
    confirm_password = PasswordField('Confirm New Password', validators=[
        DataRequired(), EqualTo('new_password', message='Passwords must match')
    ])
    submit = SubmitField('Reset Password')


class ServiceRequestActionForm(FlaskForm):
    status = SelectField('Action', choices=[
        ('Approved', 'Approve'),
        ('Rejected', 'Reject'),
        ('More Info', 'Request More Info')
    ], validators=[DataRequired()])
    remarks = TextAreaField('Remarks / Comments', validators=[Optional()])
    send_email = BooleanField('Send Email Notification to Resident', default=False)
    submit = SubmitField('Update Status')


class ParkingZoneForm(FlaskForm):
    name = StringField('Zone Name', validators=[DataRequired(), Length(max=50)])
    
    # Dynamically build choices: LG, UG, P1, P2...P20, Open
    floor_choices = [('Open', 'Open'), ('LG', 'LG'), ('UG', 'UG'), ('P1', 'P1')]
    for i in range(2, 21):
        floor_choices.append((f'P{i}', f'P{i}'))
    
    floor = SelectField('Floor', choices=floor_choices, validators=[DataRequired()])
    cluster_id = SelectField('Cluster', coerce=int, validators=[DataRequired()])
    status = SelectField('Status', choices=[('Active', 'Active'), ('Inactive', 'Inactive')], default='Active')
    submit = SubmitField('Save Zone')
