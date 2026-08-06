# Clubhouse FMS — API Reference & Integration Guide

This document provides a comprehensive reference of all JSON-returning API endpoints available in the Clubhouse Cluster Facility Management System (FMS). It includes detailed guidelines and code examples specifically designed to assist developers building Flutter mobile applications or external clients.

All endpoints require an active session (`@login_required`) unless explicitly marked as public (like the initial Login endpoint).

---

## 1. Multi-Tenant Session & Authentication Protocol

The Clubhouse FMS is a multi-tenant platform. All tenant isolation is handled server-side based on the authenticated user's session context. 

### A. Authentication flow for Flutter/Mobile Apps
1. **Tenant ID Selection**: The mobile app must prompt the user for their Tenant ID alongside credentials.
2. **Login Call**: Perform a `POST` request to `/login` passing the credentials and the `tenant_id`.
3. **Token Capture**: On successful authentication, the server returns a custom HTTP response header: **`X-Session-Cookie`** (format: `session=<token_value>`). The client must persist this token locally (e.g., using `flutter_secure_storage`).
4. **Session Authentication**: For all subsequent API requests, the client must include the **`X-Session-Cookie`** header. The server's `XSessionCookieMiddleware` automatically translates this header to standard Flask session cookies.
5. **CSRF Exemption**: All API endpoints that perform mutations (like visitor approvals or verification checks) are decorated with `@csrf.exempt`. Mobile clients **do not** need to obtain or send a CSRF token (`X-CSRFToken`) as long as they send the valid `X-Session-Cookie` header.

### B. Flutter/Dart Integration Example (using `dio`)

```dart
import 'package:dio/dio.dart';

class FmsApiClient {
  final Dio _dio = Dio(BaseOptions(
    baseUrl: 'https://clubhouse-chi-eight.vercel.app',
    connectTimeout: const Duration(seconds: 10),
    receiveTimeout: const Duration(seconds: 10),
    headers: {
      'Accept': 'application/json',
    },
  ));

  String? _sessionCookie;

  // Step 1: Authenticate and store the session token
  Future<bool> login(String username, String password, int tenantId) async {
    try {
      final response = await _dio.post(
        '/login',
        data: {
          'username': username,
          'password': password,
          'tenant_id': tenantId,
        },
        options: Options(
          contentType: Headers.formUrlEncodedContentType,
        ),
      );

      if (response.statusCode == 200 && response.data['success'] == true) {
        // Extract the session cookie from custom header
        final cookieHeader = response.headers.value('X-Session-Cookie');
        if (cookieHeader != null) {
          _sessionCookie = cookieHeader;
          // TODO: Persist _sessionCookie locally in secure storage
          return true;
        }
      }
      return false;
    } catch (e) {
      print('Login error: $e');
      return false;
    }
  }

  // Step 2: Make subsequent calls with the session header
  Future<List<dynamic>> getPendingApprovals() async {
    if (_sessionCookie == null) throw Exception('User not authenticated');

    try {
      final response = await _dio.get(
        '/visitors/api/poll-pending-approvals',
        options: Options(
          headers: {
            'X-Session-Cookie': _sessionCookie,
          },
        ),
      );
      return response.data;
    } catch (e) {
      print('Failed to load pending approvals: $e');
      return [];
    }
  }

  // Step 3: Mutate data (CSRF Exempt, only requires session header)
  Future<bool> actionVisitorApproval(int entryId, String action, {int? timeLimit}) async {
    if (_sessionCookie == null) throw Exception('User not authenticated');

    try {
      final response = await _dio.post(
        '/visitors/api/action-approval/$entryId',
        data: {
          'action': action, // 'Approve', 'Approve Limit', 'Reject'
          if (timeLimit != null) 'time_limit': timeLimit,
        },
        options: Options(
          contentType: Headers.formUrlEncodedContentType,
          headers: {
            'X-Session-Cookie': _sessionCookie,
          },
        ),
      );
      return response.statusCode == 200 && response.data['success'] == true;
    } catch (e) {
      print('Approval action failed: $e');
      return false;
    }
  }
}
```

---

## 2. Endpoint Summary

### Core Session & Authentication
* **POST** `/login`: Authenticate credentials + `tenant_id` and retrieve session.
* **GET** `/logout`: Terminate session.

