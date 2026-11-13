from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.conf import settings
from django.db import models
from django.utils import timezone
from wagtail.admin.panels import FieldPanel, MultiFieldPanel
from wagtail.contrib.settings.models import BaseSiteSetting, register_setting
from wagtail.fields import RichTextField, StreamField
from wagtail.models import Page
from wagtail.search import index

from .blocks import TEXT_FEATURES, ContentBlocks


class TitleGlowMixin(models.Model):
    """Per-page checkbox: the banner's green glow behind the page title."""
    title_glow = models.BooleanField("Green glow behind title", default=True)

    class Meta:
        abstract = True


class HomePage(TitleGlowMixin, Page):
    intro = RichTextField(blank=True, features=TEXT_FEATURES)
    body = StreamField(ContentBlocks(), blank=True)
    show_featured = models.BooleanField(
        "Show featured banner", default=False,
        help_text="Show the newest public news post as a large banner below the page's content.")
    featured_heading = models.CharField(
        "Banner heading", max_length=80, blank=True, default="Featured",
        help_text="Shown above the banner. Leave blank for no heading.")

    content_panels = Page.content_panels + [FieldPanel("title_glow"),
        FieldPanel("intro"), FieldPanel("body"),
        MultiFieldPanel([FieldPanel("show_featured"), FieldPanel("featured_heading")], heading="Featured banner"),
    ]
    max_count = 1
    parent_page_types = ["wagtailcore.Page"]
    subpage_types = ["pages.NewsIndexPage", "pages.StandardPage", "pages.MembersPage"]

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        # Latest public news (members-only news never shows here)
        latest = list(NewsPage.objects.live().public().descendant_of(self)
                      .order_by("-date", "-first_published_at")[:4])
        if self.show_featured and latest:
            context["featured"], context["latest_news"] = latest[0], latest[1:]
        else:
            context["featured"], context["latest_news"] = None, latest[:3]
        return context


class StandardPage(TitleGlowMixin, Page):
    """A plain page: About, Rules, Directions..."""
    body = StreamField(ContentBlocks(), blank=True)

    content_panels = Page.content_panels + [FieldPanel("title_glow"), FieldPanel("body")]
    search_fields = Page.search_fields + [index.SearchField("body")]
    subpage_types = ["pages.StandardPage", "pages.NewsIndexPage"]


class NewsIndexPage(TitleGlowMixin, Page):
    """Lists the posts under it: newest first by post date, or in the editor's order."""
    ORDER_DATE, ORDER_MANUAL = "date", "manual"
    intro = RichTextField(blank=True, features=TEXT_FEATURES)
    post_order = models.CharField(
        "Order posts", max_length=10, default=ORDER_DATE,
        choices=[(ORDER_DATE, "Newest first (by post date)"),
                 (ORDER_MANUAL, "As sorted in the editor (Pages -> ... -> Sort menu order)")],
        help_text="Applies to this page's list of posts and to the left sidebar.")

    content_panels = Page.content_panels + [FieldPanel("title_glow"), FieldPanel("intro"), FieldPanel("post_order")]
    subpage_types = ["pages.NewsPage"]

    def ordered_posts(self):
        posts = NewsPage.objects.live().child_of(self)
        if self.post_order == self.ORDER_MANUAL:
            return posts.order_by("path")          # the editor's drag-and-drop order
        return posts.order_by("-date", "-first_published_at")

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        posts = self.ordered_posts()
        paginator = Paginator(posts, 10)
        try:
            context["posts"] = paginator.page(request.GET.get("page", 1))
        except (PageNotAnInteger, EmptyPage):
            context["posts"] = paginator.page(1)
        return context


