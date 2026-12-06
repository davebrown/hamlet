"""Bounded offline text for human review, independent of classifier rendering."""

from email import policy
from email.parser import BytesParser
from urllib.parse import urlsplit

from ..grouping import VisibleHTML


MAX_BYTES = 5_000_000
MAX_TEXT = 100_000
PLACEHOLDERS = {
    "false", "an html viewer is required to see this message",
    "please view this email in an html-compatible client.",
    "this email must be viewed in html mode.",
}


class ReviewHTML(VisibleHTML):
    def __init__(self):
        super().__init__()
        self.link_hosts = []
        self.hosts_limited = False

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if self.hidden or tag != "a":
            return
        for name, value in attrs:
            if name != "href" or not value:
                continue
            try:
                url = urlsplit(value)
                host = (url.hostname or "").encode("idna").decode("ascii").lower()
                if url.scheme not in ("http", "https") or not host or len(host) > 253:
                    continue
            except (ValueError, UnicodeError):
                continue
            if host in self.link_hosts:
                continue
            if len(self.link_hosts) >= 32:
                self.hosts_limited = True
            else:
                self.link_hosts.append(host)


def review_body(raw):
    if len(raw) > MAX_BYTES:
        return {"text": "", "alternative": "", "link_hosts": [],
                "warnings": ["Message exceeds viewer safety limit."]}
    plain, html = [], []
    warnings = []
    pending = [BytesParser(policy=policy.default).parsebytes(raw)]
    remaining = MAX_TEXT * 2
    for _ in range(256):
        if not pending or remaining <= 0:
            break
        part = pending.pop()
        try:
            if (part.get_content_disposition() == "attachment" or part.get_filename()
                    or part.get_content_maintype() == "message"):
                continue
            if part.is_multipart():
                pending.extend(reversed(part.get_payload()[:256]))
                continue
            kind = part.get_content_type()
            if kind not in ("text/plain", "text/html"):
                continue
            payload = part.get_payload(decode=True)
            if not isinstance(payload, bytes):
                continue
            try:
                text = payload[:remaining * 4].decode(
                    part.get_content_charset() or "utf-8", "replace")[:remaining]
            except LookupError:
                text = payload[:remaining * 4].decode("utf-8", "replace")[:remaining]
                warnings.append("Unknown charset; used UTF-8 replacement.")
            remaining -= len(text)
            (plain if kind == "text/plain" else html).append(text)
        except (ValueError, TypeError, RecursionError):
            warnings.append("Some MIME content could not be decoded.")
    if pending or remaining <= 0:
        warnings.append("Viewer extraction limit reached; some content was omitted.")
    renderer = ReviewHTML()
    try:
        renderer.feed("\n".join(html))
        renderer.close()
    except (ValueError, RecursionError):
        warnings.append("Some HTML could not be extracted.")
    plain_text = "\n".join(plain).strip()
    html_text = " ".join(" ".join(renderer.parts).split())
    placeholder = plain_text.lower().rstrip(".") in {
        value.rstrip(".") for value in PLACEHOLDERS}
    if placeholder and html_text:
        warnings.append("Placeholder plain text; showing the HTML text alternative.")
    prefer_html = not plain_text or placeholder
    text = html_text if prefer_html else plain_text
    alternative = plain_text if prefer_html else html_text
    if alternative == text:
        alternative = ""
    if len(text) > MAX_TEXT or len(alternative) > MAX_TEXT:
        warnings.append("Displayed text was truncated.")
    if not text:
        warnings.append("No readable inline text. Attachments are not opened.")
    if renderer.hosts_limited:
        warnings.append("Only the first 32 distinct HTML link destinations are listed.")
    return {"text": text[:MAX_TEXT], "alternative": alternative[:MAX_TEXT],
            "link_hosts": renderer.link_hosts,
            "warnings": list(dict.fromkeys(warnings))}
