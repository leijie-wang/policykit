"""Read the engine's automatic execution records from a shell.

The same information the coding agent gets over HTTP, available to whoever is
looking at a deployment that is not doing what the policy says it should.
"""
from django.core.management.base import BaseCommand

from policyengine import diagnostics
from policyengine.models import Policy


class Command(BaseCommand):
    help = "Show why policies failed, or did not fire, most recent first"

    def add_arguments(self, parser):
        parser.add_argument("--policy", type=int, help="Policy id")
        parser.add_argument("--run", help="Run uuid")
        parser.add_argument(
            "--status", choices=["ok", "error", "skipped"], help="Filter by outcome"
        )
        parser.add_argument(
            "--phase",
            choices=["event", "callback", "install", "match"],
            help="Filter by what the engine was doing",
        )
        parser.add_argument("--failures", action="store_true", help="Errors only")
        parser.add_argument(
            "--since", help="ISO-8601 timestamp; show what happened after it, oldest first"
        )
        parser.add_argument(
            "--oldest-first", action="store_true", help="Tail forward instead of newest first"
        )
        parser.add_argument("--limit", type=int, default=20)

    def handle(self, *args, **options):
        policy = (
            Policy.objects.filter(pk=options["policy"]).first()
            if options["policy"]
            else None
        )
        if options["policy"] and not policy:
            self.stderr.write(f"No policy {options['policy']}")
            return
        since = None
        if options["since"]:
            from django.utils import timezone as tz
            from django.utils.dateparse import parse_datetime

            since = parse_datetime(options["since"])
            if since is None:
                self.stderr.write("--since must be an ISO-8601 timestamp")
                return
            if tz.is_naive(since):
                since = tz.make_aware(since)
        rows = diagnostics.report(
            policy=policy,
            run=options["run"] or None,
            since=since,
            oldest_first=options["oldest_first"],
            status="error" if options["failures"] else options["status"],
            phase=options["phase"],
            limit=options["limit"],
        )
        if not rows:
            self.stdout.write("No diagnostics recorded for that selection.")
            return
        for row in rows:
            head = (
                f"{row['at'][:19]}  policy {row['policy']} ({row['policy_name']})"
                f"  rev {row['revision']}  {row['phase']}/{row['status']}"
            )
            self.stdout.write(self.style.MIGRATE_HEADING(head))
            if row["handler"]:
                took = f"  [{row['duration_ms']}ms]" if row["duration_ms"] is not None else ""
                self.stdout.write(f"  handler: {row['handler']}{took}")
            if row["run"]:
                self.stdout.write(f"  run: {row['run']}")
            if row["traceback"]:
                for line in row["traceback"].splitlines():
                    self.stdout.write(self.style.ERROR(f"  {line}"))
            elif row["error"]:
                self.stdout.write(self.style.ERROR(f"  {row['error']}"))
            failed = row["detail"].get("failed")
            if failed:
                self.stdout.write(
                    f"  did not fire: {failed['field']} "
                    f"{failed['operator']} {failed['expected']!r}, "
                    f"event had {failed['actual']!r}"
                    + ("" if failed["present"] else " (field absent)")
                )
            self.stdout.write("")
