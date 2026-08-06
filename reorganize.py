import os
import shutil
import glob
import sys

def prepend_to_file(filepath, lines_to_prepend):
    """Prepends lines to a file if they aren't already present."""
    if not os.path.exists(filepath):
        return
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Avoid double prepending if the script is run multiple times
    if "import sys" in content and "project_root" in content:
        return
        
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(lines_to_prepend + "\n" + content)

def main():
    print("Starting Clubhouse FMS Workspace Reorganization...")
    base_dir = os.path.dirname(os.path.abspath(__file__))
    
    # 1. Define target directories
    dirs = {
        'database': os.path.join(base_dir, 'database'),
        'migrations': os.path.join(base_dir, 'database', 'migrations'),
        'utils': os.path.join(base_dir, 'database', 'utils'),
        'tests': os.path.join(base_dir, 'tests'),
        'tools': os.path.join(base_dir, 'tools'),
        'diagnostics': os.path.join(base_dir, 'diagnostics'),
        'inspect': os.path.join(base_dir, 'inspect')
    }
    
    # Create directories
    for name, path in dirs.items():
        if not os.path.exists(path):
            os.makedirs(path)
            print(f"Created directory: {path}")

    # 2. Path injection code blocks
    one_level_up_path = (
        "import os\n"
        "import sys\n"
        "project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
        "sys.path.append(project_root)\n"
        "sys.path.append(os.path.join(project_root, 'database'))\n"
    )
    
    two_levels_up_path = (
        "import os\n"
        "import sys\n"
        "project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
        "sys.path.append(project_root)\n"
        "sys.path.append(os.path.join(project_root, 'database'))\n"
    )

    # 3. File mapping configurations
    # (source_pattern, dest_dir, path_injection_block)
    mappings = [
        # Database Core Files
        ('db_config.py', dirs['database'], one_level_up_path),
        ('db_credentials.py', dirs['database'], None),
        ('schema.sql', dirs['database'], None),
        ('seed.py', dirs['database'], one_level_up_path),
        ('backup.py', dirs['database'], one_level_up_path),
        
        # Relocate SQLite databases to database/ to clean root
        ('app.db', dirs['database'], None),
        ('fms.db', dirs['database'], None),
        
        # Database Migrations
        ('migrate_default_tenant.py', dirs['migrations'], two_levels_up_path),
        ('migrate_legacy_passwords.py', dirs['migrations'], two_levels_up_path),
        ('soft_delete_migration.py', dirs['migrations'], two_levels_up_path),
        
        # Database Utils
        ('check_db.py', dirs['utils'], two_levels_up_path),
        ('inspect_appdb.py', dirs['utils'], two_levels_up_path),
        ('print_superadmin_sql.py', dirs['utils'], two_levels_up_path),
        ('insert_superadmin.py', dirs['utils'], two_levels_up_path),
        ('verify_tenant_isolation.py', dirs['utils'], two_levels_up_path),
        
        # Tests
        ('test_*.py', dirs['tests'], one_level_up_path),
        
        # Miscellaneous Tools
        ('add_analytics.py', dirs['tools'], one_level_up_path),
        ('check_smtp.py', dirs['tools'], one_level_up_path),
        ('check_users.py', dirs['tools'], one_level_up_path),
        ('diag.py', dirs['tools'], one_level_up_path),
        ('dump_roles.py', dirs['tools'], one_level_up_path),
        ('fix_buttons.py', dirs['tools'], one_level_up_path),
        ('fix_tenant_data.py', dirs['tools'], one_level_up_path),
        ('run_git_log.py', dirs['tools'], one_level_up_path),
        
        # Diagnostics/Logs (actively used in app)
        ('*.log', dirs['diagnostics'], None),
        
        # Temporary developer output files (Relocated to 'inspect/' folder as requested)
        ('append_receipt.txt', dirs['inspect'], None),
        ('compiler_errors.txt', dirs['inspect'], None),
        ('db_check_result.txt', dirs['inspect'], None),
        ('db_counts.txt', dirs['inspect'], None),
        ('db_out.txt', dirs['inspect'], None),
        ('demo-login.txt', dirs['inspect'], None),
        ('diag_output.txt', dirs['inspect'], None),
        ('error_log.txt', dirs['inspect'], None),
        ('file_search.txt', dirs['inspect'], None),
        ('form_log.txt', dirs['inspect'], None),
        ('inspect_output.txt', dirs['inspect'], None),
        ('test_write.txt', dirs['inspect'], None),
        ('verify_blossom_db.txt', dirs['inspect'], None),
    ]

    # Process individual file mappings (including wildcards)
    for pattern, dest_dir, injection in mappings:
        search_path = os.path.join(base_dir, pattern)
        for filepath in glob.glob(search_path):
            filename = os.path.basename(filepath)
            
            # Skip Vercel/Flask files and this reorganizer script itself
            if filename in ['reorganize.py', 'run.py', 'requirements.txt', 'gunicorn_config.py']:
                continue
                
            dest_path = os.path.join(dest_dir, filename)
            
            try:
                # Copy file to new destination
                shutil.copy2(filepath, dest_path)
                print(f"Copied: {filename} -> {dest_path}")
                
                # Prepend path resolution injection if it's a Python script
                if injection and filename.endswith('.py'):
                    prepend_to_file(dest_path, injection)
                    print(f"  Injected path resolution code into {filename}")
                
                # Remove original file
                os.remove(filepath)
                print(f"  Removed original: {filename}")
            except Exception as e:
                print(f"Error processing {filename}: {e}", file=sys.stderr)

    # Process db_migrate_*.py specifically to migrations folder
    search_migrations = os.path.join(base_dir, 'db_migrate_*.py')
    for filepath in glob.glob(search_migrations):
        filename = os.path.basename(filepath)
        dest_path = os.path.join(dirs['migrations'], filename)
        try:
            shutil.copy2(filepath, dest_path)
            prepend_to_file(dest_path, two_levels_up_path)
            os.remove(filepath)
            print(f"Moved Migration: {filename} -> {dest_path}")
        except Exception as e:
            print(f"Error moving migration {filename}: {e}", file=sys.stderr)

    # Move backups folder -> database/backups
    backups_src = os.path.join(base_dir, 'backups')
    backups_dest = os.path.join(dirs['database'], 'backups')
    if os.path.exists(backups_src) and os.path.isdir(backups_src):
        try:
            if os.path.exists(backups_dest):
                shutil.rmtree(backups_dest)
            shutil.move(backups_src, backups_dest)
            print(f"Moved directory: backups -> {backups_dest}")
        except Exception as e:
            print(f"Error moving backups folder: {e}", file=sys.stderr)

    # Remove marketing-website directory completely (not required as requested)
    website_src = os.path.join(base_dir, 'marketing-website')
    if os.path.exists(website_src) and os.path.isdir(website_src):
        try:
            shutil.rmtree(website_src)
            print("Removed marketing-website directory completely (not required).")
        except Exception as e:
            print(f"Error removing marketing-website folder: {e}", file=sys.stderr)

    print("\nWorkspace Reorganization Completed Successfully!")
    print("Note: The Flask app layout was preserved to avoid breaking deployment or route logic.")

if __name__ == '__main__':
    main()
