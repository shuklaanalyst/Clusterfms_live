---
name: forgot-reset-password-pattern
description: Rule to generate temporary passwords following the role-based random 4-digit pattern during password recovery or reset operations.
---

# Forgot and Reset Password Pattern Rule

This skill ensures that whenever a user request is processed to recover or reset a user's password, the temporary or reset password must follow the role-based random 4-digit pattern.

## Rules to Enforce:

1. **Password Format by Role**:
   - **Super Admin, Admin, and other staff/users**: `Admin@<random_4_digit_number>` (e.g. `Admin@5982`)
   - **Resident / Resident User (`users` role / profile)**: `Resident@<random_4_digit_number>` (e.g. `Resident@1249`)
   - **No Tenant / Global (Developer / Platform level)**: `System@<random_4_digit_number>` (e.g. `System@8430`)

2. **Always Use Random 4-Digit Number**:
   - Always append a random 4-digit number (between 1000 and 9999) using a random generator (e.g. `random.randint(1000, 9999)`).

3. **Consistency**:
   - Ensure the same pattern and email dispatch workflow is used for both **Forgot Password** and **Reset Password** operations.
