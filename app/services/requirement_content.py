"""Safe, deterministic HTML and searchable text for requirement descriptions."""
from html.parser import HTMLParser
import re
from urllib.parse import urlsplit

import bleach
from bleach.css_sanitizer import CSSSanitizer


ALLOWED_TAGS = {
    "p", "br", "div", "span", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "b",
    "em", "i", "u", "s", "del", "blockquote", "pre", "code", "ul", "ol", "li",
    "a", "img", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "hr", "sup", "sub",
}
CSS_SANITIZER = CSSSanitizer(allowed_css_properties={
    "color", "background-color", "font-size", "font-weight", "font-style", "text-align",
    "text-decoration", "line-height", "text-indent", "width", "height",
})


def _safe_url(value, *, image=False):
    compact = re.sub(r"[\s\x00-\x20\x7f-\x9f]+", "", value)
    if compact.lower().startswith("data:"):
        return image and bool(re.fullmatch(r"data:image/(?:png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+", compact, re.I))
    try:
        return urlsplit(compact).scheme.lower() in ({"", "http", "https"} if image else {"", "http", "https", "mailto"})
    except ValueError:
        return False


def _attribute(tag, name, value):
    if name == "style":
        return True  # CSSSanitizer applies the property allowlist below.
    if name in {"data-w-e-type", "data-w-e-is-void", "data-w-e-is-inline", "data-language"}:
        return bool(re.fullmatch(r"[A-Za-z0-9_+-]{1,40}", value))
    if tag == "a":
        return name == "title" or (name == "href" and _safe_url(value))
    if tag == "img":
        return name in {"alt", "title"} or (name == "src" and _safe_url(value, image=True)) or (name in {"width", "height"} and bool(re.fullmatch(r"[0-9]{1,5}", value)))
    if tag in {"td", "th"}:
        return name in {"colspan", "rowspan"} and bool(re.fullmatch(r"[0-9]{1,3}", value)) and 0 < int(value) <= 100
    return False


def sanitize_description(value):
    """Retain editor formatting, excluding scripts, event handlers and unsafe URLs."""
    return bleach.clean(value or "", tags=ALLOWED_TAGS, attributes=_attribute,
                        protocols={"http", "https", "mailto", "data"}, strip=True, strip_comments=True,
                        css_sanitizer=CSS_SANITIZER)


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append(" ")


def description_plain_text(value):
    parser = _PlainText()
    parser.feed(value or "")
    parser.close()
    return " ".join("".join(parser.parts).split())
