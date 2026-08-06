import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

from app import create_app
from flask import url_for

app = create_app()
app.config['TESTING'] = True
app.config['WTF_CSRF_ENABLED'] = False
client = app.test_client()

with app.app_context():
    # Login as Society Admin
    response = client.post('/login', data={
        'username': 'Society Admin',
        'password': 'society123'
    }, follow_redirects=True)
    
    response = client.get('/facilities')
    html = response.get_data(as_text=True)
    
    if 'fa-trash' in html:
        print("DELETE BUTTON FOUND FOR SOCIETY ADMIN!")
        lines = html.split('\n')
        for i, line in enumerate(lines):
            if 'fa-trash' in line:
                print(f"Line {i}: {line}")
    else:
        print("NO DELETE BUTTON FOUND FOR SOCIETY ADMIN.")
