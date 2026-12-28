from django.db import migrations
from django.db import models


def remove_symmetrical_duplicate_imports(apps, schema_editor):
    connection = schema_editor.connection
    table = schema_editor.quote_name("ontology_model_ontologymodel_imports")
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT id, from_ontologymodel_id, to_ontologymodel_id "
            f"FROM {table} ORDER BY id"
        )
        rows = cursor.fetchall()
        seen_pairs = set()
        to_delete = []
        for row_id, from_id, to_id in rows:
            if str(from_id) == str(to_id):
                continue
            pair = tuple(
                sorted((str(from_id), str(to_id)))
            )
            if pair in seen_pairs:
                to_delete.append(row_id)
            else:
                seen_pairs.add(pair)
        for row_id in to_delete:
            cursor.execute(f"DELETE FROM {table} WHERE id = %s", [row_id])


class Migration(migrations.Migration):

    dependencies = [
        ("ontology_model", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            remove_symmetrical_duplicate_imports,
            migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="ontologymodel",
            name="imports",
            field=models.ManyToManyField(
                blank=True,
                related_name="ontology_model_importers",
                symmetrical=False,
                to="ontology_model.ontologymodel",
                verbose_name="импорты",
            ),
        ),
    ]