class NewsPage(TitleGlowMixin, Page):
    date = models.DateField("Post date", default=timezone.localdate)
    intro = models.CharField(max_length=300, blank=True, help_text="One or two sentences shown in the list of posts.")
    members_only = models.BooleanField(
        "Members only", default=False,
        help_text="The title and summary stay listed publicly; opening the post needs a member sign-in.")
    image = models.ForeignKey("wagtailimages.Image", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+", help_text="Optional. Shown as the banner when this is the featured post.")
    body = StreamField(ContentBlocks(), blank=True)

    content_panels = Page.content_panels + [FieldPanel("title_glow"), FieldPanel("members_only"), FieldPanel("date"), FieldPanel("intro"), FieldPanel("image"),
                                            FieldPanel("body")]
    search_fields = Page.search_fields + [index.SearchField("intro"), index.SearchField("body")]
    parent_page_types = ["pages.NewsIndexPage"]
    subpage_types = []

    def serve(self, request, *args, **kwargs):
        if self.members_only and not request.user.is_authenticated:
            from django.conf import settings
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path(), settings.WAGTAIL_FRONTEND_LOGIN_URL)
        return super().serve(request, *args, **kwargs)


class MembersPage(TitleGlowMixin, Page):
    """The members' area. Its privacy setting (signed-in users) covers every page under it."""
    intro = RichTextField(blank=True, features=TEXT_FEATURES)
    body = StreamField(ContentBlocks(), blank=True)

    content_panels = Page.content_panels + [FieldPanel("title_glow"), FieldPanel("intro"), FieldPanel("body")]
    max_count = 1
    parent_page_types = ["pages.HomePage"]
    subpage_types = ["pages.NewsIndexPage", "pages.StandardPage"]

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context["member"] = getattr(request.user, "member", None)
        context["sections"] = self.get_children().live().in_menu()
        context["latest_news"] = (NewsPage.objects.live().descendant_of(self)
                                  .order_by("-date", "-first_published_at")[:5])
        return context


@register_setting(icon="cog")
class SiteAppearance(BaseSiteSetting):
    """Editor -> Settings -> Site appearance."""
    page_glow = models.BooleanField(
        "Green glow behind pages", default=False,
        help_text="A soft green glow across the top of every page, like the home page banner.")

    class Meta:
        verbose_name = "Site appearance"


@register_setting(icon="mail")
class SignupMessages(BaseSiteSetting):
    """Editor -> Settings -> Signup messages: wording on the member signup pages."""
    signup_intro = RichTextField(
        "Signup form intro", blank=True, features=["bold", "italic", "link"],
        default="<p>For GBNT members. We'll email you a code to confirm your address, "
                "then the office approves your account.</p>",
        help_text="Shown at the top of the Create a member account form.")
    done_heading = models.CharField(
        "After-confirmation heading", max_length=120, default="Thanks, your email is confirmed",
        help_text="Heading of the page shown after the member enters their emailed code.")
    done_text = RichTextField(
        "After-confirmation text", blank=True, features=["bold", "italic", "link"],
        default="<p>The office will check your lot numbers and approve your account. "
                "We'll email you when it's ready, usually within a few days.</p>")

    class Meta:
        verbose_name = "Signup messages"


class SignOn(models.Model):
    """A member's name on a page's sign-on list (opt-in; deleted if they remove their name).
    If the member later deletes their account, the name stays on lists they already signed."""
    page = models.ForeignKey("wagtailcore.Page", on_delete=models.CASCADE, related_name="sign_ons")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="sign_ons")
    name = models.CharField(max_length=300, blank=True, help_text="Name as it was when they signed on.")
    created = models.DateTimeField(auto_now_add=True)

    @property
    def display_name(self):
        if self.user_id:
            return self.user.get_full_name() or self.user.email
        return self.name or "Former member"

    def save(self, *args, **kwargs):
        if self.user_id and not self.name:
            self.name = self.user.get_full_name() or self.user.email
        super().save(*args, **kwargs)

    class Meta:
        ordering = ["created"]
        constraints = [models.UniqueConstraint(fields=["page", "user"], name="one_sign_on_per_page")]
        verbose_name = "sign-on"

    def __str__(self):
        return f"{self.display_name} on {self.page.title}"


def sign_on_block(page):
    """The page's sign-on block value, or None."""
    for field in ("body",):
        stream = getattr(page.specific, field, None)
        for block in stream or []:
            if block.block_type == "sign_on":
                return block.value
    return None


def visible_sign_ons(page):
    """Names shown on the list: active accounts, plus members who signed and later deleted their
    account. Suspended or paused accounts are left off."""
    return (SignOn.objects.filter(page=page)
            .filter(models.Q(user__is_active=True) | models.Q(user__isnull=True))
            .select_related("user").order_by("created"))
