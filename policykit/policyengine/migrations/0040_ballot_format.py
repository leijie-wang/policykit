"""Rename Vote.ballot to Vote.ballot_format and say what each format asks for.

"one" and "score" were not names, they were abbreviations: "one" read as a
count and "score" as a noun, and `vote.ballot` sat one letter away from
`vote.ballots`, which are the ballots people cast.
"""
from django.db import migrations, models

RENAMED = {"one": "choose_one", "score": "score_each"}


def to_formats(apps, schema_editor):
    Vote = apps.get_model("policyengine", "Vote")
    for old, new in RENAMED.items():
        Vote.objects.filter(ballot_format=old).update(ballot_format=new)


def to_abbreviations(apps, schema_editor):
    Vote = apps.get_model("policyengine", "Vote")
    for old, new in RENAMED.items():
        Vote.objects.filter(ballot_format=new).update(ballot_format=old)


class Migration(migrations.Migration):

    dependencies = [("policyengine", "0039_scored_ballots")]

    operations = [
        migrations.RenameField(
            model_name="vote", old_name="ballot", new_name="ballot_format"
        ),
        migrations.AlterField(
            model_name="vote",
            name="ballot_format",
            field=models.CharField(
                choices=[("choose_one", "choose_one"), ("score_each", "score_each")],
                default="choose_one",
                max_length=20,
            ),
        ),
        migrations.RunPython(to_formats, to_abbreviations),
    ]
