from __future__ import absolute_import, unicode_literals
# Use this checkout's reproducible gateway source without modifying a shared venv.
from pathlib import Path
import sys
_gateway_source = Path(__file__).resolve().parents[2] / "vendor" / "metagov"
if _gateway_source.is_dir():
    sys.path.insert(0, str(_gateway_source))


# This will make sure the app is always imported when
# Django starts so that shared_task will use this app.
from .celery import app as celery_app

__all__ = ('celery_app',)