### Cascading Selects (Core Dropdowns)
* **GET** `/api/towers/<cluster_id>`: List active towers in a cluster.
* **GET** `/api/flats/<tower_id>`: List active flats in a tower.
* **GET** `/api/residents/<flat_id>`: List active residents in a flat.

### Dashboard & Analytics Charts
* **GET** `/api/charts/gym-trend`: Gym 7-day attendance trend.
* **GET** `/api/charts/facility-utilization`: Facility booking vs attendance counts.
* **GET** `/api/charts/tower-density`: Flat occupancy status per tower.
* **GET** `/api/charts/peak-hours`: Hourly peak attendance for Gym and Club House.
* **GET** `/api/charts/cluster-usage`: Aggregate booking and attendance counts per cluster.
* **GET** `/visitors/api/analytics-data`: VMS KPIs and charts (daily totals, categories, peak hours).
* **GET** `/reports/api/analytics-data`: Booking analytics data (trends, status distribution, revenue).

### Facility & Bookings
* **GET** `/api/facility/<id>/schedule`: Operating hours, pricing, and booked slots for a given date.

### Parking Management
* **GET** `/parking/api/live-status`: Live slot occupancy counters and alerts.
* **GET** `/parking/slot/details/<slot_id>`: Detailed info and active transaction for a slot.
* **GET** `/parking/api/resident-vehicle/<resident_id>`: Fetch resident primary vehicle plate.

### Visitor Management System (VMS)
* **GET** `/visitors/api/search-flats`: Autocomplete search by flat number or resident name.
* **GET** `/visitors/api/poll-pending-approvals`: Poll pending approvals for a resident.
* **POST** `/visitors/api/action-approval/<entry_id>`: Approve or deny a visitor entry (CSRF Exempt).
* **GET** `/visitors/api/poll-status/<entry_id>`: Poll current approval/check-in status of an entry.
* **POST** `/visitors/api/verify-pass`: Validate a pre-approved QR pass or OTP code at the gate (CSRF Exempt).

### Public APIs
* **POST** `/api/demo-enquiry`: Public landing page demo request submission (CSRF Exempt).

### User Administration
* **POST** `/masters/users/reset-password/<id>`: Reset and reveal temporary password.

---

## 3. Detailed Endpoint Reference

### Authentication: POST `/login`
* **Description**: Public login interface. Supports both form/web logins and JSON-returning programmatic logins.
* **CSRF Protection**: Exempt
* **Parameters (Form URL-Encoded / POST Body)**:
  * `username` (string, required): Username or primary mobile number.
  * `password` (string, required): Password.
  * `tenant_id` (int, required): Tenant context ID.
* **Response (200 OK - Successful Login)**:
  * **Headers**: Includes `X-Session-Cookie: session=<session_value>`
  * **Body**:
    ```json
    {
      "success": true,
      "role": "users",
      "username": "9876543210",
      "name": "Amit Kumar",
      "email": "amit.kumar@gmail.com"
    }
    ```
* **Response (401 Unauthorized - Invalid credentials)**:
  ```json
  {
    "success": false,
    "message": "Invalid username or password."
  }
  ```
* **Response (403 Forbidden - Suspended account/society)**:
  ```json
  {
    "success": false,
    "message": "Your society portal is suspended or expired."
  }
  ```

### GET `/api/towers/<cluster_id>`
* **Description**: Returns all active towers belonging to a specific cluster.
* **Path Parameters**:
  * `cluster_id` (int): ID of the cluster.
* **Response (200 OK)**:
  ```json
  [
    { "id": 1, "name": "Tower T1" },
    { "id": 2, "name": "Tower T2" }
  ]
  ```

### GET `/api/flats/<tower_id>`
* **Description**: Returns all active flats in a specific tower, ordered by flat number.
* **Path Parameters**:
  * `tower_id` (int): ID of the tower.
* **Response (200 OK)**:
  ```json
  [
    { "id": 101, "flat_number": "T-101", "status": "Occupied" },
    { "id": 102, "flat_number": "T-102", "status": "Vacant" } 
  ]
  ```

### GET `/api/residents/<flat_id>`
* **Description**: Returns all active residents registered to a specific flat, ordered by name.
* **Path Parameters**:
  * `flat_id` (int): ID of the flat.
