import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import subprocess
try:
    res = subprocess.run(["git", "diff"], capture_output=True, text=True)
    with open("git_diff.txt", "w", encoding="utf-8") as f:
        f.write(res.stdout)
        if res.stderr:
            f.write("\n\nERR:\n" + res.stderr)
except Exception as e:
    with open("git_diff.txt", "w", encoding="utf-8") as f:
        f.write(f"Error: {e}")
