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


class ContentBlocks(blocks.StreamBlock):
    heading = blocks.CharBlock(form_classname="title", icon="title", template="pages/blocks/heading.html")
    paragraph = blocks.RichTextBlock(features=TEXT_FEATURES)
    image = ImageBlock()
    document = DocumentBlock()
    highlight = HighlightBlock()
