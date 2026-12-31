"""Check both GitHub Pages entry points without network access or app dependencies."""

import argparse
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
REPO = "https://github.com/HanChangHun/iphonedesk"
HOME = "https://hanchanghun.github.io/iphonedesk/"
REPO_FILES = f"{REPO}/blob/main/"


def linked_picture(markdown, url):
    # Without a block wrapper GitHub can turn the img into a separate link to the GIF.
    for block in re.findall(r"^<p>\n(.*?)^</p>$", markdown, re.MULTILINE | re.DOTALL):
        if f'href="{url}"' in block:
            return block.partition(f'href="{url}"')[2].partition("</a>")[0]
    return ""


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids = set()
        self.resources = set()
        self.examples = {}
        self.demo = {}
        self.language = None
        self.languages = {}
        self.path = path
        self.content = path.read_text(encoding="utf-8")
        self.feed(self.content)
        self.close()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "html":
            self.language = fields.get("lang")
        if tag == "a" and "hreflang" in fields:
            self.languages[fields["hreflang"]] = fields["href"]
        if tag == "meta" and fields.get("property") == "og:image":
            self.demo["share"] = fields["content"]
        if tag == "video" and "data-src" in fields:
            self.demo["video"] = fields["data-src"]
            self.demo["poster"] = fields["poster"]
        if tag == "img" and fields.get("class") == "poster":
            self.demo["image"] = fields["src"]
        if tag == "a" and fields.get("class") == "fallback":
            self.demo["fallback"] = fields["href"]
        if tag == "a" and fields.get("class") == "demo-full":
            self.demo["full"] = fields["href"]
        if "id" in fields:
            if fields["id"] in self.ids:
                raise ValueError(f"Duplicate id in {self.path.name} ({fields['id']})")
            self.ids.add(fields["id"])
        if tag == "a" and "data-poster" in fields:
            if not fields.get("data-result"):
                raise ValueError(f"Missing example description in {self.path}")
            self.examples[fields["id"]] = fields["href"], fields["data-poster"]
        for name in ("href", "poster", "data-poster", "data-src", "src"):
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

    def check_demo(self, readme, header):
        lang = self.language
        site = "../" if lang == "ko" else ""
        home = HOME + ("ko/" if lang == "ko" else "")
        video = f"site/controls.{lang}.mp4"
        poster = f"overview.{lang}.png"
        gif = f"controls.{lang}.gif"
        if self.demo != {
            "video": site + video,
            "full": site + video,
            "poster": site + poster,
            "image": site + poster,
            "fallback": site + gif,
            "share": HOME + poster,
        }:
            raise ValueError(f"Check the demo and posters on the {lang} page")
        prefix = "docs/" if lang == "en" else ""
        preview = linked_picture(header, HOME + video)
        if (
            f"]({home})" not in header
            or f'src="{prefix}{gif}"' not in preview
            or f'srcset="{prefix}{poster}"' not in preview
        ):
            raise ValueError(f"Check the homepage and linked demo in {readme}")

    def check_examples(self, readme, content):
        lang = self.language
        home = HOME + ("ko/" if lang == "ko" else "")
        folder = DOCS / "site/ai"
        preview = folder / f"preview.{lang}.gif"
        picture = linked_picture(content, home + "#ai")
        if "ai" not in self.ids or not picture:
            raise ValueError(f"Missing AI demo link or target for {readme}")
        if not preview.is_file() or preview.relative_to((ROOT / readme).parent).as_posix() not in picture:
            raise ValueError(f"Missing AI preview in {readme}")
        for name in ("timer", "notes", "battery"):
            anchor = f"ai-{name}"
            if anchor not in self.examples:
                raise ValueError(f"Missing {name} example on {lang} page")
            for path, extension in zip(self.examples[anchor], ("mp4", "png"), strict=True):
                if (self.path.parent / path).resolve() != folder / f"{name}.{lang}.{extension}":
                    raise ValueError(f"Incorrect {name} resource on {lang} page: {path}")


def download_urls(version):
    # Published 1.x ZIPs keep their original URLs.
    edition = "Portable" if int(version.partition(".")[0]) >= 2 else "windows"
    prefix = f"{REPO}/releases/download/v{version}/iPhoneDesk-{version}"
    return f"{prefix}-Setup-x64.exe", f"{prefix}-{edition}-x64.zip"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--published-version",
        help="Check an earlier public release while testing an unpublished build (for example, 1.4.3).",
    )
    args = cli.parse_args()
    en, ko = Page(DOCS / "index.html"), Page(DOCS / "ko/index.html")
    en.check("en", "ko", "ko/")
    ko.check("ko", "en", "../")
    if en.ids != ko.ids:
        raise ValueError(f"Language switching needs matching section IDs ({en.ids ^ ko.ids})")
    version = re.search(
        r'^VERSION = "([0-9]+\.[0-9]+\.[0-9]+)(-rc\.[0-9]+)?"$',
        (ROOT / "app/support.py").read_text("utf8"),
        re.MULTILINE,
    )
    if not version:
        raise ValueError("Unexpected app version")
    if version[2] and not args.published_version:
        cli.error("The pages never link to a preview. Name the public release with --published-version")
    stable = args.published_version or version[1]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", stable) or tuple(map(int, stable.split("."))) > tuple(
        map(int, version[1].split("."))
    ):
        cli.error("Expected a published version no newer than the app")
    tag = "v" + stable
    download, portable = download_urls(stable)
    for page, readme in ((en, "README.md"), (ko, "docs/README.ko.md")):
        if not {HOME, HOME + "ko/", download, portable, f"{REPO}/releases/tag/{tag}"} <= page.resources:
            raise ValueError(f"Check site and stable release links for {page.language}")
        content = (ROOT / readme).read_text(encoding="utf8")
        page.check_examples(readme, content)
        for path, text in ((page.path, page.content), (readme, content)):
            if re.search(r"iPhone\s+Desk", unescape(text), re.IGNORECASE):
                raise ValueError(f"Use the product name iPhoneDesk in {path}")
        header = content.partition("\n## ")[0]
        page.check_demo(readme, header)
        downloads = re.findall(r'href="([^"]+/releases/download/[^"]+)"', header)
        if downloads != [download]:
            raise ValueError(f"Link only the Windows installer in the {readme} header")
    print(f"English and Korean pages, local assets, anchors and {tag} download links OK")


if __name__ == "__main__":
    main()
