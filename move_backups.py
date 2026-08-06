import os
import shutil

src = r"d:\Projects\clusterfms\database\backups"
dst = r"d:\Projects\clusterfms\backups"

if os.path.exists(src):
    if not os.path.exists(dst):
        os.makedirs(dst)
    for filename in os.listdir(src):
        shutil.move(os.path.join(src, filename), os.path.join(dst, filename))
    try:
        os.rmdir(src)
    except OSError:
        pass
print("Moved backups.")
