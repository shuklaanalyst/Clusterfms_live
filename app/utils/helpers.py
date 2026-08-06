import re

def sort_towers(towers):
    """
    Sorts a list of Tower objects, dicts, or tuples by name using T1..T12 numerical order.
    """
    def get_name(item):
        if hasattr(item, 'name'):
            return item.name
        elif isinstance(item, dict) and 'name' in item:
            return item['name']
        elif isinstance(item, tuple) and len(item) == 2:
            return item[1]
        return str(item)

    def sort_key(item):
        name = get_name(item)
        # Match T followed by one or more digits (e.g. T1, T12)
        match = re.match(r'^T(\d+)$', name, re.IGNORECASE)
        if match:
            return (0, int(match.group(1)))
        return (1, name.lower())

    return sorted(towers, key=sort_key)


def validate_indian_vehicle_number(number_str):
    if not number_str:
        return False
    # Normalize: strip spaces, hyphens, and convert to uppercase
    num = re.sub(r'[\s\-]', '', number_str).upper()
    
    # If "NA", it is valid
    if num == 'NA':
        return True
        
    # Standard format: State(2) + RTO(1-2 digits) + Series(0-3 letters) + Number(1-4 digits)
    # e.g., MH12AB1234, DL3C1234, KA011234, TS09EPA1234, etc.
    standard_pattern = r'^[A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{1,4}$'
    if re.match(standard_pattern, num):
        return True
        
    # BH Series format: Year(2) + BH + Number(4) + Series(2 letters)
    # e.g., 21BH1234AA, 22BH7890AA, etc.
    bh_pattern = r'^[0-9]{2}BH[0-9]{4}[A-Z]{2}$'
    if re.match(bh_pattern, num):
        return True
    
    # General fallback: accept any alphanumeric string that is at least 4 chars
    # This covers edge cases like temporary registrations, diplomatic plates, etc.
    general_pattern = r'^[A-Z0-9]{4,15}$'
    if re.match(general_pattern, num):
        return True
        
    return False


def upload_file(file_obj, filename, subfolder=None):
    """
    Uploads a file object to Google Drive if configured, falling back to local file storage.
    
    Args:
        file_obj: The file-like object containing file data.
        filename (str): The name of the file to save.
        subfolder (str, optional): Subfolder for local storage fallback (e.g., 'profile_pics').
        
    Returns:
        str: The URL or path to access the file.
    """
    import os
    import json
    from flask import current_app
    from app.models import AppSetting
    
    # 1. Try to read Google Drive config from AppSetting table or Environment
    sa_json = None
    folder_id = None
    
    try:
        # Check environment variables first
        sa_json = os.environ.get('GOOGLE_DRIVE_SA_JSON')
        folder_id = os.environ.get('GOOGLE_DRIVE_FOLDER_ID')
        
        # Fallback to database AppSetting if not in environment
        if not sa_json:
            row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_gdrive_sa_json', tenant_id=None).first()
            if row:
                sa_json = row.value
        if not folder_id:
            row = AppSetting.query.execution_options(skip_tenant_filter=True).filter_by(key='backup_gdrive_folder_id', tenant_id=None).first()
            if row:
                folder_id = row.value
    except Exception:
        pass
        
    # 2. If Google Drive is configured, upload to Google Drive
    if sa_json:
        try:
            from google.oauth2 import service_account
            from googleapiclient.discovery import build
            from googleapiclient.http import MediaIoBaseUpload
            import io
            
            service_account_info = json.loads(sa_json)
            credentials = service_account.Credentials.from_service_account_info(
                service_account_info,
                scopes=["https://www.googleapis.com/auth/drive.file", "https://www.googleapis.com/auth/drive"]
            )
            service = build("drive", "v3", credentials=credentials)
            
            # Read file stream into memory
            file_data = file_obj.read()
            if hasattr(file_obj, 'seek'):
                file_obj.seek(0)
                
            fh = io.BytesIO(file_data)
            media = MediaIoBaseUpload(fh, mimetype="application/octet-stream", resumable=True)
            
            file_metadata = {
                "name": filename,
                "parents": [folder_id] if folder_id else []
            }
            
            uploaded_file = service.files().create(
                body=file_metadata,
                media_body=media,
                fields="id, webViewLink"
            ).execute()
            
            file_id = uploaded_file.get("id")
            if file_id:
                # Make the file publicly viewable
                try:
                    user_permission = {
                        'type': 'anyone',
                        'role': 'reader',
                    }
                    service.permissions().create(
                        fileId=file_id,
                        body=user_permission,
                        fields='id',
                    ).execute()
                except Exception:
                    pass
                gdrive_url = f"https://drive.google.com/uc?export=view&id={file_id}"
                try:
                    from app.models import db, CacheEntry
                    from datetime import datetime, UTC, timedelta
                    expires_at_dt = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=3650)
                    cache_key = f"gdrive_file:{subfolder}/{filename}" if subfolder else f"gdrive_file:{filename}"
                    db_entry = CacheEntry(key=cache_key, value=json.dumps(gdrive_url), expires_at=expires_at_dt)
                    db.session.add(db_entry)
                    db.session.commit()
                except Exception:
                    pass
                
                if subfolder:
                    return f"uploads/{subfolder}/{filename}"
                return f"uploads/{filename}"
        except Exception as e:
            print(f"Google Drive Upload failed, falling back to local: {e}")
            
    # 3. Fallback: Save locally
    upload_folder = current_app.config.get('UPLOAD_FOLDER')
    if not upload_folder:
        upload_folder = os.path.join(current_app.root_path, 'static', 'uploads')
        
    if subfolder:
        dest_dir = os.path.join(upload_folder, subfolder)
    else:
        dest_dir = upload_folder
        
    os.makedirs(dest_dir, exist_ok=True)
    filepath = os.path.join(dest_dir, filename)
    
    if hasattr(file_obj, 'save'):
        file_obj.save(filepath)
    else:
        with open(filepath, 'wb') as f:
            f.write(file_obj.read() if hasattr(file_obj, 'read') else file_obj)
            
    if subfolder:
        return f"uploads/{subfolder}/{filename}"
    return f"uploads/{filename}"
