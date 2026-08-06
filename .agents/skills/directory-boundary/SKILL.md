---
name: directory-boundary
description: Restricts the agent to only operate within the workspace directory and its subfolders, preventing any access to files or resources outside this scope.
---

# Directory Boundary Rule

This skill enforces strict directory and scope containment. The agent must not access, modify, read, or execute anything outside of the current workspace directory.

## Core Rules

1. **No External Directory Access**: Do not perform file reads, writes, or lookups for paths outside the `d:\Projects\cluster_fms_app\app_clusterfms` workspace directory.
2. **Local Command Execution**: Ensure any proposed terminal commands have their working directory (`Cwd`) strictly set within the workspace.
3. **No External Resource Editing**: Do not attempt to read or modify global system files, configuration files, or user data outside this workspace boundary.
4. **Boundary Compliance**: If any task asks for access to external files, ask the user for clarification or remind them of this boundary constraint instead of proceeding.
