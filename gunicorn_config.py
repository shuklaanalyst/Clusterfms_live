import multiprocessing
import os

# WSGI Gunicorn configuration

bind = "0.0.0.0:8000"
workers = multiprocessing.cpu_count() * 2 + 1
worker_class = "gevent" if os.environ.get('USE_GEVENT') else "sync"
timeout = 120
keepalive = 2

errorlog = "-"
accesslog = "-"
loglevel = "info"

# Security controls
limit_request_line = 4094
limit_request_fields = 100
limit_request_field_size = 8190
