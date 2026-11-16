from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("webapi", "0001_initial"), ("coding_agent", "0001_move_agent_run")]
    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[migrations.DeleteModel("AgentRun")]
        )
    ]
