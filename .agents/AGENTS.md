# Project Rules — Clubhouse / Cluster FMS

## Behavioral Rules

1. **No Browser/DOM UAT Testing** — Do NOT perform browser subagent testing, DOM inspection, or visual UAT unless the user explicitly asks for it.

2. **No Git Push without Instruction** — Do NOT run `git push` or push changes to remote git repositories unless the user explicitly instructs you to.

3. **Concise Responses** — Keep responses short and focused. Summarize changes made without re-explaining obvious code.

4. **Preserve Existing Functionality** — Whenever implementing any new feature based on the provided prompt, ensure that all existing functionality remains unchanged, there is no impact on current features, and no data is lost during the implementation.

5. **Global Application & Tenant Safety** — Any bug, issue, enhancement, or correction implemented must be applied globally across the application and should automatically be available to all tenants. Ensure the fix is consistent for every tenant without impacting existing functionality or tenant-specific data.

6. **No Developer Modification without Instruction** — Do NOT modify, delete, or rewrite any developer-related files (such as `app/routes/developer.py`, templates in `app/templates/developer/`, or developer session/permission structures in models or factory files) unless the user explicitly instructs you to.


## Project Architecture

- **Framework**: Flask (Python) with Jinja2 templates, SQLAlchemy ORM, SQLite database
- **Frontend**: Bootstrap 5, jQuery, DataTables, Select2, Font Awesome icons
- **Template Inheritance**: All pages extend `base.html`. Scripts go inside `{% block extra_js %}` which renders AFTER jQuery/DataTables CDN.
- **Blueprints**: Routes are organized as Flask blueprints (`visitor_bp`, `parking_bp`, `masters_bp`, etc.) in `app/routes/`
- **Models**: Defined in `app/models.py` with `AbstractBaseModel` base class

## Naming Conventions

- **Floor**: Use "P1" (not "B1" or "Basement")
- **Zone**: Use "P1" for P1 floor zones
- **Slot Label**: Display as "Parking number" (not "Slot Number")
- **Slot Prefix**: Use "P1-" prefix for P1 floor slots (e.g., P1-001)
- **Floor sorting sequence**: Always sort parking floors in the sequence: `Open` (Open parking), `LG` (Lower Ground), `UG` (Upper Ground), `P1`, `P2`, `P3`, etc.
- **Floor short names**: Always display short letter codes for floors on map tab labels (e.g., `Open` instead of *Open Parking*, `UG` instead of *Upper Ground*, `LG` instead of *Lower Ground*, and `P1`, `P2`... instead of *Parking P1*, *Parking P2*...).



## Pagination Defaults

- **Parking Slots Table**: 10 records per page
- **Parking Reports Table**: 10 records per page
- Use DataTables with `lengthMenu` options
- **DataTables TN18 Prevention**: Do not initialize DataTables on tables containing custom empty state rows with `colspan` (which triggers DataTables TN18 alerts). Instead, wrap initialization with a check: `if ($('#table-id tbody tr').first().find('td[colspan]').length === 0) { ... }`, or let DataTables handle empty states natively.
- **Floor Level Choices & Tooltips**: Choices are ordered starting with `Open`, `LG`, `UG`, then `P1`, `P2`... `P20` with hover tooltips (`title` attribute) showing the full forms: `Open Area Parking`, `Lower Ground`, `Upper Ground`, `Parking Floor 1`...


## Data Patterns

- **Vehicle Details**: Stored as JSON list of dicts on the `Resident` model: `[{"type": "Car", "number": "MH12AB1234"}]`. Access via `resident.get_vehicle_details_list()`.
- **Family Members**: Same JSON list pattern on `Resident` model. Access via `resident.get_family_members_list()`.
- **Assigned Vehicle Number**: Mandatory field on parking slots — enforced at both frontend (HTML `required`) and backend levels.

## Validation Rules

- **Mandatory Fields**: `assigned_vehicle_number` is always required when creating/editing parking slots
- **Duplicate Checks**: Slot numbers must be unique; check before create/edit
- **Vehicle Auto-Population**: When selecting a resident, auto-fill vehicle number from their profile (but keep field editable)

## Directory Boundary
- **Do Not Go Beyond Workspace**: Under no circumstances should you read, write, or access files outside the `d:\Projects\cluster_fms_app\app_clusterfms` directory tree.

## Code Modification Restriction
- **Ask Before Modifying Code**: Do not change any source code in `clusterfms_app` without explicitly asking the user for permission in red text (e.g., `<span style="color:red;">...</span>`).

## App Environment & URLs
- **Production URL**: `http://app.clusterfms.com/`