* **Response (200 OK)**:
  ```json
  [
    { "id": 12, "name": "Ranish Shukla" }
  ]
  ```

### GET `/api/charts/gym-trend`
* **Description**: Daily attendance counts for the GYM facility over the last 7 days.
* **Response (200 OK)**:
  ```json
  {
    "labels": ["Mon (28 Jun)", "Tue (29 Jun)", "Wed (30 Jun)", "Thu (01 Jul)", "Fri (02 Jul)", "Sat (03 Jul)", "Sun (04 Jul)"],
    "data": [5, 8, 12, 7, 15, 20, 18]
  }
  ```

### GET `/api/charts/facility-utilization`
* **Description**: Compares approved booking counts and actual attendance check-ins per active facility.
* **Response (200 OK)**:
  ```json
  {
    "labels": ["Gym", "Clubhouse", "Tennis Court"],
    "bookings": [12, 25, 8],
    "attendance": [115, 45, 0]
  }
  ```

### GET `/api/charts/tower-density`
* **Description**: Flat occupancy statistics (Total vs Occupied) grouped by Tower.
* **Response (200 OK)**:
  ```json
  {
    "labels": ["Tower T1", "Tower T2"], 
    "total": [40, 40],
    "occupied": [35, 28]
  }
  ```

### GET `/api/charts/peak-hours`
* **Description**: Hourly attendance counts for GYM and CLUB facilities between 06:00 and 22:00.
* **Response (200 OK)**:
  ```json
  {
    "labels": ["06:00", "07:00", "08:00", "09:00", "10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "16:00", "17:00", "18:00", "19:00", "20:00", "21:00", "22:00"],
    "gym": [2, 15, 20, 10, 5, 2, 1, 0, 0, 1, 4, 8, 18, 22, 12, 5, 1],
    "club": [0, 1, 3, 5, 8, 4, 2, 2, 5, 6, 10, 12, 15, 25, 20, 8, 2]
  }
  ```

### GET `/api/charts/cluster-usage`
* **Description**: Total combined utilization counts (Bookings + Attendance) for each active cluster.
* **Response (200 OK)**:
  ```json
  {
    "labels": ["Cluster Alpha", "Cluster Beta"],
    "data": [245, 120]
  }
  ```

### GET `/api/facility/<id>/schedule`
* **Description**: Retrieves operating hours, booking charges, and already booked time-slots for a facility on a specific date.
* **Path Parameters**:
  * `id` (int): Facility ID.
* **Query Parameters**:
  * `date` (string, required): Date formatted as `YYYY-MM-DD`.
* **Response (200 OK)**:
  ```json
  {
    "facility": {
      "id": 1,
      "name": "Clubhouse Hall",
      "opening_hour": "08:00",
      "closing_hour": "22:00",
      "first_half_start": "08:00",
      "first_half_end": "15:00",
      "first_half_charge": 1500.0,
      "second_half_start": "15:00",
      "second_half_end": "22:00",
      "second_half_charge": 1500.0,
      "full_day_start": "08:00",
      "full_day_end": "22:00",
      "full_day_charge": 2500.0,
      "booking_charges": 0.0,
      "deposit": 1000.0,
      "slot_duration_mins": 60
    },
    "booked_slots": [
      {
        "start_time": "10:00",
        "end_time": "12:00",
        "status": "Approved"
      }
    ]
  }
  ```

### GET `/parking/api/live-status`
* **Description**: Live summary dashboard of all parking slots (Resident and Visitor slots, alerts).
* **Response (200 OK)**:
  ```json
  {
    "total_slots": 22,
    "occupied_slots": 5,
    "available_slots": 17,
    "resident_total": 15,
    "resident_occupied": 4,
    "resident_available": 11,
    "visitor_total": 5,
    "visitor_occupied": 1,
    "visitor_available": 4,
    "overnight_count": 0,
    "today_entries": 8,
    "today_exits": 4,
    "alerts": [
      {
        "type": "warning",
        "msg": "Visitor vehicle MH12AB1234 has exceeded 4-hour limit."
      }
    ],
    "slots": [
      {
        "id": 1,
        "slot_number": "P1-R01",
        "floor": "P1",
        "parking_type": "Resident",
        "status": "Available",
        "ownership_type": "Own"
      }
    ]
  }
  ```

