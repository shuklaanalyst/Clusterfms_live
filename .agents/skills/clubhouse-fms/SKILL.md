---
name: clubhouse-flask-app
description: Skill for working with the Clubhouse Cluster FMS Flask application — a society/apartment management system with modules for parking, visitor management, resident profiles, facility booking, and more.
---

# Clubhouse Cluster FMS — Flask Application Skill

## Overview

This is a Flask-based Facility Management System (FMS) for residential housing clusters/societies. It provides management dashboards for:
- **Visitor Management System (VMS)**: Gate console, visitor check-in/out, resident approval flows, QR/OTP passes
- **Parking Management**: Slot configuration, vehicle allocation, transaction tracking, reports
- **Resident Profile Master**: Resident details, vehicle details, family members
- **Facility Booking**: Amenity reservations
- **Maintenance & Complaints**: Work order tracking
- **Analytics & Reporting**: Dashboard statistics

## Key Files & Structure

```
clubhouse/
├── run.py                          # Entry point
├── app/
│   ├── __init__.py                 # App factory, DB init, startup migrations, seed data
│   ├── models.py                   # All SQLAlchemy models
│   ├── routes/
│   │   ├── parking.py              # Parking module routes (slots, reports, dashboard)
│   │   ├── visitor.py              # VMS routes (gate console, check-in, approvals, passes)
│   │   ├── masters.py              # Resident/flat/tower/cluster CRUD
│   │   ├── excel.py                # Excel import/export
│   │   └── ...
│   ├── templates/
│   │   ├── base.html               # Master layout (sidebar, navbar, JS/CSS CDNs)
│   │   ├── parking/
│   │   │   ├── dashboard.html      # Parking floor visualization
│   │   │   ├── slots.html          # Slot master CRUD with DataTables
│   │   │   └── reports.html        # Parking transaction history
│   │   └── ...
│   └── static/
│       ├── css/
│       └── js/app.js
├── seed.py                         # Database seeder
└── requirements.txt
```

## Important Models

### Resident
- `vehicle_details`: JSON string → `[{"type": "Car", "number": "MH12AB1234"}]`
- `family_members`: JSON string → similar list of dicts
- Access via: `resident.get_vehicle_details_list()`, `resident.get_family_members_list()`
- Related: `resident.flat`, `resident.tower`, `resident.cluster`

### ParkingSlot
- Fields: `slot_number`, `floor`, `zone`, `parking_type`, `status`, `assigned_resident_id`, `assigned_vehicle_number`
- Status values: `Available`, `Occupied`, `Reserved`, `Blocked`
- P1 floor slots use prefix `P1-` (e.g., P1-001)

### ParkingTransaction
- Fields: `slot_id`, `vehicle_number`, `vehicle_type`, `user_type`, `resident_id`, `visitor_entry_id`, `entry_time`, `exit_time`, `status`
- Status values: `Active`, `Completed`

### Visitor / VisitorEntry
- `Visitor.vehicle_number`: Optional vehicle plate
- `VisitorEntry.status`: `Awaiting Approval`, `Approved`, `Denied`, `Checked In`, `Checked Out`, `Expired`, `Cancelled`
- `entry.visitor` relationship gives access to visitor details

## Key Functions

### `allocate_parking_for_entry(entry, vehicle)` — visitor.py
- Called during vehicle check-in to auto-allocate parking
- Matches vehicle to resident → assigns their slot
- Otherwise allocates first available visitor slot
- Creates `ParkingTransaction` and sets slot to `Occupied`
- Called from: `create_entry()`, `action_approval()`, and other entry flows

## Template Patterns

### Script Blocks
```html
{% block extra_js %}
<script>
    $(document).ready(function() {
        // jQuery/DataTables code here — jQuery is loaded BEFORE this block
    });
</script>
{% endblock %}
```

### DataTables Initialization
```javascript
$('#table-id').DataTable({
    "pageLength": 12,
    "lengthMenu": [ [12, 24, 48, -1], [12, 24, 48, "All"] ],
    "ordering": true,
    "info": true,
    "searching": true,
    "dom": '<"d-flex justify-content-between align-items-center mb-3"f>t<"d-flex justify-content-between align-items-center mt-3"ip>'
});
```

### Auto-Population Pattern (Resident → Vehicle)
```html
{% set vehs = r.get_vehicle_details_list() %}
<option value="{{ r.id }}" data-vehicle="{% if vehs %}{{ vehs[0].number }}{% endif %}">
    {{ r.name }} - Flat {{ r.flat.flat_number }}
</option>
```
```javascript
$('#resident-select').change(function() {
    const vehicle = $(this).find('option:selected').data('vehicle');
    $('#vehicle-input').val(vehicle || '');
});
```

## Database Migrations

- Done via startup code in `app/__init__.py` (not Alembic)
- Pattern: Check if column/data exists → alter/migrate → commit
- Seed data also runs on startup if tables are empty
- Synced all existing floor/zone names to standard short codes
- Normalized developer roles and cleared tenant_id

## Running the App

```bash
python run.py
# or
flask run
```
Default: http://127.0.0.1:5000

## Tenant-Safety & Global Application Rules

- Any bug, issue, enhancement, or correction implemented must be applied globally across the application and should automatically be available to all tenants.
- Ensure the fix is consistent for every tenant without impacting existing functionality or tenant-specific data.

## DataTables Guidelines

- **Prevent Incorrect Column Count (TN18) Warnings**:
  - DataTables does not support cells with `colspan` or `rowspan` in the `<tbody>` during initialization. If a table contains custom placeholder rows (like empty state rows: `<tr><td colspan="X">No records found</td></tr>`), DataTables will throw a `TN18 Incorrect column count` warning alert.
  - **Rule**: When implementing lists or tables that use DataTables:
    1. Only initialize `.DataTable()` if there is actual data in the table, by checking:
       `if ($('#table-id tbody tr').first().find('td[colspan]').length === 0) { ... }`
    2. Alternatively, let DataTables handle the empty state dynamically by starting with an empty `<tbody>` and using the `language.emptyTable` or `language.zeroRecords` configuration properties.
    3. Ensure `$.fn.dataTable.ext.errMode = 'none';` remains globally set in `app/static/js/app.js` to suppress any unexpected modal alerts.

## Floor Sorting & Labeling Guidelines

- **Interactive Parking Layout Floor Sorting**:
  - Always sort parking floors in the following logical sequence: `Open` (Open parking), `LG` (Lower Ground), `UG` (Upper Ground), `P1`, `P2`, `P3`, etc.
  - Implement this in the dashboard route sorting dictionaries so it applies globally for all tenants:
    ```python
    floor_order = {
        'Open': 0,
        'LG': 1,
        'UG': 2,
    }
    for i in range(1, 21):
        floor_order[f'P{i}'] = 2 + i
    ```
- **Floor Short Labels Display**:
  - Always display short letter codes for floors on map tab labels (e.g., `Open` instead of *Open Parking*, `UG` instead of *Upper Ground*, `LG` instead of *Lower Ground*, and `P1`, `P2`... instead of *Parking P1*, *Parking P2*...).
  - Render the short code directly in Jinja templates (e.g. `{{ fl_name }}`) rather than mapping them to expanded text.


