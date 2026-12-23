from django.db import migrations

from sitepages.seeds import seed


def initial(apps, schema_editor):
    seed(apps, schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [("sitepages", "0001_initial")]
    operations = [migrations.RunPython(initial, migrations.RunPython.noop)]
