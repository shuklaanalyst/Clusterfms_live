---
name: restrict-developer-files
description: Prevents modification of any developer-related files in the Clubhouse Cluster FMS application unless explicitly instructed.
---

# Restrict Developer Files Modification

> [!IMPORTANT]
> **DO NOT TOUCH DEVELOPER PORTAL FILES**
> Under no circumstances should you modify, delete, or rewrite any files or code blocks related to the Developer portal or Sub-Developer system unless the user has explicitly requested it in the prompt.

## Affected Resources
1. **Developer Routes**: `app/routes/developer.py`
2. **Developer Templates**: All HTML files in `app/templates/developer/`
3. **Developer Models & Session Logic**: Any fields in `User` related to developer permissions (like `developer_permissions`) or custom developer session handling in `app/__init__.py` or `app/routes/auth.py`.

## Enforcement
* If a requested change impacts the developer portal or its associated templates/routes, stop and ask the user for explicit confirmation before making any edits.
