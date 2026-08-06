import os
import pymysql
import json

def get_db_credentials():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    env_path = os.path.join(base_dir, '.env')
    creds = {
        'DB_HOST': '127.0.0.1',
        'DB_PORT': 3306,
        'DB_USER': 'root',
        'DB_PASS': 'root',
        'DB_NAME': 'clusterfms_local'
    }
    if os.path.exists(env_path):
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                if '=' in line:
                    k, v = line.split('=', 1)
                    creds[k.strip()] = v.strip().strip('"').strip("'")
    return creds

def restore():
    creds = get_db_credentials()
    backup_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backups', 'backup_tidb_20260727_095531.sql')
    if not os.path.exists(backup_file):
        print(f"Error: Backup file not found at {backup_file}")
        return

    print(f"Connecting to database {creds['DB_NAME']} at {creds['DB_HOST']}...")
    try:
        connection = pymysql.connect(
            host=creds['DB_HOST'],
            port=int(creds['DB_PORT']),
            user=creds['DB_USER'],
            password=creds['DB_PASS'],
            autocommit=True
        )
    except Exception as e:
        print(f"Failed to connect to database server: {e}")
        return
    
    with connection.cursor() as cursor:
        try:
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS {creds['DB_NAME']}")
            cursor.execute(f"USE {creds['DB_NAME']}")
        except Exception as e:
            print(f"Failed to initialize database {creds['DB_NAME']}: {e}")
            connection.close()
            return
            
        print("Reading SQL backup file...")
        with open(backup_file, 'r', encoding='utf-8') as f:
            sql_content = f.read()
        
        # Split statements by ; (ignoring semicolons inside strings)
        statements = []
        current_stmt = []
        in_string = False
        escape = False
        quote_char = None
        
        for char in sql_content:
            current_stmt.append(char)
            if escape:
                escape = False
                continue
            if char == '\\':
                escape = True
                continue
            if char in ("'", '"'):
                if not in_string:
                    in_string = True
                    quote_char = char
                elif char == quote_char:
                    in_string = False
                    quote_char = None
            elif char == ';' and not in_string:
                statements.append(''.join(current_stmt).strip())
                current_stmt = []
                
        if current_stmt:
            stmt = ''.join(current_stmt).strip()
            if stmt:
                statements.append(stmt)
        
        print(f"Parsed {len(statements)} SQL statements. Executing...")
        executed_count = 0
        error_count = 0
        for stmt in statements:
            if not stmt or stmt.startswith('--'):
                continue
            try:
                cursor.execute(stmt)
                executed_count += 1
            except Exception as e:
                # Log execution exceptions but proceed to complete the restore
                print(f"Statement execution warning: {e} | SQL snippet: {stmt[:60]}...")
                error_count += 1
                
        print(f"Restoration completed. Executed {executed_count} statements successfully, {error_count} warnings/errors.")
    
    connection.close()

if __name__ == '__main__':
    restore()
