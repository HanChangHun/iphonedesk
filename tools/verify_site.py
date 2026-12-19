"""Check both GitHub Pages entry points without network access or app dependencies."""

import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
REPO = "https://github.com/HanChangHun/iphonedesk"
HOME = "https://hanchanghun.github.io/iphonedesk/"
REPO_FILES = f"{REPO}/blob/main/"


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids = set()
        self.resources = set()
        self.language = None
        self.languages = {}
        self.path = path
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "html":
            self.language = fields.get("lang")
        if tag == "a" and "hreflang" in fields:
            self.languages[fields["hreflang"]] = fields["href"]
        if "id" in fields:
            if fields["id"] in self.ids:
                raise ValueError(f"Duplicate id in {self.path.name} ({fields['id']})")
            self.ids.add(fields["id"])
        for name in ("href", "poster", "data-src", "src"):
            if name in fields:
                self.resources.add(fields[name])

    def check(self, lang, other, opposite):
        if self.language != lang or self.languages != {other: opposite}:
            raise ValueError(f"Check language links on {lang} page")
        for target in self.resources:
            url = urlsplit(target)
            if url.scheme == "https" and url.netloc:
                if target.startswith(REPO_FILES):
                    path = unquote(urlsplit(target.removeprefix(REPO_FILES)).path)
                    source = (ROOT / path).resolve()
                    if not source.is_relative_to(ROOT) or not source.is_file():
                        raise ValueError(f"Missing repository file {target}")
                continue
            if url.scheme or url.netloc or url.path.startswith("/"):
                raise ValueError(f"Expected HTTPS or a relative path for {target}")
            local = (self.path.parent / unquote(url.path)).resolve() if url.path else self.path
            if local.is_dir():
                local = local / "index.html"
            if not local.is_relative_to(DOCS) or not local.is_file():
                raise ValueError(f"Missing site resource {target}")
            if url.fragment:
                ids = self.ids
                if local.suffix == ".svg":
                    ids = {node.get("id") for node in ElementTree.parse(local).iter()}
                if url.fragment not in ids:
                    raise ValueError(f"Missing anchor in {target}")


def main():
    en, ko = Page(DOCS / "index.html"), Page(DOCS / "ko/index.html")
    en.check("en", "ko", "ko/")
    ko.check("ko", "en", "../")
    if en.ids != ko.ids:
        raise ValueError(f"Language switching needs matching section IDs ({en.ids ^ ko.ids})")
    version = re.search(
        r'^VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"$', (ROOT / "app/support.py").read_text("utf8"), re.MULTILINE
    )
    if not version:
        raise ValueError("Run this check against a stable release checkout")
    tag = "v" + version[1]
    download = f"{REPO}/releases/download/{tag}/iPhoneDesk-{version[1]}-Setup-x64.exe"
    portable = f"{REPO}/releases/download/{tag}/iPhoneDesk-{version[1]}-windows-x64.zip"
    for page, readme in ((en, "README.md"), (ko, "docs/README.ko.md")):
        if not {HOME, HOME + "ko/", download, portable, f"{REPO}/releases/tag/{tag}"} <= page.resources:
            raise ValueError(f"Check site and stable release links for {page.language}")
        content = (ROOT / readme).read_text(encoding="utf8")
        if not all(url in content for url in (download, portable)):
            raise ValueError(f"Incorrect download link in {readme}")
    print(f"English and Korean pages, local assets, anchors and {tag} download links OK")


if __name__ == "__main__":
    main()
