from flask_login import current_user
from app.models import db, RoleMenuPermission

# Define the full menu hierarchy
MENUS = {
    'dashboard': {
        'label': 'Dashboard',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': True,
            'Staff': True,
            'users': True
        }
    },
    'master_data': {
        'label': 'Master Data',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': False,
            'users': False
        },
        'children': {
            'master_clusters': {
                'label': 'Clusters',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'master_towers': {
                'label': 'Towers',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'master_flats': {
                'label': 'Flats',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'master_residents': {
                'label': 'Residents',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'master_user_accounts': {
                'label': 'Staff Master',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'master_parking_zones': {
                'label': 'Parking Zones',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            }
        }
    },
    'facility_hub': {
        'label': 'Facility Hub',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': False,
            'users': True
        },
        'children': {
            'facility_list': {
                'label': 'Facilities List',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': True
                }
            },
            'facility_bookings': {
                'label': 'Bookings List',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': True
                }
            },
            'facility_calendar': {
                'label': 'Booking Calendar',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': True
                }
            },
            'facility_membership': {
                'label': 'Membership Requests',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': True
                }
            },
            'facility_ticket_pass': {
                'label': 'Theater',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'Staff': False,
                    'users': True
                }
            },
            'facility_theater_admin': {
                'label': 'Theater Admin Console',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'Staff': False,
                    'users': False
                }
            },
            'facility_qr': {
                'label': 'My QR Codes',
                'defaults': {
                    'SUPER ADMIN': False,
                    'admin': False,
                    'Security Guard': False,
                    'users': True
                }
            },
            'facility_attendance': {
                'label': 'Attendance Logs (Resident)',
                'defaults': {
                    'SUPER ADMIN': False,
                    'admin': False,
                    'Security Guard': False,
                    'users': True
                }
            }
        }
    },
    'directory': {
        'label': 'Directory',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': False,
            'users': True
        },
        'children': {
            'dir_directory': {
                'label': 'Resident Directory',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': True
                }
            },
            'dir_approvals': {
                'label': 'Approvals',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': True
                }
            }
        }
    },
    'visitor_mgmt': {
        'label': 'Visitor Management',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': True,
            'users': True
        },
        'children': {
            'visitor_dashboard': {
                'label': 'Visitor Dashboard',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'visitor_gate': {
                'label': 'Gate Console',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': True,
                    'users': False
                }
            },
            'visitor_resident': {
                'label': 'Resident Panel',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': True
                }
            },
            'visitor_blacklist': {
                'label': 'Blacklisted Visitors',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'visitor_reports': {
                'label': 'Reports',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'visitor_settings': {
                'label': 'Settings',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            }
        }
    },
    'operations': {
        'label': 'Operations',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': False,
            'users': False
        },
        'children': {
            'ops_check_in': {
                'label': 'Check-In Desk',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'ops_qr_scanner': {
                'label': 'Admin QR Scanner',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'ops_qr_manager': {
                'label': 'Resident QR Manager',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'ops_id_cards': {
                'label': 'QR ID Cards',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'ops_attendance': {
                'label': 'Attendance Logs',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            }
        }
    },
    'analysis': {
        'label': 'Analysis',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': False,
            'users': False
        },
        'children': {
            'analysis_revenue': {
                'label': 'Analytics & Revenue',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'analysis_reports': {
                'label': 'Advanced Reports',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            }
        }
    },
    'device_integration': {
        'label': 'Device Integration',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': False,
            'Security Guard': False,
            'users': False
        },
        'children': {
            'device_dashboard': {
                'label': 'Dashboard',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'device_mgmt': {
                'label': 'Device Management',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'device_api': {
                'label': 'API Integration',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'device_api_test': {
                'label': 'Test API',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'device_sync': {
                'label': 'Sync Center',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'device_testing': {
                'label': 'Device Testing',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'device_attendance': {
                'label': 'Attendance Logs',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'device_logs': {
                'label': 'Device Logs',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            },
            'device_settings': {
                'label': 'Settings',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': False,
                    'Security Guard': False,
                    'users': False
                }
            }
        }
    },
    'communication': {
        'label': 'Communication & Support',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': False,
            'users': True
        },
        'children': {
            'comm_notice': {
                'label': 'Notice Board',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': True
                }
            },
            'comm_helpdesk': {
                'label': 'Helpdesk & Support',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': True
                }
            }
        }
    },
    'parking': {
        'label': 'Parking Management',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': True,
            'users': True
        },
        'children': {
            'parking_dashboard': {
                'label': 'Live Dashboard',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': True,
                    'users': False
                }
            },
            'resident_parking_dashboard': {
                'label': 'Resident Dashboard',
                'defaults': {
                    'SUPER ADMIN': False,
                    'admin': False,
                    'Security Guard': False,
                    'users': True
                }
            },
            'parking_slots': {
                'label': 'Parking Slot Master',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'parking_settings': {
                'label': 'Parking Settings',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'parking_reports': {
                'label': 'Parking Reports',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': True,
                    'users': False
                }
            },
            'parking_analytics': {
                'label': 'Parking Analytics',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            }
        }
    },
    'account': {
        'label': 'Account',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': True,
            'Staff': True,
            'users': True
        },
        'children': {
            'acc_history': {
                'label': 'Login History',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': True,
                    'Staff': True,
                    'users': True
                }
            },
            'acc_settings': {
                'label': 'Settings / Change Password',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': True,
                    'Staff': True,
                    'users': True
                }
            }
        }
    },
    'survey_mgmt': {
        'label': 'Surveys',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': False,
            'users': False
        },
        'children': {
            'survey_list': {
                'label': 'Manage Surveys',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            },
            'survey_dashboard': {
                'label': 'Survey Dashboard',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'users': False
                }
            }
        }
    },
    'staff_attendance': {
        'label': 'Staff Attendance',
        'is_parent': True,
        'defaults': {
            'SUPER ADMIN': True,
            'admin': True,
            'Security Guard': True,
            'Staff': True,
            'users': False
        },
        'children': {
            'staff_check_in_out': {
                'label': 'Check In / Check Out',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': True,
                    'Staff': True,
                    'users': False
                }
            },
            'staff_attendance_report': {
                'label': 'Staff Attendance Report',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': True,
                    'Staff': True,
                    'users': False
                }
            },
            'staff_attendance_log': {
                'label': 'Staff Attendance Log',
                'defaults': {
                    'SUPER ADMIN': True,
                    'admin': True,
                    'Security Guard': False,
                    'Staff': False,
                    'users': False
                }
            }
        }
    }
}

