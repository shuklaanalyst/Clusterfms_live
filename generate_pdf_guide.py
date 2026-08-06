# -*- coding: utf-8 -*-
"""
Automated PDF User Guide Generator for Custom API Connection Profiles.
Uses ReportLab to build a professional multi-page manual.
"""
import os
import sys
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether
from reportlab.pdfgen import canvas

class NumberedCanvas(canvas.Canvas):
    """
    Two-pass canvas to dynamically compute and render total page count
    and header/footer branding on all pages except the cover sheet.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_decorations(num_pages)
            super().showPage()
        super().save()

    def draw_page_decorations(self, page_count):
        # Suppress decorations on the cover page
        if self._pageNumber == 1:
            return
            
        self.saveState()
        self.setFont("Helvetica-Bold", 8)
        self.setFillColor(colors.HexColor("#1e293b"))
        
        # Header text
        self.drawString(54, 750, "CLUBHOUSE CLUSTER FMS  |  DEVICE INTEGRATION GUIDE")
        
        # Header line
        self.setStrokeColor(colors.HexColor("#cbd5e1"))
        self.setLineWidth(0.5)
        self.line(54, 742, 558, 742)
        
        # Footer text
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#64748b"))
        self.drawString(54, 36, "CONFIDENTIAL  |  System Configuration Documentation")
        
        # Page Numbers
        page_str = f"Page {self._pageNumber} of {page_count}"
        self.drawRightString(558, 36, page_str)
        
        # Footer line
        self.line(54, 48, 558, 48)
        self.restoreState()

def build_pdf(filename="Custom_API_Profiles_User_Guide.pdf"):
    # Target page layout margins: 54 pt (0.75 in) top/bottom/sides
    doc = SimpleDocTemplate(
        filename,
        pagesize=letter,
        leftMargin=54,
        rightMargin=54,
        topMargin=72,
        bottomMargin=72
    )

    styles = getSampleStyleSheet()
    
    # Custom palette
    c_primary = colors.HexColor("#1e293b")
    c_secondary = colors.HexColor("#2563eb")
    c_dark = colors.HexColor("#0f172a")
    c_text = colors.HexColor("#334155")
    c_bg_light = colors.HexColor("#f8fafc")
    c_border = colors.HexColor("#e2e8f0")

    # Custom paragraph style overrides
    styles.add(ParagraphStyle(
        name='CoverTitle',
        fontName='Helvetica-Bold',
        fontSize=28,
        leading=34,
        textColor=c_primary,
        alignment=1, # Center
        spaceAfter=15
    ))

    styles.add(ParagraphStyle(
        name='CoverSubtitle',
        fontName='Helvetica',
        fontSize=13,
        leading=18,
        textColor=c_secondary,
        alignment=1, # Center
        spaceAfter=120
    ))

    styles.add(ParagraphStyle(
        name='GuideHeading1',
        fontName='Helvetica-Bold',
        fontSize=18,
        leading=22,
        textColor=c_primary,
        spaceBefore=22,
        spaceAfter=12,
        keepWithNext=True
    ))

    styles.add(ParagraphStyle(
        name='GuideHeading2',
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=17,
        textColor=c_secondary,
        spaceBefore=14,
        spaceAfter=8,
        keepWithNext=True
    ))

    styles.add(ParagraphStyle(
        name='GuideHeading3',
        fontName='Helvetica-Bold',
        fontSize=10.5,
        leading=14,
        textColor=c_dark,
        spaceBefore=10,
        spaceAfter=6,
        keepWithNext=True
    ))

    styles.add(ParagraphStyle(
        name='GuideBody',
        fontName='Helvetica',
        fontSize=9.5,
        leading=14,
        textColor=c_text,
        spaceAfter=8
    ))

    styles.add(ParagraphStyle(
        name='GuideBodyBold',
        fontName='Helvetica-Bold',
        fontSize=9.5,
        leading=14,
        textColor=c_dark,
        spaceAfter=8
    ))

    styles.add(ParagraphStyle(
        name='GuideCode',
        fontName='Courier',
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#0f172a"),
        backColor=c_bg_light,
        borderColor=c_border,
        borderWidth=0.5,
        borderPadding=8,
        spaceAfter=12
    ))

    styles.add(ParagraphStyle(
        name='GuideCallout',
        fontName='Helvetica',
        fontSize=9,
        leading=13.5,
        textColor=colors.HexColor("#1e3a8a"),
        backColor=colors.HexColor("#eff6ff"),
        borderColor=colors.HexColor("#bfdbfe"),
        borderWidth=0.5,
        borderPadding=10,
        spaceAfter=12
    ))

    story = []

    # ==========================================
    # COVER PAGE
    # ==========================================
    story.append(Spacer(1, 120))
    story.append(Paragraph("Clubhouse Cluster FMS", styles['CoverSubtitle']))
    story.append(Paragraph("Custom API Connection Profiles", styles['CoverTitle']))
    story.append(Paragraph("A Step-by-Step Device Integration Manual for Operations Managers & Administrators", styles['CoverSubtitle']))
    story.append(Spacer(1, 100))

    # Meta table
    meta_data = [
        [Paragraph("<b>Document Version:</b> v2.0", styles['GuideBody']), Paragraph("<b>Scope:</b> Tenant Isolated", styles['GuideBody'])],
        [Paragraph("<b>Target Audience:</b> Non-Technical Admins", styles['GuideBody']), Paragraph("<b>Engine Driver:</b> HTTP REST Requests", styles['GuideBody'])],
        [Paragraph("<b>Author:</b> Device Integration Division", styles['GuideBody']), Paragraph("<b>Date Published:</b> July 2026", styles['GuideBody'])]
    ]
    t_meta = Table(meta_data, colWidths=[250, 250])
    t_meta.setStyle(TableStyle([
        ('ALIGN', (0,0), (-1,-1), 'LEFT'),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('LINEBELOW', (0,0), (-1,-1), 0.5, colors.HexColor("#f1f5f9")),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
        ('TOPPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(t_meta)
    story.append(PageBreak())

    # ==========================================
    # CHAPTER 1: INTRODUCTION
    # ==========================================
    story.append(Paragraph("1. Introduction to Custom API Connection Profiles", styles['GuideHeading1']))
    story.append(Paragraph(
        "Welcome to the Custom API Connection Profile configuration guide. In a modern apartment complex or society environment, "
        "biometric scanners, RFID gate panels, and face recognition cameras register attendance check-ins for residents and staff. "
        "Instead of forcing societies to hire dedicated software developers to integrate different hardware brands, Clubhouse Cluster FMS "
        "provides a <b>Custom API Connection Profile Builder</b>. This builder allows you to map data from any internet-connected device or device cloud "
        "directly into your secure tenant database, using a Postman-like configuration workspace.",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "By configuring a Connection Profile, you define how the FMS application communicates with your physical devices. This is achieved "
        "via two primary communication models:",
        styles['GuideBody']
    ))
    
    flow_data = [
        [Paragraph("<b>Model</b>", styles['GuideBodyBold']), Paragraph("<b>How it Works</b>", styles['GuideBodyBold']), Paragraph("<b>Common Scenario</b>", styles['GuideBodyBold'])],
        [Paragraph("<b>Webhook (Inbound)</b>", styles['GuideBody']), Paragraph("The physical device registers a card swipe or face scan, and pushes a real-time HTTP POST event payload directly to the FMS Webhook link.", styles['GuideBody']), Paragraph("ZKTeco, eSSL, or Dahua cameras pushing real-time check-in notifications.", styles['GuideBody'])],
        [Paragraph("<b>REST API (Outbound)</b>", styles['GuideBody']), Paragraph("The FMS application pulls attendance records at regular intervals or pushes command payloads (e.g. upload new resident fingerprint) to the device cloud endpoint.", styles['GuideBody']), Paragraph("Querying a Cloud SDK for new logs every 10 minutes.", styles['GuideBody'])]
    ]
    t_flow = Table(flow_data, colWidths=[110, 250, 144])
    t_flow.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#f1f5f9")),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#cbd5e1")),
        ('TOPPADDING', (0,0), (-1,-1), 8),
        ('BOTTOMPADDING', (0,0), (-1,-1), 8),
        ('LEFTPADDING', (0,0), (-1,-1), 8),
        ('RIGHTPADDING', (0,0), (-1,-1), 8),
    ]))
    story.append(t_flow)
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 2: STEP-BY-STEP CONFIGURATION GUIDE
    # ==========================================
    story.append(Paragraph("2. Step-by-Step Configuration Guide", styles['GuideHeading1']))
    story.append(Paragraph(
        "To set up a new Connection Profile, navigate to <b>Device Integration</b> in the sidebar and choose <b>API Integration</b>, "
        "then click <b>Add API Profile</b>. Follow this workflow step-by-step:",
        styles['GuideBody']
    ))
    
    steps = [
        "<b>Step 1: Set Profile Metadata</b> - Type a unique name (e.g., 'Main Gate Reader'), choose the protocol (e.g. Webhook), and choose the operational environment (Production/UAT/Development).",
        "<b>Step 2: Define Endpoint</b> - Specify the connection request method (POST, GET, PUT, etc.) and paste the Outbound Base URL.",
        "<b>Step 3: Setup Parameters</b> - Enter Query parameters (appended to URL) or Path variables inside the <b>Params</b> tab.",
        "<b>Step 4: Configure Authentication</b> - Choose your device authentication type (Basic Auth, Bearer Token, API Key) in the <b>Authorization</b> tab.",
        "<b>Step 5: Set Headers</b> - Define custom request headers (such as Content-Type or Accept) inside the <b>Headers</b> tab.",
        "<b>Step 6: Map Fields & Parse Payload</b> - Map your incoming JSON fields to internal FMS database properties (Serial No, Resident ID, etc.) in the <b>Schema & Parser</b> tab.",
        "<b>Step 7: Test & Save</b> - Run a live connection test using the <b>Connection Tester</b> side panel, then check the checkbox if you want to save this profile as a reusable template."
    ]
    for s in steps:
        story.append(Paragraph(f"• {s}", styles['GuideBody']))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 3: EXPLANATION OF EVERY FIELD
    # ==========================================
    story.append(Paragraph("3. Field-by-Field Explanatory Guide", styles['GuideHeading1']))
    story.append(Paragraph(
        "Every field in the Custom API Connection Builder has a specific purpose to ensure secure and valid data transmission:",
        styles['GuideBody']
    ))

    fields_def = [
        ("Profile Name", "A unique descriptor identifying this configuration. Non-technical users should name it based on hardware brand and location (e.g., 'eSSL P1-Gate Fingerprint')."),
        ("Protocol / Interface", "Specifies the software communication protocol. Select <b>REST API</b> for outbound polling APIs, or <b>Webhook</b> if devices push transactions in real-time."),
        ("Profile Environment", "FMS environment boundary. Profiles in <b>Development</b> or <b>UAT</b> will not write data into live production resident tables, shielding production operations."),
        ("Endpoint URL", "The full web address where the connection requests are sent. Must start with http:// or https://."),
        ("Timeout Duration", "The maximum time (in seconds) the application waits for the device to respond before abandoning the request. Recommended default: 10s."),
        ("Retry Limit", "The number of times FMS will re-attempt to send failed logs. Recommended default: 3 retries."),
        ("Schema Mapping paths", "JSON keys mapping. (e.g., if a device reports its serial number as 'device_sn' in the payload, type 'device_sn' in the Serial Number Key Path).")
    ]
    for title, desc in fields_def:
        story.append(Paragraph(f"<b>{title}:</b> {desc}", styles['GuideBody']))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 4: HTTP METHODS
    # ==========================================
    story.append(Paragraph("4. HTTP Methods & When to Use Them", styles['GuideHeading1']))
    story.append(Paragraph(
        "HTTP Methods define the action type executed by the connection profile. Make sure to choose the correct method based on your device manufacturer's specifications:",
        styles['GuideBody']
    ))
    
    methods_data = [
        [Paragraph("<b>HTTP Method</b>", styles['GuideBodyBold']), Paragraph("<b>Action Type</b>", styles['GuideBodyBold']), Paragraph("<b>FMS Integration Use Case</b>", styles['GuideBodyBold'])],
        [Paragraph("<font color='orange'><b>POST</b></font>", styles['GuideBody']), Paragraph("Create / Submit", styles['GuideBody']), Paragraph("Used for pushing check-in events (Webhooks) or adding a resident profile to a device cloud.", styles['GuideBody'])],
        [Paragraph("<font color='green'><b>GET</b></font>", styles['GuideBody']), Paragraph("Fetch / Retrieve", styles['GuideBody']), Paragraph("Used to request current attendance log history from an outbound polling device.", styles['GuideBody'])],
        [Paragraph("<font color='blue'><b>PUT</b></font>", styles['GuideBody']), Paragraph("Complete Update", styles['GuideBody']), Paragraph("Used to overwrite template fingerprints or update entire device settings profiles.", styles['GuideBody'])],
        [Paragraph("<font color='purple'><b>PATCH</b></font>", styles['GuideBody']), Paragraph("Partial Update", styles['GuideBody']), Paragraph("Used to toggle device relay state (e.g. trigger barrier open) or update IP addresses.", styles['GuideBody'])],
        [Paragraph("<font color='red'><b>DELETE</b></font>", styles['GuideBody']), Paragraph("Remove", styles['GuideBody']), Paragraph("Used to wipe user templates or remove resident permissions from a terminal.", styles['GuideBody'])]
    ]
    t_methods = Table(methods_data, colWidths=[90, 110, 304])
    t_methods.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#f8fafc")),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#cbd5e1")),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(t_methods)
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 5: AUTHENTICATION
    # ==========================================
    story.append(Paragraph("5. Authentication Methods & Examples", styles['GuideHeading1']))
    story.append(Paragraph(
        "To prevent unauthorized devices from posting spoofed attendance records, FMS supports multiple secure authentication schemes:",
        styles['GuideBody']
    ))
    
    auth_data = [
        ("Basic Auth", "Requires a simple username and password. FMS compiles this into a base64 string and sends it under the <i>Authorization</i> header. Recommended for local devices behind firewalls."),
        ("Bearer Token", "Uses a static security token string (e.g., JWT). Recommended for secure cloud APIs (ZKTeco BioTime Cloud, Dahua DSS)."),
        ("API Key", "A secret string sent either inside a custom Header key (e.g., 'X-Device-Token') or as a query parameter in the URL. Highly flexible."),
        ("OAuth 2.0", "Uses client credentials to dynamically request access tokens. Best for enterprise integrations.")
    ]
    for auth_type, auth_desc in auth_data:
        story.append(Paragraph(f"<b>• {auth_type}:</b> {auth_desc}", styles['GuideBody']))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 6: HEADERS, PARAMS, BODY
    # ==========================================
    story.append(Paragraph("6. Headers, Query Parameters, and Request Body Explained", styles['GuideHeading1']))
    story.append(Paragraph(
        "Understanding where variables live is critical when setting up integrations. Use this layout to locate them:",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "<b>Headers:</b> Key-value pairs containing metadata about the transaction. E.g., setting <code>Content-Type = application/json</code> "
        "notifies the receiver that the payload is JSON formatted.",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "<b>Query Parameters:</b> Appended after the URL with a <code>?</code> (e.g. <code>/api/logs?limit=50</code>). Best for filtering data.",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "<b>Path Variables:</b> Variables injected directly into URL paths, marked by curly brackets. E.g., <code>/api/devices/{device_id}/logs</code> "
        "automatically substitutes the actual device ID.",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "<b>Request Body:</b> The actual content payload sent in the HTTP request. Typically formatted in JSON, Form Data, or raw XML.",
        styles['GuideBody']
    ))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 7: JSON REQUEST/RESPONSE SAMPLES
    # ==========================================
    story.append(Paragraph("7. JSON Request and Response Examples", styles['GuideHeading1']))
    story.append(Paragraph(
        "A typical incoming JSON Webhook payload from an attendance terminal is formatted as follows:",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "{\n"
        "  \"serial_no\": \"P1-0428-ZK\",\n"
        "  \"resident_id\": 1084,\n"
        "  \"facility_id\": 3,\n"
        "  \"action\": \"check-in\",\n"
        "  \"timestamp\": \"2026-07-17T16:42:00Z\"\n"
        "}",
        styles['GuideCode']
    ))
    story.append(Paragraph(
        "The FMS Webhook server processes this and replies with a clean response body confirming status:",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "{\n"
        "  \"success_status\": \"success\",\n"
        "  \"message\": \"Attendance recorded successfully.\",\n"
        "  \"timestamp\": \"2026-07-17 16:42:01\"\n"
        "}",
        styles['GuideCode']
    ))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 8: AUTHORIZATION HEADER EXAMPLES
    # ==========================================
    story.append(Paragraph("8. Authorization Headers Deep Dive", styles['GuideHeading1']))
    story.append(Paragraph(
        "When FMS compiles your credentials, it injects them into the HTTP Request Headers. Here is what they look like on the wire:",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "<b>Basic Auth raw header structure:</b><br/>"
        "<code>Authorization: Basic YWRtaW46cGFzc3dvcmQxMjM=</code> (where the string is 'admin:password123' in base64).",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "<b>Bearer Token header structure:</b><br/>"
        "<code>Authorization: Bearer secret_token_value_here</code>",
        styles['GuideBody']
    ))
    story.append(Paragraph(
        "<b>API Key header structure:</b><br/>"
        "<code>X-Device-Token: my-secure-api-key-string</code>",
        styles['GuideBody']
    ))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 9: DEVICE SCENARIOS
    # ==========================================
    story.append(Paragraph("9. Common Device Configuration Scenarios", styles['GuideHeading1']))
    
    story.append(Paragraph("Scenario A: Hikvision Face Scanner Webhook", styles['GuideHeading2']))
    story.append(Paragraph(
        "For Hikvision cameras configured to push events, set the protocol in FMS to <b>Webhook</b> and leave the Outbound Base URL blank. "
        "Set the <i>Serial Number Key Path</i> to <code>deviceSerialNo</code> and the <i>Resident ID Key Path</i> to <code>employeeNo</code>. "
        "Configure the Hikvision camera admin panel to send event notifications to <code>https://your-fms-domain.com/api/webhook/{profile_id}</code>.",
        styles['GuideBody']
    ))

    story.append(Paragraph("Scenario B: Outbound Polling of local eSSL Readers", styles['GuideHeading2']))
    story.append(Paragraph(
        "Set the protocol to <b>REST API</b> and method to <b>GET</b>. Set Base URL to the reader IP (e.g. <code>http://192.168.1.201:8000</code>). "
        "In the Params tab, add key <code>logs</code> with value <code>today</code>. This configures FMS to query the local reader's IP directly "
        "every sync cycle.",
        styles['GuideBody']
    ))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 10: API TESTING WALKTHROUGH
    # ==========================================
    story.append(Paragraph("10. API Testing Walkthrough", styles['GuideHeading1']))
    story.append(Paragraph(
        "The connection tester panel allows you to validate configurations without saving. Follow these instructions:",
        styles['GuideBody']
    ))
    
    test_steps = [
        "Fill up the <b>Endpoint URL</b> and select the HTTP method (e.g., POST).",
        "Navigate to the <b>Body tab</b> and fill in a dummy payload or parameters.",
        "Click the <b>Test Connection</b> button on the URL bar.",
        "Observe the <b>Connection Tester viewport</b>. If the connection succeeds, it displays a green status badge (e.g. 200 OK) along with the exact response size and response latency in milliseconds.",
        "Review the response headers and response body text boxes to ensure the device returned valid data."
    ]
    for ts in test_steps:
        story.append(Paragraph(f"<b>Step {test_steps.index(ts) + 1}:</b> {ts}", styles['GuideBody']))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 11: TROUBLESHOOTING & ERRORS
    # ==========================================
    story.append(Paragraph("11. Common Error Codes & Troubleshooting", styles['GuideHeading1']))
    
    err_data = [
        [Paragraph("<b>Status Code</b>", styles['GuideBodyBold']), Paragraph("<b>Root Cause</b>", styles['GuideBodyBold']), Paragraph("<b>Recommended Resolution</b>", styles['GuideBodyBold'])],
        [Paragraph("<b>400 Bad Request</b>", styles['GuideBody']), Paragraph("The device or server rejected your JSON request format.", styles['GuideBody']), Paragraph("Check for syntax errors in your request body template under the Body tab.", styles['GuideBody'])],
        [Paragraph("<b>401 Unauthorized</b>", styles['GuideBody']), Paragraph("Invalid credentials, username, password, or bearer token.", styles['GuideBody']), Paragraph("Verify username, password, and header spelling in the Authorization tab.", styles['GuideBody'])],
        [Paragraph("<b>403 Forbidden</b>", styles['GuideBody']), Paragraph("The device server blocked FMS. Often caused by IP whitelist restrictions.", styles['GuideBody']), Paragraph("Ensure the device cloud allows inbound connections from the FMS server IP.", styles['GuideBody'])],
        [Paragraph("<b>404 Not Found</b>", styles['GuideBody']), Paragraph("The Endpoint URL path does not exist on the device server.", styles['GuideBody']), Paragraph("Double check the spelling of your Base URL and Action Endpoints.", styles['GuideBody'])],
        [Paragraph("<b>500 Internal Error</b>", styles['GuideBody']), Paragraph("The target device controller server crashed or is offline.", styles['GuideBody']), Paragraph("Check device hardware logs or restart the local integration agent.", styles['GuideBody'])],
        [Paragraph("<b>Connection Timeout</b>", styles['GuideBody']), Paragraph("The device did not respond within the allocated time.", styles['GuideBody']), Paragraph("Increase the timeout duration to 20s, or verify the device is powered on.", styles['GuideBody'])]
    ]
    t_err = Table(err_data, colWidths=[90, 200, 214])
    t_err.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#fee2e2")),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#cbd5e1")),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(t_err)
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 12: SECURITY BEST PRACTICES
    # ==========================================
    story.append(Paragraph("12. Security Best Practices", styles['GuideHeading1']))
    
    sec_rules = [
        "<b>Always enforce HTTPS:</b> Never send credentials (Basic Auth, Tokens) over unencrypted HTTP links, as they can be intercepted.",
        "<b>Lock Down Webhook Profiles:</b> Set up unique Custom Header values (like a secret security token) for Webhooks. FMS will reject any incoming data that does not match these headers, preventing spoofed logs.",
        "<b>Least Privilege Credentials:</b> When setting up credentials on Hikvision or ZKTeco servers, create a restricted 'Integration User' with read-only logs access, rather than using the 'Super Admin' credential.",
        "<b>IP Whitelisting:</b> Restrict access on your local networks so that only FMS server IPs can query your physical biometric scanners."
    ]
    for sr in sec_rules:
        story.append(Paragraph(f"<b>✔ {sr}</b>", styles['GuideBody']))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 13: FAQ
    # ==========================================
    story.append(Paragraph("13. Frequently Asked Questions (FAQ)", styles['GuideHeading1']))
    
    faqs = [
        ("Q: I configured everything but attendance logs aren't syncing. What's wrong?",
         "A: Check the <b>Device Logs</b> page under Device Integration in FMS. It records every error message and raw payload. Common issues include serial number mismatch between FMS registration and the webhook payload."),
        ("Q: Can I use one connection profile for 10 different biometric devices?",
         "A: Yes! If they are the same brand (e.g. ZKTeco) and point to the same Webhook receiver link, check the <b>Mark as Reusable Profile Template</b> box. You can then link all 10 devices to this single profile."),
        ("Q: What happens if our internet connection drops?",
         "A: The FMS retry policy kicks in. It will keep re-attempting connection requests based on the <i>Retry Limit</i>. Most modern devices store logs locally and will dump them once the connection is restored.")
    ]
    for q, a in faqs:
        story.append(Paragraph(f"<b>{q}</b>", styles['GuideBodyBold']))
        story.append(Paragraph(a, styles['GuideBody']))
        story.append(Spacer(1, 4))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 14: GLOSSARY
    # ==========================================
    story.append(Paragraph("14. Glossary of API Terminology", styles['GuideHeading1']))
    
    glossary = [
        ("Base URL", "The primary domain name of an API endpoint (e.g., https://api.essl.com)."),
        ("Webhook", "A web-based notification system that sends data instantly when an event occurs."),
        ("Payload", "The actual data body inside an HTTP request or response, usually formatted as JSON."),
        ("Latency", "The time taken for a data packet to travel from FMS to a device and back, measured in milliseconds."),
        ("SSL/TLS", "Cryptographic security protocols that encrypt communication links between FMS and devices.")
    ]
    for term, definition in glossary:
        story.append(Paragraph(f"<b>• {term}:</b> {definition}", styles['GuideBody']))
    story.append(Spacer(1, 10))

    # ==========================================
    # CHAPTER 15: REUSABLE PROFILES
    # ==========================================
    story.append(Paragraph("15. Best Practices for Reusable API Profiles", styles['GuideHeading1']))
    story.append(Paragraph(
        "To keep your integration settings clean and organized, follow these best practices when creating profiles:",
        styles['GuideBody']
    ))
    
    tips = [
        "<b>Use Generic Parameters:</b> Avoid hardcoding device-specific serial numbers or token values inside the URL. Use placeholder tokens like <code>{serial_no}</code> or define them in the <i>Device-Specific Parameters</i> section.",
        "<b>Separate Environments:</b> Create one profile for testing (Development/UAT) and a separate one for live gates (Production). Never mix testing cameras with live billing gates.",
        "<b>Standardized Naming:</b> Establish a standard naming convention across your tenant. Recommended template: <code>[Brand] - [Location] - [Protocol]</code> (e.g., 'ZKTeco - Main Club - Webhook')."
    ]
    for t in tips:
        story.append(Paragraph(f"<b>• {t}</b>", styles['GuideBody']))

    # Build the document
    doc.build(story, canvasmaker=NumberedCanvas)
    print(f"Successfully generated User Guide PDF document: {filename}")

if __name__ == '__main__':
    # Ensure static docs directory exists for the Flask app to serve it
    static_docs_dir = os.path.join("app", "static", "docs")
    os.makedirs(static_docs_dir, exist_ok=True)
    
    # Generate to workspace root
    build_pdf("Custom_API_Profiles_User_Guide.pdf")
    
    # Generate to static docs path
    build_pdf(os.path.join(static_docs_dir, "Custom_API_Profiles_User_Guide.pdf"))
