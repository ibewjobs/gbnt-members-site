"""Rename the site from "Gold Bar Nature Trails" to "GBNT Working Group" on databases
created before the name became editable. Only renames what still has the old name,
so anything already changed in the editor is left alone."""
from django.db import migrations

OLD, NEW = "Gold Bar Nature Trails", "GBNT Working Group"


def rename(apps, schema_editor):
    Site = apps.get_model("wagtailcore.Site")
    HomePage = apps.get_model("pages.HomePage")
    Revision = apps.get_model("wagtailcore.Revision")

    Site.objects.filter(site_name=OLD).update(site_name=NEW)
    for home in HomePage.objects.filter(title=OLD):
        home.title = NEW
        if home.draft_title == OLD:
            home.draft_title = NEW
        home.save(update_fields=["title", "draft_title"])
        # Keep saved drafts in step, or the next edit in the editor would bring back the old title
        for rev in Revision.objects.filter(object_id=str(home.pk)):
            changed = False
            for key in ("title", "draft_title"):
                if rev.content.get(key) == OLD:
                    rev.content[key] = NEW
                    changed = True
            if changed:
                rev.save(update_fields=["content"])


class Migration(migrations.Migration):
    dependencies = [("pages", "0003_newspage_image")]
    operations = [migrations.RunPython(rename, migrations.RunPython.noop)]
