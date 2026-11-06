"""Wagtail: site structure, members-only pages and documents, image serving, editor access."""
import re
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice
from wagtail.documents.models import Document
from wagtail.images.models import Image
from wagtail.images.tests.utils import get_test_image_file
from wagtail.models import Collection

from core import accounts
from core.models import Lot, Member
from pages.models import HomePage, MembersPage, NewsIndexPage, NewsPage

STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
IP = {"HTTP_X_FORWARDED_FOR": "203.0.113.30"}
MEDIA = tempfile.mkdtemp()


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class SiteTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.public_news = NewsIndexPage.objects.get(url_path="/home/news/")
        self.member_news = NewsIndexPage.objects.get(url_path="/home/members/news/")

    # --- helpers ---
    def member_login(self):
        u = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "trail-mix-2026!",
                                                 first_name="Pat", is_active=False)
        m = Member.objects.create(user=u, status=Member.Status.PENDING)
        Lot.objects.create(member=m, number="112")
        accounts.approve(m)
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "pat@example.com",
                                             "auth-password": "trail-mix-2026!"}, **IP)
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        self.client.post("/account/login/", {"login_view-current_step": "token", "token-otp_token": code}, **IP)
        return u

    def staff_login(self):
        u = get_user_model().objects.create_superuser("gbntadmin", "steve@example.com", "correct-horse-9")
        d = TOTPDevice.objects.create(user=u, name="default", confirmed=True)
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "gbntadmin",
                                             "auth-password": "correct-horse-9"}, **IP)
        self.client.post("/account/login/", {"login_view-current_step": "token",
                                             "token-otp_token": str(totp(d.bin_key)).zfill(6)}, **IP)
        return u

    def post(self, index, title, intro=""):
        return index.add_child(instance=NewsPage(title=title, intro=intro))

    # --- structure ---
    def test_starter_structure(self):
        self.assertEqual(HomePage.objects.count(), 1)
        self.assertContains(self.client.get("/"), "Gold Bar Nature Trails")
        self.assertEqual(self.client.get("/news/").status_code, 200)
        self.assertTrue(MembersPage.objects.get().get_view_restrictions().exists())
        self.assertTrue(Collection.objects.get(name="Members only").get_view_restrictions().exists())

    def test_public_post_shows_on_home_and_news(self):
        self.post(self.public_news, "Spring work party", "Bring gloves.")
        self.assertContains(self.client.get("/"), "Spring work party")
        self.assertContains(self.client.get("/news/"), "Bring gloves.")
        self.assertEqual(self.client.get("/news/spring-work-party/").status_code, 200)

    # --- members area ---
    def test_members_area_requires_sign_in(self):
        self.post(self.member_news, "Board minutes posted")
        for url in ["/members/", "/members/news/", "/members/news/board-minutes-posted/"]:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertTrue(r["Location"].startswith("/account/login/?next="), url)

    def test_member_news_never_leaks_to_public_pages(self):
        self.post(self.member_news, "Board minutes posted")
        self.assertNotContains(self.client.get("/"), "Board minutes posted")
        self.assertNotContains(self.client.get("/news/"), "Board minutes posted")

    def test_signed_in_member_sees_members_area(self):
        self.post(self.member_news, "Board minutes posted")
        self.member_login()
        r = self.client.get("/members/")
        self.assertContains(r, "Welcome, Pat")
        self.assertContains(r, "112")
        self.assertContains(r, "Board minutes posted")
        self.assertEqual(self.client.get("/members/news/board-minutes-posted/").status_code, 200)

    def test_approved_member_joins_members_group(self):
        u = self.member_login()
        self.assertTrue(u.groups.filter(name="Members").exists())

    # --- documents ---
    def make_doc(self, collection_name, name="minutes.pdf"):
        col = Collection.objects.get(name=collection_name)
        return Document.objects.create(title="Minutes", collection=col,
                                       file=ContentFile(b"%PDF-1.4 test", name=name))

    def test_members_only_document_needs_sign_in(self):
        doc = self.make_doc("Members only")
        r = self.client.get(doc.url)
        self.assertEqual(r.status_code, 302)
        self.assertIn("/account/login/", r["Location"])
        self.member_login()
        r = self.client.get(doc.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 test")

    def test_public_document_is_public(self):
        doc = self.make_doc("Root", name="rules.pdf")
        self.assertEqual(self.client.get(doc.url).status_code, 200)

    def test_document_files_never_served_from_media(self):
        doc = self.make_doc("Members only")
        self.assertEqual(self.client.get("/media/" + doc.file.name).status_code, 404)

    def test_no_sneaking_documents_through_image_route(self):
        doc = self.make_doc("Members only")
        for trick in ["images/../" + doc.file.name, "images/%2e%2e/" + doc.file.name,
                      "original_images/..%2f" + doc.file.name]:
            r = self.client.get("/media/" + trick)
            self.assertEqual(r.status_code, 404, trick)

    # --- images ---
    def test_images_served(self):
        img = Image.objects.create(title="Trail", file=get_test_image_file())
        self.assertEqual(self.client.get(img.file.url).status_code, 200)
        rendition = img.get_rendition("max-1200x1200")
        self.assertEqual(self.client.get(rendition.url).status_code, 200)

    # --- editor ---
    def test_editor_requires_sign_in(self):
        for url in ["/cms/", "/cms/pages/", "/cms/login/"]:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertTrue(r["Location"].startswith("/account/login/?next=/cms/"), url)

    def test_staff_with_authenticator_reaches_editor(self):
        self.staff_login()
        self.assertEqual(self.client.get("/cms/").status_code, 200)
        self.assertEqual(self.client.get("/cms/pages/").status_code, 200)

    def test_member_emailed_code_never_opens_editor(self):
        u = self.member_login()
        u.is_staff = u.is_superuser = True
        u.save()
        self.assertEqual(self.client.get("/cms/").status_code, 403)

    def test_editor_can_publish_member_post_via_cms(self):
        self.staff_login()
        r = self.client.get(f"/cms/pages/add/pages/newspage/{self.member_news.pk}/")
        self.assertEqual(r.status_code, 200)
