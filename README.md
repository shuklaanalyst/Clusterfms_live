# Cluster  FMS – Residential Facility Management System

A modern, secure, scalable, enterprise-grade web application for digitally managing the common facilities, resident registers, gym/club attendance logs, and party/community hall bookings of a premium residential RWA.

Built using **Python Flask (MVC architecture)** and **Bootstrap 5 + Chart.js + FullCalendar**.

---

## Technical Specifications & Stack

- **Backend Framework**: Python Flask (v3.0.3)
- **Database Layer**: TiDB Cloud (MySQL-compatible) or SQLite via Flask-SQLAlchemy ORM.
- **Form Validation & Security**: Flask-WTF (CSRF Protection) & BCrypt Password Hashing.
- **Frontend Architecture**: HTML5, CSS3, ES6 JavaScript, Bootstrap 5, Chart.js, FullCalendar (v6), and DataTables.
- **Reporting Engine**: Server-side Excel/CSV generation via standard `csv` & `openpyxl` modules, and PDF generation using Python `reportlab` (no Pandas compilation needed).
- **Multi-Tenant Partitioning**: Dynamic tenant routing resolved via session data. Automated query-level multi-tenant isolation via SQLAlchemy ORM mapping.
- **API & Mobile Session Engine**: Custom session bridge (`XSessionCookieMiddleware`) enabling session tracking via request headers for programmatic API/Flutter clients.

---

## Multi-Tenant SaaS Architecture

The application implements a robust, secure, and isolated Multi-Tenant Software-as-a-Service (SaaS) architecture:

1. **Session-Based Tenant Resolution**:
   - Subdomain and domain-based routing is disabled.
   - The tenant context is derived dynamically based on the **logged-in user's session**. Once a user is authenticated, their associated `tenant_id` is cached and used to scope all database operations.
   - Database queries automatically apply a global tenant filter (`tenant_id == current_tenant_id`) ensuring strict data isolation across tenants.

2. **SMTP & Branding Isolation**:
   - Each tenant (RWA) can configure its own outbound SMTP email server settings, custom portal name, logo, favicon, footer text, and color palette (theme and secondary colors).
   - If a tenant does not define custom SMTP settings, the system falls back to the platform-wide SMTP configuration (if `smtp_fallback_enabled` is set).

3. **Granular Feature Toggles**:
   - Tenant subscriptions control which modules are enabled (e.g., `visitor_mgmt`, `facility_hub`, `parking`, `communication`, `operations`, `device_integration`, `master_data`).
   - Standard routes check the tenant's `enabled_features` array; attempting to access disabled modules returns a `403 Forbidden` response.

4. **Developer & Sub-Developer Portal**:
   - Access the developer portal at `/developer` for tenant creation, data cloning, license lifecycle changes, and system auditing.
   - Sub-developers can be restricted to specific tenant IDs using the `developer_permissions` configuration.

---

## Directory Structure

```
clusterfms/
│
├── api/
│   ├── index.py             # Serverless entry point for Vercel deployment
│
├── app/
│   ├── __init__.py          # App factory, extensions setup, middleware & multi-tenant routing
│   ├── config.py            # Flask configurations & dynamic SSL database loader
│   ├── models.py            # Isolated SQLAlchemy Models (with tenant_id automated query filters)
│   ├── forms.py             # Secure WTForms validations
│   ├── static/
│   │   ├── css/style.css    # Premium glassmorphic styling (Light/Dark themes)
│   │   └── js/app.js        # Global scripts, AJAX dropdown handles & Chart binds
│   ├── templates/           # Jinja2 HTML templates
│   └── routes/              # Modular controller blueprints (auth, visitor, parking, etc.)
│
├── db_config.py             # Isolated TiDB Database credentials (Host, Port, User, Pass)
├── requirements.txt         # Package dependencies (Pandas removed)
├── seed.py                  # Database Seeding script (1,200 flats generated exactly per tenant)
├── schema.sql               # Pure DDL SQL Script
├── gunicorn_config.py       # WSGI deployment configuration
├── run.py                   # Development runner
└── README.md                # Documentation guide
```

---

## Getting Started

### 1. Installation

Ensure you have Python 3.9+ installed. Open your command terminal and install the project dependencies:

```bash
pip install -r requirements.txt
```

### 2. Configure Database Credentials

For security reasons, the application is configured to load credentials from a local `.env` file (which is ignored by Git) or system environment variables.

Create a `.env` file in the root directory of the project by copying the example template:

```bash
cp .env.example .env
```

And configure the database credentials inside `.env`:

```env
DB_HOST=gateway01.ap-southeast-1.prod.aws.tidbcloud.com
DB_PORT=4000
DB_USER=3SBBZ1yBNKDaNud.root
DB_PASS=your_database_password
DB_NAME=testdb
```

*Note: If the remote cloud database is unreachable or offline, the database loader will automatically failover to a local SQLite database (`app.db`) in the root directory to ensure stability for local developer testing.*

### 3. Initialize & Seed Database

To create the relational tables in your database and seed them with **4 Clusters, 12 Towers, 15 Floors, exactly 1,200 Flats**, and mock residents, bookings, and attendance trends for the default tenant context, execute:

```bash
python seed.py
```

### 4. Running the Development Server

Start the local development server:

```bash
python run.py
```

The application will launch and be accessible at: **`http://127.0.0.1:5000`**

---

## Demo Credentials (RBAC Roles)

Log in with the following default credentials to test user roles (within Tenant ID: `1`):

| Username | Password | User Role | Description |
| :--- | :--- | :--- | :--- |
| **`admin`** | `admin123` | **SUPER ADMIN** | Complete control over all configurations, masters, bookings, attendances, notices, and deletions. |
| **`society`** | `society123` | **admin** | CRUD Flats and Residents, approve/cancel Bookings, log check-in/out Attendance, post Notices, and view/export Reports. Cannot CRUD Clusters, Towers, Floors, Facilities, or view system activity audit logs. |
| **`9876543210`** | `resident123` | **users** | Simulates resident *Amit Kumar* (Flat 101). Book/cancel facilities, view notices and logs. |

---

## Production Deployment (Windows & Linux)

### Linux (Gunicorn + Nginx)

Run the application inside a Gunicorn container bound to port 8000:

```bash
gunicorn -c gunicorn_config.py run:app
```

Configure Nginx as a reverse proxy:

```nginx
server {
    listen 80;
    server_name RWA.smartcity.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }

    location /static/ {
        alias /D/HTML_DASHBOARD/Gym_magt/app/static/;
    }
}
```

### Windows (Waitress WSGI)

For Windows hosting, install `waitress`:

```bash
pip install waitress
```

Launch waitress:

```bash
waitress-serve --port=8000 run:app
```
