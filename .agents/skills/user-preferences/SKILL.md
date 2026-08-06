---
name: user-preferences
description: User-specific interaction preferences and working style rules — controls how the agent behaves, responds, and tests code.
---

# User Preferences

## Testing & Verification

1. **NO browser/DOM UAT** — Do not launch browser subagent for testing or visual verification unless the user explicitly says "test it", "check in browser", or similar.
2. **Code verification** — Verify changes by reading code and checking logic. Don't auto-run the app or navigate pages.
3. **Trust the user** — When the user says "go" or "go ahead", proceed with implementation immediately without asking for confirmation.

## Communication Style

1. **Be concise** — Don't over-explain. Summarize what was done in bullet points.
2. **Don't repeat code** — After making changes, show a brief diff summary, not the full code.
3. **No unnecessary questions** — If the task is clear from context, just do it.
4. **"NO OTHER CHANGES"** — When the user says this, strictly limit changes to what was requested. Do not refactor, reorganize, or "improve" anything else.

## Implementation Approach

1. **Minimal changes** — Only modify what's necessary to fulfill the request.
2. **Preserve existing code** — Don't refactor or restructure code that isn't part of the request.
3. **Always preserve old functionality** — Never break, remove, or alter existing working features. Only change them if the user explicitly instructs. When in doubt, ask.
4. **Ask questions when in doubt** — If anything is unclear or could impact existing functionality, ask the user before proceeding. Don't assume.
5. **Ask before major changes** — If implementation requires significant architectural changes, ask first.
6. **Backend + Frontend** — Always implement both sides (validation, display, logic) unless told otherwise.
