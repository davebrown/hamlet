"""Opt-in HTML evidence experiment; historical classifier rendering is unchanged."""

from email import policy
from email.parser import BytesParser
import json
from urllib.parse import urlsplit

from . import prompts
from .grouping import MAX_RAW_BYTES, VisibleHTML


EXTRACTION_VERSION = "email-text-v3.2-html-links-experimental"
MAX_LINKS = 8
MAX_LINK_CHARS = 1000
MAX_HTML_CHARS = 100_000
PLACEHOLDERS = prompts._PLAIN_PLACEHOLDERS | {
    "this email must be viewed in html mode",
    "this message must be viewed in html mode",
}


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class _HTML(VisibleHTML):
    def __init__(self):
        super().__init__()
        self.links = []
        self.anchor = None

    def _finish_anchor(self):
        if self.anchor is not None and len(self.links) < 64:
            self.links.append(self.anchor)
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if self.hidden or tag != "a":
            return
        self._finish_anchor()
        href = next((value for name, value in attrs if name == "href" and value), None)
        if href is None:
            return
        try:
            parsed = urlsplit("https:" + href if href.startswith("//") else href)
            host = (parsed.hostname or "").encode("idna").decode("ascii").lower()
            if parsed.scheme not in ("http", "https") or not host or len(host) > 253:
                return
        except (ValueError, UnicodeError):
            return
        self.anchor = {"href": href, "host": host, "text": ""}

    def handle_data(self, data):
        super().handle_data(data)
        if not self.hidden and self.anchor is not None:
            self.anchor["text"] = (self.anchor["text"] + data)[:160]

    def handle_endtag(self, tag):
        if tag == "a" and not self.hidden:
            self._finish_anchor()
        super().handle_endtag(tag)


def _inline_text(message):
    plain, html = [], []
    sizes = {"text/plain": 0, "text/html": 0}
    pending = [message]
    for _ in range(256):
        if not pending:
            break
        part = pending.pop()
        try:
            if (part.get_content_disposition() == "attachment" or part.get_filename() is not None
                    or part.get_content_maintype() == "message"):
                continue
            if part.is_multipart():
                pending.extend(reversed(part.get_payload()[:256]))
                continue
            kind = part.get_content_type()
            if kind not in sizes or sizes[kind] >= MAX_HTML_CHARS:
                continue
            text = prompts._decode(part, MAX_HTML_CHARS - sizes[kind])
            sizes[kind] += len(text) + 1
            (plain if kind == "text/plain" else html).append(text)
        except (LookupError, ValueError, TypeError, RecursionError):
            continue
    return "\n".join(plain)[:MAX_HTML_CHARS], "\n".join(html)[:MAX_HTML_CHARS]


def render_email(raw: bytes, max_chars: int = 12000, *, include_reply_to=False) -> str:
    """Keep useful plain text; supplement it with bounded inert HTML link evidence.

    At most one quarter of the total character budget (up to 1,000 characters)
    is reserved for previously unrepresented HTML destinations. Display text,
    actual hostname and URL prefix are kept together; truncated URLs are marked.
    All evidence remains untrusted JSON data, not classifier instructions.
    """
    legacy = prompts.render_email(raw, max_chars, include_reply_to=include_reply_to)
    if not legacy:
        return legacy
    limit = min(max_chars, prompts._MAX_TEXT_CHARS)
    base = json.loads(legacy)
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw[:MAX_RAW_BYTES])
        plain, html = _inline_text(message)
        parser = _HTML()
        try:
            parser.feed(html)
            parser.close()
        except (ValueError, RecursionError):
            pass
        parser._finish_anchor()
        html_text = " ".join(" ".join(parser.parts).split())
        normalized = plain.strip().lower().rstrip(".")
        additional_placeholder = normalized in PLACEHOLDERS - prompts._PLAIN_PLACEHOLDERS
        body = html_text[:limit] if additional_placeholder and html_text else base.get("body", "")
        links, seen = [], set()
        for link in parser.links:
            href = link["href"]
            if href in seen or href in base.get("body", ""):
                continue
            seen.add(href)
            evidence = {
                "text": " ".join(link["text"].split())[:80],
                "host": link["host"], "url": href[:320],
            }
            if len(href) > 320:
                evidence["url_truncated"] = True
            if len(_encoded({"html_links": [*links, evidence]})) <= min(MAX_LINK_CHARS, limit // 4):
                links.append(evidence)
            if len(links) == MAX_LINKS:
                break
        data = {"headers": base.get("headers", {}), "body": body}
        if links:
            data["html_links"] = links
    except (LookupError, ValueError, TypeError, RecursionError):
        return legacy
    while True:
        rendered = _encoded(data)
        excess = len(rendered) - limit
        if excess <= 0:
            return rendered
        if data["body"]:
            body = data["body"]
            low, high = 0, len(body)
            while low < high:
                middle = (low + high + 1) // 2
                if len(_encoded({**data, "body": body[:middle]})) <= limit:
                    low = middle
                else:
                    high = middle - 1
            data["body"] = body[:low]
        elif data.get("html_links"):
            data["html_links"].pop()
            if not data["html_links"]:
                del data["html_links"]
        elif data["headers"]:
            data["headers"].pop(next(reversed(data["headers"])))
        else:
            return "{}"
