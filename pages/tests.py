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
from pages.models import HomePage, MembersPage, NewsIndexPage, NewsPage, SignOn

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
        self.assertContains(self.client.get("/"), "GBNT Working Group")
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
        r = self.client.get("/cms/")
        self.assertNotEqual(r.status_code, 200)
        self.assertEqual(r["Location"], "/account/two_factor/setup/")   # sent to set up the authenticator

    def test_editor_can_publish_member_post_via_cms(self):
        self.staff_login()
        r = self.client.get(f"/cms/pages/add/pages/newspage/{self.member_news.pk}/")
        self.assertEqual(r.status_code, 200)


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class NavigationTests(SiteTests.__base__):
    member_login = SiteTests.member_login
    post = SiteTests.post

    def setUp(self):
        self.public_news = NewsIndexPage.objects.get(url_path="/home/news/")
        self.member_news = NewsIndexPage.objects.get(url_path="/home/members/news/")
        self.members = MembersPage.objects.get()

    def sidebar(self, html):
        html = html.decode()
        start = html.find('<aside class="sidebar">')
        return html[start:html.find("</aside>", start)] if start >= 0 else ""

    def test_top_menu_lists_sections(self):
        html = self.client.get("/").content.decode()
        self.assertIn('href="/news/"', html)
        self.assertIn('href="/members/"', html)

    def test_top_menu_marks_current_section(self):
        self.post(self.public_news, "Spring work party")
        html = self.client.get("/news/spring-work-party/").content.decode()
        self.assertIn('href="/news/" class="active"', html)

    def test_news_sidebar_lists_posts_newest_first(self):
        import datetime
        self.public_news.add_child(instance=NewsPage(title="Older post", date=datetime.date(2026, 1, 1)))
        self.public_news.add_child(instance=NewsPage(title="Newer post", date=datetime.date(2026, 6, 1)))
        side = self.sidebar(self.client.get("/news/").content)
        self.assertIn("Newer post", side)
        self.assertLess(side.index("Newer post"), side.index("Older post"))

    def test_home_featured_banner_off_by_default(self):
        self.post(self.public_news, "Spring work party", "Bring gloves.")
        r = self.client.get("/")
        self.assertNotContains(r, 'class="hero"')
        self.assertContains(r, "Spring work party")        # still listed under Latest news
        self.assertContains(r, "Latest news")
        self.assertEqual(self.sidebar(r.content), "")

    def test_home_featured_banner_when_turned_on(self):
        HomePage.objects.update(show_featured=True, body=[{"type": "paragraph", "value": "<p>Body text here</p>"}])
        self.post(self.public_news, "Spring work party", "Bring gloves.")
        html = self.client.get("/").content.decode()
        self.assertIn('class="hero"', html)
        self.assertIn("Spring work party", html)
        self.assertIn('<h2 class="kicker-heading">Featured</h2>', html)
        self.assertLess(html.index("Body text here"), html.index('class="hero"'))   # banner below the body

    def test_banner_heading_editable_and_removable(self):
        HomePage.objects.update(show_featured=True, featured_heading="This week")
        self.post(self.public_news, "Spring work party")
        self.assertContains(self.client.get("/"), '<h2 class="kicker-heading">This week</h2>', html=True)
        HomePage.objects.update(featured_heading="")
        r = self.client.get("/")
        self.assertNotContains(r, "kicker-heading")
        self.assertContains(r, 'class="hero"')

    def test_members_sidebar_lists_member_posts(self):
        self.post(self.member_news, "Board minutes posted")
        self.member_login()
        side = self.sidebar(self.client.get("/members/").content)
        self.assertIn("Member news", side)
        self.assertIn("Board minutes posted", side)

    def test_group_only_page_hidden_from_sidebar_for_others(self):
        from django.contrib.auth.models import Group
        from wagtail.models import PageViewRestriction
        from pages.models import StandardPage
        board = Group.objects.create(name="Board")
        page = self.members.add_child(instance=StandardPage(title="Board only notes"))
        r = PageViewRestriction.objects.create(page=page, restriction_type="groups")
        r.groups.add(board)
        u = self.member_login()
        self.assertNotIn("Board only notes", self.sidebar(self.client.get("/members/").content))
        u.groups.add(board)
        self.assertIn("Board only notes", self.sidebar(self.client.get("/members/").content))

    def test_signin_pages_have_no_sidebar(self):
        self.assertEqual(self.sidebar(self.client.get("/account/login/").content), "")
        self.assertEqual(self.sidebar(self.client.get("/account/signup/").content), "")


