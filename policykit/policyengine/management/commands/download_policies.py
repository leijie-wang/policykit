from django.core.management.base import BaseCommand
from policyengine.models import Policy
from django.utils.text import slugify

import json
import datetime
from pathlib import Path


class Command(BaseCommand):
    help = "Downloads all policies as JSON script definitions"

    def handle(self, *args, **options):
        if Policy.objects.all().count() == 0:
            self.stdout.write(self.style.NOTICE(f"No policies to download."))
            return

        dirname = f"policy_backups/{datetime.datetime.now().isoformat()}"
        Path(dirname).mkdir(parents=True, exist_ok=True)

        print(f"Downloading policies to directory: {dirname}")

        def download(policy):
            prefix = f"{policy.community.pk}_{slugify(policy.community.community_name)}_"
            filename = prefix + slugify(policy.name)
            self.stdout.write(self.style.SUCCESS(f"Saving: {filename}"))
            data = {
                "name": policy.name,
                "description": policy.description,
                "kind": policy.kind,
                "script_code": policy.script_code,
                "action_types": list(policy.action_types.values_list('codename', flat=True)),
            }
            jsonString = json.dumps(data, indent=4)
            jsonFile = open(f"{dirname}/{filename}.json", "w")
            jsonFile.write(jsonString)
            jsonFile.close()

        for policy in Policy.objects.all():
            download(policy)
