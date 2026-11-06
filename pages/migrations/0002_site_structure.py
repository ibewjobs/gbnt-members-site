"""Starter site structure: Home, public News, a members-only Members area with its own
Member news, a members-only document folder, and a "Members" user group.

Pages are created with explicit tree paths because migrations can't use Wagtail's
tree helpers (the same approach as Wagtail's own project template)."""
import uuid

from django.db import migrations


def create_structure(apps, schema_editor):
    ContentType = apps.get_model("contenttypes.ContentType")
    Page = apps.get_model("wagtailcore.Page")
    Site = apps.get_model("wagtailcore.Site")
    Locale = apps.get_model("wagtailcore.Locale")
    Collection = apps.get_model("wagtailcore.Collection")
    PageViewRestriction = apps.get_model("wagtailcore.PageViewRestriction")
    CollectionViewRestriction = apps.get_model("wagtailcore.CollectionViewRestriction")
    Group = apps.get_model("auth.Group")
    HomePage = apps.get_model("pages.HomePage")
    NewsIndexPage = apps.get_model("pages.NewsIndexPage")
    MembersPage = apps.get_model("pages.MembersPage")

    if HomePage.objects.exists():
        return

    # Remove Wagtail's placeholder "Welcome" page (its Site goes with it)
    page_ct = ContentType.objects.get(app_label="wagtailcore", model="page")
    Page.objects.filter(content_type=page_ct, depth=2).delete()

    locale = Locale.objects.order_by("id").first()

    def ct(model):
        return ContentType.objects.get_or_create(app_label="pages", model=model)[0]

    def make(model, ctname, title, slug, path, numchild, url_path, menu=True, **fields):
        return model.objects.create(
            title=title, draft_title=title, slug=slug, content_type=ct(ctname), path=path,
            depth=len(path) // 4, numchild=numchild, url_path=url_path, live=True,
            show_in_menus=menu, locale=locale, translation_key=uuid.uuid4(), **fields)

    home = make(HomePage, "homepage", "Gold Bar Nature Trails", "home", "00010001", 2, "/home/", menu=False)
    make(NewsIndexPage, "newsindexpage", "News", "news", "000100010001", 0, "/home/news/")
    members = make(MembersPage, "memberspage", "Members", "members", "000100010002", 1, "/home/members/")
    make(NewsIndexPage, "newsindexpage", "Member news", "news", "0001000100020001", 0, "/home/members/news/")

    Site.objects.create(hostname="localhost", port=80, root_page_id=home.pk, is_default_site=True,
                        site_name="Gold Bar Nature Trails")

    # Members area: signed-in users only (covers every page under it)
    PageViewRestriction.objects.create(page_id=members.pk, restriction_type="login")

    # Document folder for member-only files
    root = Collection.objects.get(depth=1)
    folder = Collection.objects.create(name="Members only", path=root.path + "0001", depth=2, numchild=0)
    root.numchild += 1
    root.save()
    CollectionViewRestriction.objects.create(collection_id=folder.pk, restriction_type="login")

    Group.objects.get_or_create(name="Members")


class Migration(migrations.Migration):
    dependencies = [
        ("pages", "0001_initial"),
        ("wagtailcore", "0098_apitoken"),
        ("wagtaildocs", "0014_alter_document_file_size"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(create_structure, migrations.RunPython.noop)]