from core.site import lazy_from_email


# Fixed sender for these tests, whatever DEFAULT_FROM_ADDRESS / DEFAULT_FROM_EMAIL the server's .env says
@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA, DEFAULT_FROM_ADDRESS="noreply@gbnt.us",
                   DEFAULT_FROM_EMAIL=lazy_from_email(), SITE_URL="https://gbnt.us")
class SiteNameTests(SiteTests.__base__):
    def rename(self, name):
        from wagtail.models import Site
        Site.objects.filter(is_default_site=True).update(site_name=name)

    def test_default_name(self):
        r = self.client.get("/news/")
        self.assertContains(r, '<a class="brand" href="/">GBNT Working Group</a>', html=True)
        self.assertContains(r, "News · GBNT Working Group</title>")

    def test_name_from_editor_setting_used_everywhere(self):
        self.rename("Trail Friends")
        r = self.client.get("/account/login/")
        self.assertContains(r, '<a class="brand" href="/">Trail Friends</a>', html=True)
        self.assertContains(r, "· Trail Friends</title>")
        from core import accounts
        u = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "x", first_name="Pat", is_active=False)
        m = Member.objects.create(user=u, status=Member.Status.PENDING)
        accounts.approve(m)
        msg = mail.outbox[-1]
        self.assertEqual(msg.subject, "Your Trail Friends account is ready")
        self.assertIn("Trail Friends", msg.body)
        self.assertEqual(str(msg.from_email), "Trail Friends <noreply@gbnt.us>")
        self.assertIn("https://gbnt.us/account/login/", msg.body)

    def test_sign_in_code_subject_and_sender_follow_name(self):
        from django_otp.plugins.otp_email.models import EmailDevice
        self.rename("Trail Friends")
        u = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "x")
        EmailDevice.objects.create(user=u, name="default", confirmed=True).generate_challenge()
        self.assertEqual(mail.outbox[-1].subject, "Your Trail Friends sign-in code")
        self.assertIn("Trail Friends <noreply@gbnt.us>", mail.outbox[-1].message()["From"])

    def test_password_reset_email_uses_name(self):
        self.rename("Trail Friends")
        get_user_model().objects.create_user("pat@example.com", "pat@example.com", "x")
        self.client.post("/account/password/reset/", {"email": "pat@example.com"})
        self.assertEqual(mail.outbox[-1].subject, "Reset your Trail Friends password")

    @override_settings(SITE_URL="https://example.org")
    def test_site_url_setting_used_in_links(self):
        from core import accounts
        u = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "x", first_name="Pat", is_active=False)
        accounts.approve(Member.objects.create(user=u, status=Member.Status.PENDING))
        self.assertIn("https://example.org/account/login/", mail.outbox[-1].body)


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class AppearanceTests(SiteTests.__base__):
    def test_highlight_block_on_home_page(self):
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        HomePage.objects.update(body=[{"type": "highlight", "value": {
            "heading": "Annual meeting Saturday", "text": "<p>Bring your lot number.</p>",
            "link_page": news.pk, "link_url": "", "link_text": "Details"}}])
        html = self.client.get("/").content.decode()
        self.assertIn('class="highlight"', html)
        self.assertIn("Annual meeting Saturday", html)
        self.assertIn("Bring your lot number.", html)
        self.assertIn('href="/news/">Details</a>', html)

    def test_highlight_without_link_has_no_button(self):
        HomePage.objects.update(body=[{"type": "highlight", "value": {
            "heading": "Quiet hours 10pm", "text": "", "link_page": None, "link_url": "", "link_text": ""}}])
        html = self.client.get("/").content.decode()
        section = html[html.index('class="highlight"'):html.index("</section>")]
        self.assertNotIn("btn", section)

    def test_page_glow_off_by_default_and_switchable(self):
        from wagtail.models import Site
        from pages.models import SiteAppearance
        self.assertNotContains(self.client.get("/news/"), '<body class="glow">')
        appearance = SiteAppearance.for_site(Site.objects.get(is_default_site=True))
        appearance.page_glow = True
        appearance.save()
        for url in ["/", "/news/", "/account/login/"]:
            self.assertContains(self.client.get(url), '<body class="glow">', msg_prefix=url)

    def test_appearance_settings_page_in_editor(self):
        u = get_user_model().objects.create_superuser("gbntadmin", "steve@example.com", "correct-horse-9")
        d = TOTPDevice.objects.create(user=u, name="default", confirmed=True)
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "gbntadmin",
                                             "auth-password": "correct-horse-9"}, **IP)
        self.client.post("/account/login/", {"login_view-current_step": "token",
                                             "token-otp_token": str(totp(d.bin_key)).zfill(6)}, **IP)
        r = self.client.get("/cms/settings/pages/siteappearance/", follow=True)
        self.assertContains(r, "Green glow behind pages")


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class TitleGlowTests(SiteTests.__base__):
    def test_on_by_default_for_every_page_type(self):
        from pages.models import StandardPage
        home = HomePage.objects.get()
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        news.add_child(instance=NewsPage(title="Work party"))
        home.add_child(instance=StandardPage(title="About"))
        for url in ["/", "/news/", "/news/work-party/", "/about/"]:
            self.assertContains(self.client.get(url), 'class="page-title glow-title"', msg_prefix=url)

    def test_checkbox_off_removes_glow_on_that_page_only(self):
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        post = news.add_child(instance=NewsPage(title="Work party"))
        post.title_glow = False
        post.save_revision().publish()
        r = self.client.get("/news/work-party/")
        self.assertContains(r, 'class="page-title"')
        self.assertNotContains(r, "glow-title")
        self.assertContains(self.client.get("/news/"), 'class="page-title glow-title"')

    def test_existing_pages_get_glow_after_upgrade(self):
        self.assertTrue(all(p.title_glow for p in [HomePage.objects.get(), MembersPage.objects.get()]))


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class HeadingOrderTests(SiteTests.__base__):
    """No skipped heading levels (what Wagtail's accessibility checker flags)."""
    member_login = SiteTests.member_login

    def levels(self, html):
        main = html[html.index('<main'):html.index('</main>')]
        return [int(n) for n in re.findall(r"<h([1-6])[\s>]", main)]

    def assert_no_skips(self, url):
        levels = self.levels(self.client.get(url).content.decode())
        self.assertEqual(levels[0], 1, url)
        for a, b in zip(levels, levels[1:]):
            self.assertLessEqual(b, a + 1, f"{url}: h{a} then h{b}")

    def test_news_list_and_post(self):
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        news.add_child(instance=NewsPage(title="Reconciliation", intro="Summary"))
        self.assert_no_skips("/news/")
        self.assert_no_skips("/news/reconciliation/")
        self.assertContains(self.client.get("/news/"), '<h2 class="post-title">')

    def test_home_and_members(self):
        news = NewsIndexPage.objects.get(url_path="/home/members/news/")
        news.add_child(instance=NewsPage(title="Minutes"))
        NewsIndexPage.objects.get(url_path="/home/news/").add_child(instance=NewsPage(title="Public"))
        self.assert_no_skips("/")
        self.member_login()
        self.assert_no_skips("/members/")
        self.assert_no_skips("/members/news/")


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class UpdateTests(SiteTests.__base__):
    member_login = SiteTests.member_login
    make_doc = SiteTests.make_doc

    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # Wagtail caches resized images by ID; test databases reuse IDs between tests

    def editor_password_only(self):
        u = get_user_model().objects.create_superuser("newed@example.com", "newed@example.com", "correct-horse-9")
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "newed@example.com",
                                             "auth-password": "correct-horse-9"}, **IP)
        return u

    # --- editor access ---
    def test_new_editor_sent_to_authenticator_setup(self):
        self.editor_password_only()
        r = self.client.get("/cms/")
        self.assertRedirects(r, "/account/two_factor/setup/", fetch_redirect_response=False)

    def test_setup_complete_page_links_to_editor(self):
        u = self.editor_password_only()
        # finish setup the way the wizard does: the device is created and the session verified
        from django_otp import login as otp_login
        device = TOTPDevice.objects.create(user=u, name="default", confirmed=True)
        session = self.client.session
        session["otp_device_id"] = device.persistent_id
        session.save()
        r = self.client.get("/account/two_factor/setup/complete/")
        self.assertContains(r, 'href="/cms/"')
        self.assertContains(r, "Go to the editor")
        self.assertContains(r, "Create backup codes")

    def test_setup_complete_page_sends_member_to_my_account(self):
        self.member_login()
        r = self.client.get("/account/two_factor/setup/complete/")
        self.assertRedirects(r, "/account/")
        self.assertNotContains(self.client.get("/account/"), 'href="/cms/"')

    def test_member_without_editor_rights_gets_friendly_page(self):
        self.member_login()
        r = self.client.get("/cms/")
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "This area is for site editors", status_code=403)

    def test_editor_with_authenticator_but_emailed_code_told_to_sign_in_again(self):
        u = self.member_login()
        u.is_staff = u.is_superuser = True
        u.save()
        TOTPDevice.objects.create(user=u, name="app", confirmed=True)
        r = self.client.get("/cms/")
        self.assertContains(r, "Sign in with your authenticator", status_code=403)
        r = self.client.post("/account/logout/", {"next": "/account/login/?next=/cms/"})
        self.assertEqual(r["Location"], "/account/login/?next=/cms/")

    # --- members-only posts ---
    def test_members_only_post_listed_publicly_but_needs_sign_in(self):
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        news.add_child(instance=NewsPage(title="Approved 2027 Budget", intro="Summary text", members_only=True))
        for url in ["/", "/news/"]:
            self.assertContains(self.client.get(url), "Approved 2027 Budget", msg_prefix=url)
        r = self.client.get("/news/approved-2027-budget/")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], "/account/login/?next=/news/approved-2027-budget/")
        self.member_login()
        self.assertEqual(self.client.get("/news/approved-2027-budget/").status_code, 200)

    def test_members_only_post_shows_in_sidebar(self):
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        news.add_child(instance=NewsPage(title="Public one"))
        news.add_child(instance=NewsPage(title="Locked one", members_only=True))
        self.assertContains(self.client.get("/news/public-one/"), "Locked one")

    # --- members-only images ---
    def private_image(self):
        return Image.objects.create(title="Budget scan", file=get_test_image_file(),
                                    collection=Collection.objects.get(name="Members only"))

    def test_private_image_original_and_resized_need_sign_in(self):
        img = self.private_image()
        rendition = img.get_rendition("max-1200x1200")
        self.assertEqual(self.client.get(img.file.url).status_code, 404)
        self.assertEqual(self.client.get(rendition.url).status_code, 404)
        self.member_login()
        r = self.client.get(img.file.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Cache-Control"], "private, max-age=3600")
        self.assertEqual(self.client.get(rendition.url).status_code, 200)

    def test_public_image_still_public_and_cacheable(self):
        img = Image.objects.create(title="Trail", file=get_test_image_file())
        r = self.client.get(img.file.url)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("Cache-Control", r)

    def test_unknown_image_file_not_served(self):
        import os
        from django.conf import settings
        os.makedirs(os.path.join(settings.MEDIA_ROOT, "original_images"), exist_ok=True)
        open(os.path.join(settings.MEDIA_ROOT, "original_images", "stray.png"), "wb").write(b"x")
        self.assertEqual(self.client.get("/media/original_images/stray.png").status_code, 404)

    def test_group_only_image_hidden_from_other_members(self):
        from django.contrib.auth.models import Group
        from wagtail.models import CollectionViewRestriction
        board = Group.objects.create(name="Board")
        root = Collection.get_first_root_node()
        col = root.add_child(name="Board only")
        r = CollectionViewRestriction.objects.create(collection=col, restriction_type="groups")
        r.groups.add(board)
        img = Image.objects.create(title="Board scan", file=get_test_image_file(), collection=col)
        u = self.member_login()
        self.assertEqual(self.client.get(img.file.url).status_code, 404)
        u.groups.add(board)
        self.assertEqual(self.client.get(img.file.url).status_code, 200)


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class SignupMessageTests(SiteTests.__base__):
    def messages_setting(self):
        from wagtail.models import Site
        from pages.models import SignupMessages
        return SignupMessages.for_site(Site.objects.get(is_default_site=True))

    def finish_signup(self):
        self.client.post("/account/signup/", {
            "first_name": "Pat", "last_name": "Camper", "email": "pat@example.com", "lots": "112",
            "password1": "trail-mix-2026!", "password2": "trail-mix-2026!", "website": ""}, **IP)
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        return self.client.post("/account/signup/verify/", {"code": code}, follow=True)

    def test_default_wording(self):
        self.assertContains(self.client.get("/account/signup/"), "then we approve your account")
        r = self.finish_signup()
        self.assertContains(r, "Thanks, your email is confirmed")
        self.assertContains(r, "usually within a few days")

    def test_wording_editable_in_settings(self):
        m = self.messages_setting()
        m.signup_intro = "<p>Open to <b>all lot owners</b>.</p>"
        m.done_heading = "Almost there"
        m.done_text = '<p>Approval takes a week. Questions? <a href="mailto:info@gbnt.us">Email us</a>.</p>'
        m.save()
        self.assertContains(self.client.get("/account/signup/"), "<b>all lot owners</b>", html=False)
        r = self.finish_signup()
        self.assertContains(r, "<h1>Almost there</h1>", html=True)
        self.assertContains(r, 'href="mailto:info@gbnt.us"')
        self.assertNotContains(r, "usually within a few days")

    def test_settings_page_in_editor(self):
        u = get_user_model().objects.create_superuser("gbntadmin", "steve@example.com", "correct-horse-9")
        d = TOTPDevice.objects.create(user=u, name="default", confirmed=True)
        self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "gbntadmin",
                                             "auth-password": "correct-horse-9"}, **IP)
        self.client.post("/account/login/", {"login_view-current_step": "token",
                                             "token-otp_token": str(totp(d.bin_key)).zfill(6)}, **IP)
        r = self.client.get("/cms/settings/pages/signupmessages/", follow=True)
        self.assertContains(r, "After-confirmation heading")

    def test_spam_hints(self):
        self.client.post("/account/signup/", {
            "first_name": "Pat", "last_name": "Camper", "email": "pat@example.com", "lots": "112",
            "password1": "trail-mix-2026!", "password2": "trail-mix-2026!", "website": ""}, **IP)
        self.assertContains(self.client.get("/account/signup/verify/"), "spam or junk folder")
        self.assertContains(self.client.get("/account/signup/sent/"), "spam or junk folder")
        self.assertContains(self.client.get("/account/password/reset/sent/"), "spam or junk folder")

    def test_sign_in_code_step_wording(self):
        u = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "trail-mix-2026!",
                                                 first_name="Pat", is_active=False)
        from core import accounts
        accounts.approve(Member.objects.create(user=u, status=Member.Status.PENDING))
        r = self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "pat@example.com",
                                                 "auth-password": "trail-mix-2026!"}, **IP)
        self.assertContains(r, "We emailed a 6-digit code to p*1@example.com".replace("*1", "**"))
        self.assertContains(r, "spam or junk folder")
        self.assertContains(r, ">Code:</label>")

    def test_authenticator_code_step_wording(self):
        u = get_user_model().objects.create_superuser("gbntadmin", "steve@example.com", "correct-horse-9")
        TOTPDevice.objects.create(user=u, name="default", confirmed=True)
        r = self.client.post("/account/login/", {"login_view-current_step": "auth", "auth-username": "gbntadmin",
                                                 "auth-password": "correct-horse-9"}, **IP)
        self.assertContains(r, "Enter the 6-digit code from your authenticator app.")


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class SignOnTests(SiteTests.__base__):
    member_login = SiteTests.member_login
    staff_login = SiteTests.staff_login

    def make_letter(self, closes=None, show_list=True):
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        page = news.add_child(instance=NewsPage(title="A Letter to the Board"))
        page.body = [("paragraph", "<p>Letter text.</p>"), ("sign_on", {
            "heading": "Add your name", "text": "<p>Sent November 23.</p>", "checkbox_label": "Add my name to this letter",
            "closes": closes, "show_list": show_list, "list_heading": "Co-signing members"})]
        page.save_revision().publish()
        return page

    def post(self, page, signed):
        data = {"signed": "on"} if signed else {}
        return self.client.post(f"/members/sign-on/{page.pk}/", data)

    def test_visitors_get_sign_in_prompt_only(self):
        page = self.make_letter()
        u = get_user_model().objects.create_user("x@example.com", "x@example.com", "x", first_name="Hidden")
        SignOn.objects.create(page=page, user=u)
        r = self.client.get(page.url)
        self.assertContains(r, "Letter text.")
        self.assertContains(r, "sign in to add your name")
        self.assertContains(r, f"/account/login/?next={page.url}%23sign-on")
        self.assertNotContains(r, "Add your name")
        self.assertNotContains(r, "Co-signing members")
        self.assertNotContains(r, "Hidden")

    def test_no_prompt_once_closed(self):
        from datetime import timedelta
        from django.utils import timezone
        page = self.make_letter(closes=timezone.now() - timedelta(hours=1))
        self.assertNotContains(self.client.get(page.url), "sign in to add your name")

    def test_member_sees_unticked_box(self):
        page = self.make_letter()
        self.member_login()
        r = self.client.get(page.url)
        self.assertContains(r, "Add my name to this letter")
        self.assertContains(r, 'name="signed">')          # not pre-ticked
        self.assertContains(r, "Co-signing members (0)")

    def test_sign_on_and_remove(self):
        page = self.make_letter()
        u = self.member_login()
        self.post(page, True)
        r = self.client.get(page.url)
        self.assertContains(r, 'name="signed" checked')
        self.assertContains(r, "Co-signing members (1)")
        self.assertContains(r, "<li>Pat</li>", html=True)
        self.assertTrue(SignOn.objects.filter(page=page, user=u).exists())
        self.post(page, False)
        self.assertFalse(SignOn.objects.filter(page=page, user=u).exists())

    def test_confirmation_shows_in_block_once(self):
        page = self.make_letter()
        self.member_login()
        self.post(page, True)
        r = self.client.get(page.url)
        self.assertContains(r, '<div class="alert alert-success sign-on-done" role="status">Your name has been added.</div>', html=True)
        self.assertContains(r, "Your name has been added.", count=1)       # not repeated at the page top
        self.assertContains(r, "Your name is on the list. Untick and save to remove it.")
        self.assertNotContains(self.client.get(page.url), "Your name has been added.")
        self.post(page, False)
        r = self.client.get(page.url)
        self.assertContains(r, "Your name has been removed.", count=1)
        self.assertNotContains(r, "Your name is on the list.")

    def test_editors_can_change_the_messages(self):
        from datetime import timedelta
        from django.utils import timezone
        page = self.make_letter(closes=timezone.now() + timedelta(days=3))
        page.body[1].value.update({"added_message": "Thanks for co-signing!", "removed_message": "You are off the letter.",
                                   "signed_note": "You are a co-signer.", "unsigned_note": "Tick the box to co-sign."})
        page.save_revision().publish()
        self.member_login()
        r = self.client.get(page.url)
        self.assertContains(r, "Tick the box to co-sign.")
        self.assertContains(r, "Open until")
        self.post(page, True)
        r = self.client.get(page.url)
        self.assertContains(r, "Thanks for co-signing!")
        self.assertContains(r, "You are a co-signer.")
        self.assertNotContains(r, "Tick the box to co-sign.")
        self.post(page, False)
        self.assertContains(self.client.get(page.url), "You are off the letter.")

    def test_closed_list_refuses_changes(self):
        from datetime import timedelta
        from django.utils import timezone
        page = self.make_letter(closes=timezone.now() - timedelta(hours=1))
        u = self.member_login()
        r = self.client.get(page.url)
        self.assertContains(r, "This list closed")
        self.assertNotContains(r, 'name="signed"')
        self.post(page, True)
        self.assertFalse(SignOn.objects.filter(page=page, user=u).exists())

    def test_not_signed_in_cannot_post(self):
        page = self.make_letter()
        self.post(page, True)
        self.assertEqual(SignOn.objects.count(), 0)

    def test_page_without_block_refused(self):
        news = NewsIndexPage.objects.get(url_path="/home/news/")
        plain = news.add_child(instance=NewsPage(title="Plain"))
        self.member_login()
        self.post(plain, True)
        self.assertEqual(SignOn.objects.count(), 0)

    def test_paused_member_dropped_from_list(self):
        page = self.make_letter()
        u = self.member_login()
        self.post(page, True)
        u.is_active = False
        u.save()
        from pages.models import visible_sign_ons
        self.assertEqual(list(visible_sign_ons(page)), [])

    def test_hidden_list_option(self):
        page = self.make_letter(show_list=False)
        self.member_login()
        self.assertNotContains(self.client.get(page.url), "Co-signing members")

    def test_admin_list_and_export(self):
        page = self.make_letter()
        self.member_login()
        self.post(page, True)
        self.client.logout()
        self.staff_login()
        r = self.client.get("/admin/pages/signon/")
        self.assertContains(r, "pat@example.com")
        s = SignOn.objects.get()
        r = self.client.post("/admin/pages/signon/", {"action": "export_csv", "_selected_action": [s.pk]})
        body = r.content.decode()
        self.assertIn("A Letter to the Board,Pat", body)
        self.assertIn(",0112,pat@example.com,", body)


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class SignOnReturnTests(SiteTests.__base__):
    def test_sign_in_link_returns_to_block(self):
        u = get_user_model().objects.create_user("pat@example.com", "pat@example.com", "trail-mix-2026!",
                                                 first_name="Pat", is_active=False)
        m = Member.objects.create(user=u, status=Member.Status.PENDING)
        accounts.approve(m)
        nxt = "/news/a-letter/%23sign-on"
        self.client.post(f"/account/login/?next={nxt}", {"login_view-current_step": "auth",
                         "auth-username": "pat@example.com", "auth-password": "trail-mix-2026!"}, **IP)
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        r = self.client.post(f"/account/login/?next={nxt}", {"login_view-current_step": "token",
                             "token-otp_token": code}, **IP)
        self.assertEqual(r["Location"], "/news/a-letter/#sign-on")


