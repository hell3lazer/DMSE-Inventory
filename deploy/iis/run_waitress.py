"""Production Waitress WSGI entrypoint for DMSE Inventory behind IIS."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from waitress import serve

BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE_DIR))

env_path = BASE_DIR / '.env'
if env_path.exists():
    load_dotenv(env_path)

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'greaterwms.settings')

from greaterwms.wsgi import application  # noqa: E402


def main() -> None:
    host = os.environ.get('WAITRESS_HOST', '127.0.0.1')
    port = int(os.environ.get('WAITRESS_PORT', '8000'))
    threads = int(os.environ.get('WAITRESS_THREADS', '8'))
    print(f'Starting DMSE Inventory Waitress WSGI server on {host}:{port} (threads={threads})')
    serve(
        application,
        host=host,
        port=port,
        threads=threads,
        url_scheme=os.environ.get('WAITRESS_URL_SCHEME', 'https'),
        trusted_proxy='127.0.0.1',
        trusted_proxy_headers={'x-forwarded-for', 'x-forwarded-proto', 'x-forwarded-host'},
        max_request_body_size=26214400,  # 25 MB
    )


if __name__ == '__main__':
    main()
