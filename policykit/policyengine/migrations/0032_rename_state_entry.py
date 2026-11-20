from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("policyengine", "0031_single_policy")]
    operations = [migrations.RenameModel("PolicyStoreEntry", "StateEntry")]
