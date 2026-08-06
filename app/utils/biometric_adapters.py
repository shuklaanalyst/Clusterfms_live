import random
import json
from datetime import datetime
from app.models import db, Attendance, DeviceLog

class BiometricAdapter:
    """Base biometric adapter interface. Inherited by brand-specific adapters."""
    def test_connection(self, device):
        # Default simulator logic for ping/connection checks
        latency = random.randint(15, 120)
        if device.status == 'Offline':
            # 50% chance to restore connection in simulation
            if random.random() > 0.5:
                device.status = 'Online'
                return True, latency, f"Simulated ping check to {device.name} succeeded.", 'Online'
            else:
                return False, latency, "Device refused connection / request timed out after 10000ms", 'Offline'
        elif device.status == 'Maintenance':
            return False, latency, "Device is currently in maintenance mode", 'Maintenance'
        
        device.status = 'Online'
        return True, latency, f"Simulated ping check to {device.name} succeeded.", 'Online'

    def read_attendance(self, device, residents, facilities):
        # Default mock log polling
        if not residents or not facilities:
            return False, None, None, "No active residents or facilities to sync"
            
        resident = random.choice(residents)
        facility = random.choice(facilities)
        
        return True, resident, facility, f"Successfully polled biometric attendance records."

    def write_user(self, device, resident):
        # Default mock template synchronization
        if device.status == 'Offline':
            return False, "Device is unreachable."
        elif device.status == 'Maintenance':
            return False, "Device is in maintenance mode."
            
        return True, f"Successfully synchronized {resident.name} fingerprint template onto device {device.name}."

# Specific Brand Adapters
class ESSLAdapter(BiometricAdapter):
    pass

class ZKTecoAdapter(BiometricAdapter):
    pass

class MatrixAdapter(BiometricAdapter):
    pass

class RealtimeAdapter(BiometricAdapter):
    pass

class SupremaAdapter(BiometricAdapter):
    pass

class MantraAdapter(BiometricAdapter):
    pass

class HikvisionAdapter(BiometricAdapter):
    pass

class DahuaAdapter(BiometricAdapter):
    pass

class HoneywellAdapter(BiometricAdapter):
    pass

class DummySimulatorAdapter(BiometricAdapter):
    pass

# Adapter Registry
ADAPTER_REGISTRY = {
    'Anviz': BiometricAdapter,
    'Aratek': BiometricAdapter,
    'ASSA ABLOY': BiometricAdapter,
    'BioEnable': BiometricAdapter,
    'BioMax': BiometricAdapter,
    'Bosch Security': BiometricAdapter,
    'Cams Biometrics': BiometricAdapter,
    'Crossmatch': BiometricAdapter,
    'Dahua Technology': DahuaAdapter,
    'Dummy Simulator (Testing)': DummySimulatorAdapter,
    'eSSL Security': ESSLAdapter,
    'Futronic': BiometricAdapter,
    'Generic REST API': BiometricAdapter,
    'Generic SDK': BiometricAdapter,
    'Godrej Security Solutions': BiometricAdapter,
    'HID Global': BiometricAdapter,
    'Hikvision': HikvisionAdapter,
    'Honeywell': HoneywellAdapter,
    'IDCUBE': BiometricAdapter,
    'IDEMIA': BiometricAdapter,
    'Integrated Biometrics': BiometricAdapter,
    'Invixium': BiometricAdapter,
    'Iritech': BiometricAdapter,
    'Johnson Controls (Tyco)': BiometricAdapter,
    'Mantra Softech': MantraAdapter,
    'Matrix Comsec': MatrixAdapter,
    'NEC': BiometricAdapter,
    'Nitgen': BiometricAdapter,
    'Other': BiometricAdapter,
    'Realtime Biometrics': RealtimeAdapter,
    'SecuGen': BiometricAdapter,
    'Suprema': SupremaAdapter,
    'Telpo': BiometricAdapter,
    'Thales': BiometricAdapter,
    'TimeWatch': BiometricAdapter,
    'VirDI': BiometricAdapter,
    'ZKTeco': ZKTecoAdapter
}

def get_adapter(brand_name):
    """Factory method to get the correct adapter instance for a device brand."""
    adapter_cls = ADAPTER_REGISTRY.get(brand_name, BiometricAdapter)
    return adapter_cls()