### GET `/parking/slot/details/<slot_id>`
* **Description**: Returns precise slot status, ownership detail, and active occupant transaction details.
* **Path Parameters**:
  * `slot_id` (int): ID of the slot.
* **Response (200 OK)**:
  ```json
  {
    "slot_number": "P1-R01",
    "floor": "P1",
    "zone": "P1",
    "parking_type": "Resident",
    "status": "Occupied",
    "ownership_type": "Own",
    "assigned_to": "Ranish Shukla",
    "assigned_vehicle": "MH12AB1234",
    "is_occupied": true,
    "vehicle_number": "MH12AB1234",
    "vehicle_type": "Car",
    "entry_time": "03 Jul 2026, 09:15 AM",
    "user_type": "Resident",
    "duration": "2h 30m",
    "owner": "Ranish Shukla",
    "location": "Flat 101 (Tower A)"
  }
  ```

### GET `/parking/api/resident-vehicle/<resident_id>`
* **Description**: Fetches the primary vehicle registration details for a resident profile.
* **Path Parameters**:
  * `resident_id` (int): ID of the Resident.
* **Response (200 OK)**:
  ```json
  {
    "vehicle_number": "MH12AB1234"
  }
  ```

### GET `/visitors/api/analytics-data`
* **Description**: Provides KPIs and aggregates for the VMS dashboard.
* **Query Parameters**:
  * `date_range` (string): `today`, `yesterday`, `last_7_days`, `last_30_days`, `this_month`.
  * `cluster_id` (string/int): Cluster filter value or `"all"`.
  * `tower_id` (string/int): Tower filter value or `"all"`.
* **Response (200 OK)**:
  ```json
  {
    "kpis": {
      "visitors_inside": 2,
      "today_visitors": 15,
      "expected_visitors": 3,
      "awaiting_approval": 0,
      "denied_visitors": 1,
      "completed_visits": 13,
      "delivery_inside": 1,
      "service_inside": 0,
      "frequent_count": 5,
      "avg_approval_time": 2.5,
      "avg_visit_duration": 45.0
    },
    "trend_chart": {
      "labels": ["Mon 28", "Tue 29", "Wed 30", "Thu 01", "Fri 02", "Sat 03", "Sun 04"],
      "total": [8, 12, 10, 15, 14, 22, 15],
      "delivery": [3, 4, 2, 5, 3, 6, 4]
    },
    "category_chart": {
      "labels": ["Guest", "Delivery", "Service Provider", "Daily Help", "Emergency", "Walk-in"],
      "values": [25, 40, 15, 10, 2, 8]
    },
    "peak_chart": {
      "labels": ["06:00", "08:00", "10:00", "12:00", "14:00", "16:00", "18:00", "20:00", "22:00"],
      "values": [2, 10, 15, 8, 4, 18, 22, 6, 2]
    },
    "tower_chart": {
      "labels": ["Tower A", "Tower B"],
      "values": [32, 28]
    }
  }
  ```

### GET `/visitors/api/search-flats`
* **Description**: Typeahead search console endpoint for searching flat numbers or resident names.
* **Query Parameters**:
  * `query` (string, required): Search query term.
* **Response (200 OK)**:
  ```json
  [
    {
      "resident_id": 5,
      "resident_name": "Ranish Shukla",
      "resident_mobile": "9876543210",
      "flat_id": 101,
      "flat_number": "101",
      "tower_id": 1,
      "tower_name": "Tower A",
      "cluster_id": 1,
      "cluster_name": "Cluster Alpha"
    }
  ]
  ```

### GET `/visitors/api/poll-pending-approvals`
* **Description**: Polling endpoint used by the resident's mobile dashboard to fetch active visitor requests ringing their flat.
* **Response (200 OK)**:
  ```json
  [
    {
      "entry_id": 204,
      "visitor_name": "John Doe",
      "visitor_mobile": "9876543210",
      "visitor_type": "Guest",
      "purpose": "Meeting",
      "company": "N/A",
      "vehicle": "MH12AB1234",
      "flat": "101",
      "photo_url": "/static/uploads/visitor_pics/visitor_204.jpg",
      "is_ringing": true,
      "timeout_remaining": 12
    }
  ]
  ```

