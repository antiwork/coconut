"""mote fetch <url>: a web page as plain text. Standard library only: no browser, no JavaScript,
no search. It is a command for the shell and not a tool, so it costs no tokens until it is used."""
import re
import urllib.request
from html.parser import HTMLParser

SKIP = {"script", "style", "noscript", "svg", "template"}  # their text is not on the page
BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "table", "ul", "ol",
         "section", "article", "header", "footer", "blockquote", "dt", "dd", "hr", "title"}
LIMIT = 2_000_000  # bytes read from one page


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in SKIP
        self.out.append("\n" * (tag in BLOCK))

    def handle_endtag(self, tag):
        self.skip = max(0, self.skip - (tag in SKIP))
        self.out.append("\n" * (tag in BLOCK))

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def address(url):
    return url if re.match(r"https?://", url) else "https://" + url  # never file: or another scheme


def fetch(url, timeout=30):
    url = address(url)
    request = urllib.request.Request(url, headers={"User-Agent": "mote"})
    with urllib.request.urlopen(request, timeout=timeout) as r:
        html = "html" in r.headers.get_content_type()
        text = r.read(LIMIT).decode(r.headers.get_content_charset() or "utf-8", errors="replace")
    if html:
        page = Text()
        page.feed(text)
        text = "".join(page.out)
    lines = [" ".join(line.split()) for line in text.splitlines()] if html else text.splitlines()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
