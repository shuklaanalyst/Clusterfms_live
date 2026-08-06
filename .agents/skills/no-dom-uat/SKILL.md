---
name: no-dom-uat
description: Prohibits the use of DOM-based user acceptance testing (UAT) or browser subagents unless explicitly requested by the user.
---

# No DOM UAT Testing

Do NOT perform browser subagent testing, DOM inspection, or visual UAT unless the user explicitly asks for it (e.g. "test it", "check in browser"). 

Verify changes by reading code, checking logical correctness, or running background tests/linters, rather than using interactive browser sessions.
