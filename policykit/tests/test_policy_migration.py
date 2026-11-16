"""Forward migration tests use their own database; no backwards destructive migration."""
import os
from pathlib import Path
import subprocess
import sys
import uuid
from urllib.parse import quote
from unittest import skipUnless
from django.db import connection
from django.test import TransactionTestCase


@skipUnless(
    connection.vendor == "postgresql",
    "The historical PolicyKit migrations require PostgreSQL",
)
class PolicyMigrationTests(TransactionTestCase):
    def test_existing_policy_and_agent_data_survive(self):
        db = connection.settings_dict
        name = "test_script_migration_" + uuid.uuid4().hex[:12]
        with connection.cursor() as cursor:
            cursor.execute(
                "CREATE DATABASE "
                + connection.ops.quote_name(name)
                + " TEMPLATE template0 ENCODING 'UTF8'"
            )
        try:
            credentials = quote(db.get("USER") or "", safe="")
            if db.get("PASSWORD"):
                credentials += ":" + quote(db["PASSWORD"], safe="")
            env = {
                **os.environ,
                "DJANGO_SETTINGS_MODULE": "policykit.local_settings",
                "POLICYKIT_AGENT_LIVE_ENABLED": "0",
                "POLICYKIT_LOCAL_DATABASE_URL": f'postgres://{credentials}@{db.get("HOST") or "localhost"}:{db.get("PORT") or 5432}/{name}',
            }
            result = subprocess.run(
                [
                    sys.executable,
                    str(
                        Path(__file__).with_name("fixtures")
                        / "migrate_script_policy.py"
                    ),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)
        finally:
            with connection.cursor() as cursor:
                cursor.execute("DROP DATABASE " + connection.ops.quote_name(name))
