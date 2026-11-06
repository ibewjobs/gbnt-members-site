from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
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
    """Lists the news posts under it, newest first."""
    intro = RichTextField(blank=True, features=TEXT_FEATURES)

    content_panels = Page.content_panels + [FieldPanel("title_glow"), FieldPanel("intro")]
    subpage_types = ["pages.NewsPage"]

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        posts = NewsPage.objects.live().child_of(self).order_by("-date", "-first_published_at")
        paginator = Paginator(posts, 10)
        try:
            context["posts"] = paginator.page(request.GET.get("page", 1))
        except (PageNotAnInteger, EmptyPage):
            context["posts"] = paginator.page(1)
        return context


class NewsPage(TitleGlowMixin, Page):
    date = models.DateField("Post date", default=timezone.localdate)
    intro = models.CharField(max_length=300, blank=True, help_text="One or two sentences shown in the list of posts.")
    image = models.ForeignKey("wagtailimages.Image", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+", help_text="Optional. Shown as the banner when this is the featured post.")
    body = StreamField(ContentBlocks(), blank=True)

    content_panels = Page.content_panels + [FieldPanel("title_glow"), FieldPanel("date"), FieldPanel("intro"), FieldPanel("image"),
                                            FieldPanel("body")]
    search_fields = Page.search_fields + [index.SearchField("intro"), index.SearchField("body")]
    parent_page_types = ["pages.NewsIndexPage"]
    subpage_types = []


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