# In-memory cache for permissions
_permissions_cache = {}

def clear_permissions_cache():
    global _permissions_cache
    _permissions_cache.clear()

def has_menu_permission(menu_key):
    if not current_user or not current_user.is_authenticated:
        return False
    
    role = current_user.role
    
    # Check cache first
    cache_key = (role, menu_key)
    if cache_key in _permissions_cache:
        return _permissions_cache[cache_key]
    
    # Bulk load all permissions for this role if not already loaded to avoid N+1 queries
    try:
        role_loaded = any(k[0] == role for k in _permissions_cache.keys())
        if not role_loaded:
            all_perms = RoleMenuPermission.query.filter_by(role=role).all()
            for p in all_perms:
                _permissions_cache[(role, p.menu_key)] = p.is_visible
            
            if cache_key in _permissions_cache:
                return _permissions_cache[cache_key]
    except Exception:
        pass

    # Query database for individual key if not found in bulk load or on error
    try:
        permission = RoleMenuPermission.query.filter_by(role=role, menu_key=menu_key).first()
        if permission is not None:
            result = permission.is_visible
        else:
            result = get_default_permission(role, menu_key)
    except Exception:
        # Fallback to default in case DB is not initialized yet
        result = get_default_permission(role, menu_key)
        
    _permissions_cache[cache_key] = result
    return result

def get_default_permission(role, menu_key):
    # Lookup in MENUS dict
    for parent_key, parent_val in MENUS.items():
        if parent_key == menu_key:
            return parent_val['defaults'].get(role, False)
        if 'children' in parent_val:
            for child_key, child_val in parent_val['children'].items():
                if child_key == menu_key:
                    return child_val['defaults'].get(role, False)
    return False
