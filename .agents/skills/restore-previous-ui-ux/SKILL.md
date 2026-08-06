---
name: restore-previous-ui-ux
description: Restore previous UI/UX version backups for style.css and core Jinja templates.
---

# Restore Previous UI/UX Version

Use this skill when the user asks to "restore previous UI", "revert UI/UX", "undo visual changes", or "go back to the previous design layout".

## Backed Up Files and Target Locations

The following backups are stored in this skill's `backup/` directory and must be copied back to their corresponding repository paths to restore the original state:

1. **Base layout template**:
   - Source: `d:/Projects/clusterfms/.agents/skills/restore-previous-ui-ux/backup/base.html`
   - Destination: `d:/Projects/clusterfms/app/templates/base.html`

2. **Login page template**:
   - Source: `d:/Projects/clusterfms/.agents/skills/restore-previous-ui-ux/backup/login.html`
   - Destination: `d:/Projects/clusterfms/app/templates/login.html`

3. **Check-In Dashboard template**:
   - Source: `d:/Projects/clusterfms/.agents/skills/restore-previous-ui-ux/backup/check_in_dashboard.html`
   - Destination: `d:/Projects/clusterfms/app/templates/attendance/check_in_dashboard.html`

4. **Flats Master page template**:
   - Source: `d:/Projects/clusterfms/.agents/skills/restore-previous-ui-ux/backup/flats.html`
   - Destination: `d:/Projects/clusterfms/app/templates/masters/flats.html`

5. **Residents Master page template**:
   - Source: `d:/Projects/clusterfms/.agents/skills/restore-previous-ui-ux/backup/residents.html`
   - Destination: `d:/Projects/clusterfms/app/templates/masters/residents.html`

6. **Global custom stylesheet**:
   - Source: `d:/Projects/clusterfms/.agents/skills/restore-previous-ui-ux/backup/style.css`
   - Destination: `d:/Projects/clusterfms/app/static/css/style.css`

7. **Parking Slots Master template**:
   - Source: `d:/Projects/clusterfms/.agents/skills/restore-previous-ui-ux/backup/slots.html`
   - Destination: `d:/Projects/clusterfms/app/templates/parking/slots.html`

8. **Resident Dashboard template**:
   - Source: `d:/Projects/clusterfms/.agents/skills/restore-previous-ui-ux/backup/dashboard.html`
   - Destination: `d:/Projects/clusterfms/app/templates/dashboard.html`

## Step-by-Step Restoration Procedure

When the user requests to restore the previous UI/UX design:

1. **Verify Backups Exist**:
   Confirm that all 8 backup files exist in the `backup/` directory of the skill.

2. **Restore Files**:
   Copy the contents of each backup file from the source paths listed above, overwriting the destination files in the codebase using the `write_to_file` tool (with `Overwrite: true`).
   *Note: Do not run terminal command copies; native file writes are more reliable on this host environment.*

3. **Validate Restored Code**:
   Ensure that the restored templates are valid HTML/Jinja2 files and compile successfully when rendered.

4. **Verify Application Correctness**:
   Ensure that the application boots up and renders the original layout with no data loss or broken linkages.
