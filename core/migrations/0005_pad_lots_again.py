"""Pad lot numbers typed into the admin before lots were padded on save (174 -> 0174)."""
from django.db import migrations


def forwards(apps, schema_editor):
    Lot = apps.get_model("core", "Lot")
    for lot in Lot.objects.all():
        n = lot.number.strip().upper().replace(" ", "")
        if n.isdigit():
            n = n.zfill(4)
        if n != lot.number:
            if Lot.objects.filter(member_id=lot.member_id, number=n).exists():
                lot.delete()
            else:
                lot.number = n
                lot.save(update_fields=["number"])


class Migration(migrations.Migration):
    dependencies = [("core", "0004_member_announcements_opt_out_and_more")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
