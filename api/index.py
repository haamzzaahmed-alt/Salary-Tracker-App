import sys
from pathlib import Path

ROOT_DIR = str(Path(__file__).resolve().parent.parent)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from web_app import SalaryAppHTTPHandler


class handler(SalaryAppHTTPHandler):
    """Vercel serverless Python entrypoint."""
    pass