@override_settings(STORAGES=STORAGES, MEDIA_ROOT=MEDIA)
class ManualOrderTests(SiteTests.__base__):
    def setUp(self):
        import datetime
        self.news = NewsIndexPage.objects.get(url_path="/home/news/")
        self.a = self.news.add_child(instance=NewsPage(title="Alpha old", date=datetime.date(2026, 1, 1)))
        self.b = self.news.add_child(instance=NewsPage(title="Bravo new", date=datetime.date(2026, 6, 1)))
        self.c = self.news.add_child(instance=NewsPage(title="Charlie mid", date=datetime.date(2026, 3, 1)))

    def order(self, html, *titles):
        html = html.decode()
        return [html.index(t) for t in titles]

    def main(self, url):
        html = self.client.get(url).content.decode()
        return html[html.index("<main"):].encode()

    def side(self, url):
        html = self.client.get(url).content.decode()
        return html[html.index('<aside class="sidebar">'):html.index("</aside>")].encode()

    def test_default_newest_first(self):
        i = self.order(self.main("/news/"), "Bravo new", "Charlie mid", "Alpha old")
        self.assertEqual(i, sorted(i))
        i = self.order(self.side("/news/"), "Bravo new", "Charlie mid", "Alpha old")
        self.assertEqual(i, sorted(i))

    def test_manual_follows_editor_order(self):
        self.news.post_order = NewsIndexPage.ORDER_MANUAL
        self.news.save_revision().publish()
        # editor drags Charlie to the top
        self.c.move(self.a, pos="left")
        for get in (self.main, self.side):
            i = self.order(get("/news/"), "Charlie mid", "Alpha old", "Bravo new")
            self.assertEqual(i, sorted(i), get.__name__)
