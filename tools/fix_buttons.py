import os
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)
sys.path.append(os.path.join(project_root, 'database'))

import os

files_to_fix = [
    'flats.html',
    'floors.html',
    'residents.html',
    'towers.html'
]

dir_path = r'd:\HTML_DASHBOARD\clubhouse\app\templates\masters'

for file in files_to_fix:
    path = os.path.join(dir_path, file)
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Flats, residents, towers
    new_content = content.replace(
        '<form method="POST" action="{{ url_for(\'masters.delete_',
        '{% if current_user.role == \'SUPER ADMIN\' %}\n                                <form method="POST" action="{{ url_for(\'masters.delete_'
    )
    new_content = new_content.replace(
        '</button>\n                                </form>',
        '</button>\n                                </form>\n                                {% endif %}'
    )
    # Floors is indented slightly differently
    new_content = new_content.replace(
        '<form method="POST" action="{{ url_for(\'masters.delete_floor',
        '{% if current_user.role == \'SUPER ADMIN\' %}\n                            <form method="POST" action="{{ url_for(\'masters.delete_floor'
    )
    new_content = new_content.replace(
        '</button>\n                            </form>',
        '</button>\n                            </form>\n                            {% endif %}'
    )
    
    with open(path, 'w', encoding='utf-8') as f:
        f.write(new_content)
    print(f'Fixed {file}')
