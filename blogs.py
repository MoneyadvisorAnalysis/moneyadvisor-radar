"""Radar dei blog: controlla i siti elencati in blogs.csv e segnala gli articoli nuovi.

Per ogni sito cerca prima un feed RSS/Atom (dichiarato nella pagina o all'indirizzo /feed/ di WordPress);
se non c'è, legge i link agli articoli dalla pagina del blog. Ricorda gli articoli già visti in
data/blogs_seen.json e scrive in data/blogs.md solo quelli nuovi.

Usa solo la libreria standard di Python.
"""

from __future__ import annotations

import csv
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
SITES_CSV = ROOT / "blogs.csv"
SEEN_JSON = ROOT / "data" / "blogs_seen.json"
REPORT_MD = ROOT / "data" / "blogs.md"
ROME = ZoneInfo("Europe/Rome")
UA = "Mozilla/5.0 (compatible; moneyadvisor-radar/1.0; +https://moneyadvisor.it)"
FIRST_RUN_PER_SITE = 5
MAX_LINKS_PER_SITE = 30
SKIP_PATH = re.compile(r"/(tag|tags|category|categoria|categorie|author|autore|page|pagina|feed|wp-json|login|cart|privacy|cookie)(/|$)", re.I)


def fetch(url: str) -> tuple[str, str]:
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=25) as response:
        raw = response.read(3_000_000)
        charset = response.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace"), response.geturl()


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.feeds: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and (a.get("rel") or "").lower() == "alternate" and re.search(r"(rss|atom)\+xml", a.get("type") or "", re.I):
            if a.get("href"):
                self.feeds.append(a["href"])
        if tag == "a" and a.get("href"):
            self._href, self._text = a["href"], []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


def parse_feed(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text.encode("utf-8", errors="replace"))
    items = []
    for item in root.iter():
        tag = item.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        fields = {child.tag.split("}")[-1]: child for child in item}
        title = (fields.get("title").text or "").strip() if fields.get("title") is not None else ""
        link = ""
        if fields.get("link") is not None:
            link = (fields["link"].text or fields["link"].get("href") or "").strip()
        when = None
        for key in ("pubDate", "published", "updated", "date"):
            node = fields.get(key)
            if node is not None and node.text:
                try:
                    when = parsedate_to_datetime(node.text.strip())
                except (TypeError, ValueError):
                    try:
                        when = datetime.fromisoformat(node.text.strip().replace("Z", "+00:00"))
                    except ValueError:
                        when = None
                break
        if title and link:
            items.append({"title": unescape(title), "url": link, "date": when.date().isoformat() if when else ""})
    return items


def from_html(html: str, page_url: str) -> tuple[list[str], list[dict]]:
    parser = LinkParser()
    parser.feed(html)
    base = urllib.parse.urlparse(page_url)
    found, seen = [], set()
    for href, text in parser.links:
        url = urllib.parse.urljoin(page_url, href).split("#")[0]
        parts = urllib.parse.urlparse(url)
        if parts.netloc.replace("www.", "") != base.netloc.replace("www.", ""):
            continue
        path = parts.path.rstrip("/")
        if not path or path == base.path.rstrip("/") or SKIP_PATH.search(parts.path) or parts.query:
            continue
        if not (30 <= len(text) <= 200) or url in seen:
            continue
        seen.add(url)
        found.append({"title": text, "url": url, "date": ""})
        if len(found) >= MAX_LINKS_PER_SITE:
            break
    feeds = [urllib.parse.urljoin(page_url, f) for f in parser.feeds]
    return feeds, found


def read_site(url: str) -> tuple[list[dict], str]:
    html, final_url = fetch(url)
    feeds, links = from_html(html, final_url)
    candidates = feeds + [urllib.parse.urljoin(final_url, "feed/")]
    for feed_url in candidates:
        try:
            text, _ = fetch(feed_url)
            items = parse_feed(text)
            if items:
                return items[:MAX_LINKS_PER_SITE], "feed"
        except Exception:
            continue
    return links, "pagina"


def main() -> int:
    seen: dict[str, list[str]] = json.loads(SEEN_JSON.read_text(encoding="utf-8")) if SEEN_JSON.exists() else {}
    with SITES_CSV.open(encoding="utf-8") as handle:
        sites = [row for row in csv.DictReader(handle) if row.get("url", "").strip()]
    now = datetime.now(timezone.utc).astimezone(ROME)
    sections, errors, total_new = [], [], 0
    for site in sites:
        name, url = site["nome"].strip(), site["url"].strip()
        try:
            items, how = read_site(url)
        except Exception as err:  # un sito che non risponde non ferma gli altri
            errors.append(f"- {name} ({url}): {err}")
            continue
        if not items:
            errors.append(f"- {name} ({url}): nessun articolo riconosciuto nella pagina")
            continue
        first_time = name not in seen
        known = set(seen.get(name, []))
        new = [item for item in items if item["url"] not in known]
        if first_time:
            new = new[:FIRST_RUN_PER_SITE]
        seen[name] = sorted(known | {item["url"] for item in items})[-500:]
        if not new:
            continue
        total_new += len(new)
        note = " (primo controllo: ultimi articoli)" if first_time else ""
        lines = [f"### {name} · {site.get('tipo', '')}{note}", ""]
        for item in new:
            date = f" ({item['date']})" if item["date"] else ""
            lines.append(f"- [{item['title']}]({item['url']}){date}")
        sections.append("\n".join(lines) + "\n")

    report = [
        f"# Radar blog · {now:%d/%m/%Y %H:%M}",
        "",
        "Articoli nuovi dall'ultimo controllo sui siti di blogs.csv. Servono come radar dei temi: "
        "non vanno copiati né riscritti, e non si riprendono mai titoli o prodotti consigliati.",
        "",
    ]
    report += sections if sections else ["Nessun articolo nuovo.", ""]
    if errors:
        report += ["## Siti non letti", ""] + errors + [""]
    SEEN_JSON.parent.mkdir(parents=True, exist_ok=True)
    SEEN_JSON.write_text(json.dumps(seen, ensure_ascii=False, indent=1), encoding="utf-8")
    REPORT_MD.write_text("\n".join(report), encoding="utf-8")
    print(f"Siti letti: {len(sites) - len(errors)} su {len(sites)}; articoli nuovi: {total_new}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