### POST `/visitors/api/action-approval/<entry_id>`
* **Description**: Submits the resident's approval or rejection action for a pending visitor entry request.
* **CSRF Protection**: Exempt
* **Path Parameters**:
  * `entry_id` (int): ID of the visitor entry.
* **Post Parameters (Form Data)**:
  * `action` (string, required): `Approve`, `Approve Limit`, or `Reject`.
  * `time_limit` (int, optional): Expiry limit in minutes for the approval.
  * `remarks` (string, optional): Text explanation/remarks.
* **Response (200 OK)**:
  ```json
  {
    "success": true,
    "message": "Action recorded successfully."
  }
  ```

### GET `/visitors/api/poll-status/<entry_id>`
* **Description**: Polling endpoint for the security gate console to check if the resident has actioned the pending entry.
* **Path Parameters**:
  * `entry_id` (int): ID of the entry.
* **Response (200 OK)**:
  ```json
  {
    "entry_id": 204,
    "status": "Checked In",
    "approval_time": "15:42:01"
  }
  ```

### POST `/visitors/api/verify-pass`
* **Description**: Validates a pre-approved QR pass code or OTP code presented at the gate and triggers immediate check-in.
* **CSRF Protection**: Exempt
* **Post Parameters (Form Data)**:
  * `code` (string, required): QR Token value or OTP string.
* **Response (200 OK - Valid Pass)**:
  ```json
  {
    "success": true,
    "message": "Verified Pass for John Doe! Checked In. Assigned Parking: P1-V01."
  }
  ```
* **Response (400 Bad Request - Invalid/Expired Pass)**:
  ```json
  {
    "success": false,
    "message": "Invalid or expired gate pass."
  }
  ```

### GET `/reports/api/analytics-data`
* **Description**: Returns analytical data for reports including booking status distributions, trends, weekday/weekend splits, and facility performance.
* **Query Parameters**:
  * `start_date` (string, optional): `YYYY-MM-DD`.
  * `end_date` (string, optional): `YYYY-MM-DD`.
  * `tower_id` (int, optional): Tower filter ID.
  * `facility_id` (int, optional): Facility filter ID.
  * `pane` (string): Active UI tab (e.g. `pane-recent-bookings`).
* **Response (200 OK)**:
  ```json
  {
    "summary": {
      "total_bookings": 105,
      "approved_bookings": 80,
      "pending_bookings": 10,
      "cancelled_bookings": 15,
      "completed_bookings": 75,
      "total_residents": 140,
      "new_members": 2,
      "most_booked_facility": "Gym",
      "least_booked_facility": "Clubhouse",
      "utilization_rate": 76.19
    },
    "trends": [],
    "peak_hours": [],
    "weekday_weekend": {},
    "status_distribution": {
      "Approved": 5,
      "Pending": 10,
      "Cancelled": 15,
      "Rejected": 0,
      "Completed": 75
    },
    "facility_performance": [],
    "recent_bookings": [],
    "top_users": [],
    "revenue_summary": [],
    "insights": []
  }
  ```

### POST `/api/demo-enquiry`
* **Description**: Public endpoint for requesting a platform demo.
* **CSRF Protection**: Exempt
* **Post Parameters (Form Data)**:
  * `society_name` (string, required)
  * `society_type` (string, required)
  * `towers_count` (int, required)
  * `flats_count` (int, required)
  * `contact_person` (string, required)
  * `designation` (string, required)
  * `mobile` (string, required)
  * `email` (string, required)
  * `city` (string, required)
  * `state` (string, required)
  * `current_system` (string, optional)
  * `preferred_date_time` (string, optional)
  * `message` (string, optional)
* **Response (200 OK)**:
  ```json
  {
    "success": true,
    "message": "Your demo enquiry has been submitted successfully!"
  }
  ```

### POST `/masters/users/reset-password/<id>`
* **Description**: Resets a user's password and returns a newly generated temporary password to be displayed to the administrator.
* **Path Parameters**:
  * `id` (int): User ID.
* **Response (200 OK)**:
  ```json
  {
    "success": true,
    "username": "society_admin",
    "temp_password": "Admin9852"
  }
  ```
