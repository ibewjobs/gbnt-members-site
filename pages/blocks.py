from wagtail import blocks
from wagtail.documents.blocks import DocumentChooserBlock
from wagtail.images.blocks import ImageChooserBlock

# Rich text options for editors (no embeds: they'd need the server to fetch outside sites)
TEXT_FEATURES = ["h2", "h3", "bold", "italic", "ol", "ul", "hr", "link", "document-link"]


class ImageBlock(blocks.StructBlock):
    image = ImageChooserBlock()
    caption = blocks.CharBlock(required=False)

    class Meta:
        icon = "image"
        template = "pages/blocks/image.html"


class DocumentBlock(blocks.StructBlock):
    document = DocumentChooserBlock()
    label = blocks.CharBlock(required=False, help_text="Link text. Leave blank to use the document's title.")

    class Meta:
        icon = "doc-full"
        template = "pages/blocks/document.html"


class HighlightBlock(blocks.StructBlock):
    """A panel with the same green glow as the home page banner, for calling out one thing."""
    heading = blocks.CharBlock()
    text = blocks.RichTextBlock(required=False, features=["bold", "italic", "link", "document-link"])
    link_page = blocks.PageChooserBlock(required=False, help_text="Optional: a page on this site to link to.")
    link_url = blocks.URLBlock(required=False, help_text="Or an outside web address.")
    link_text = blocks.CharBlock(required=False, help_text="Button text, e.g. Read more. Defaults to Read more.")

    class Meta:
        icon = "pick"
        label = "Highlight"
        template = "pages/blocks/highlight.html"


class SignOnBlock(blocks.StructBlock):
    """Members add their name to this page (e.g. co-signing a letter). Only signed-in members see it;
    nobody is on the list until they tick the box. One list per page."""
    heading = blocks.CharBlock(default="Add your name")
    text = blocks.RichTextBlock(required=False, features=["bold", "italic", "link"],
                                help_text="What members are signing on to.")
    checkbox_label = blocks.CharBlock(default="Add my name to this letter")
    added_message = blocks.CharBlock(default="Your name has been added.", label="Message after opting in",
                                     help_text="Shown in a green box when a member ticks the box and saves.")
    removed_message = blocks.CharBlock(default="Your name has been removed.", label="Message after opting out",
                                       help_text="Shown in a green box when a member unticks the box and saves.")
    signed_note = blocks.CharBlock(required=False, default="Your name is on the list. Untick and save to remove it.",
                                   label="Note for members who have signed",
                                   help_text="Shown under the Save button while their name is on the list.")
    unsigned_note = blocks.CharBlock(required=False, default="", label="Note for members who haven't signed",
                                     help_text="Optional. Shown under the Save button until they sign.")
    closes = blocks.DateTimeBlock(required=False, help_text="After this, the list is closed: no new names, no removals.")
    show_list = blocks.BooleanBlock(required=False, default=True, help_text="Show signed-on members' names on the page.")
    list_heading = blocks.CharBlock(required=False, default="Co-signing members")

    class Meta:
        icon = "group"
        label = "Sign-on list"
        template = "pages/blocks/sign_on.html"


class ContentBlocks(blocks.StreamBlock):
    heading = blocks.CharBlock(form_classname="title", icon="title", template="pages/blocks/heading.html")
    paragraph = blocks.RichTextBlock(features=TEXT_FEATURES)
    image = ImageBlock()
    document = DocumentBlock()
    highlight = HighlightBlock()
    sign_on = SignOnBlock()
