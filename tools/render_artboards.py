"""Trasforma le tavole di un carosello (file .dc.html del canvas Design) in immagini JPEG pronte per Instagram.

Uso:
  python tools/render_artboards.py --project CARTELLA_PROJECT --assets CARTELLA_LOGHI --out CARTELLA_USCITA \
      --fonts CARTELLA_FONT [--order Main.dc.html Slide02.dc.html ...]

- CARTELLA_PROJECT: i file .dc.html del canvas (scaricati con read_file).
- CARTELLA_LOGHI: le immagini caricate nel canvas, una per file, chiamate con l'id dell'upload
  (es. 3a28437cde45dd25f6cad35593df4a3a.png). Sostituiscono gli indirizzi /_blob/<id>.
- CARTELLA_FONT: i file woff2 di Montserrat (600, 700, 800) e Inter (400, 500, 600), per esempio da
  `npm install @fontsource/montserrat @fontsource/inter` (cartella node_modules/@fontsource).
- Le tavole verticali 1080x1350 escono come slide-01.jpg, slide-02.jpg...; quelle 1080x1920 come storia-1.jpg...

Funziona solo con tavole statiche (nessun {{campo}} da compilare), come quelle dei caroselli moneyadvisor.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

FONTS = [
    ("Montserrat", 600, "montserrat/files/montserrat-latin-600-normal.woff2"),
    ("Montserrat", 700, "montserrat/files/montserrat-latin-700-normal.woff2"),
    ("Montserrat", 800, "montserrat/files/montserrat-latin-800-normal.woff2"),
    ("Inter", 400, "inter/files/inter-latin-400-normal.woff2"),
    ("Inter", 500, "inter/files/inter-latin-500-normal.woff2"),
    ("Inter", 600, "inter/files/inter-latin-600-normal.woff2"),
]


def build_page(source: str, assets: Path, fonts: Path) -> tuple[str, int, int]:
    preview = re.search(r"data-props='([^']*)'", source)
    width, height = 1080, 1350
    if preview:
        props = json.loads(preview.group(1).replace("&#39;", "'").replace("&amp;", "&"))
        width = int(props.get("$preview", {}).get("width", width))
        height = int(props.get("$preview", {}).get("height", height))

    helmet = re.search(r"<helmet>(.*?)</helmet>", source, re.S)
    styles = "".join(re.findall(r"<style>(.*?)</style>", helmet.group(1), re.S)) if helmet else ""
    body = re.search(r"</helmet>(.*?)</x-dc>", source, re.S) or re.search(r"<x-dc>(.*?)</x-dc>", source, re.S)
    if not body:
        raise ValueError("tavola senza <x-dc>")
    markup = body.group(1)
    if "{{" in markup:
        raise ValueError("la tavola contiene campi {{...}}: non è statica")

    def blob(match: re.Match) -> str:
        found = sorted(assets.glob(match.group(1) + ".*"))
        if not found:
            raise FileNotFoundError(f"manca l'immagine {match.group(1)} in {assets}")
        return found[0].resolve().as_uri()

    markup = re.sub(r"/_blob/([0-9a-f]{32})", blob, markup)
    faces = "".join(
        f"@font-face{{font-family:'{family}';font-weight:{weight};font-style:normal;"
        f"src:url('{(fonts / path).resolve().as_uri()}') format('woff2');}}"
        for family, weight, path in FONTS
    )
    page = (
        "<!doctype html><html lang='it'><head><meta charset='utf-8'><style>"
        f"{faces}{styles}"
        "html,body{margin:0;padding:0;background:#fff}"
        # una tavola spostata a mano nel canvas non deve spostarsi nell'immagine
        "body>div:first-child{position:relative!important;left:0!important;top:0!important}"
        f"</style></head><body>{markup}</body></html>"
    )
    return page, width, height


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--fonts", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--order", nargs="*")
    parser.add_argument("--chrome", default="/usr/bin/google-chrome")
    args = parser.parse_args()

    files = [args.project / name for name in args.order] if args.order else sorted(args.project.glob("*.dc.html"))
    args.out.mkdir(parents=True, exist_ok=True)
    slide_n = story_n = 0
    with sync_playwright() as pw:
        launch = {"executable_path": args.chrome} if Path(args.chrome).exists() else {}
        browser = pw.chromium.launch(**launch)
        for path in files:
            html, width, height = build_page(path.read_text(encoding="utf-8"), args.assets, args.fonts)
            tmp = args.out / f".{path.stem}.html"
            tmp.write_text(html, encoding="utf-8")
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            page.goto(tmp.resolve().as_uri())
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(300)
            if height > width * 1.5:
                story_n += 1
                name = f"storia-{story_n}.jpg"
            else:
                slide_n += 1
                name = f"slide-{slide_n:02d}.jpg"
            page.screenshot(path=str(args.out / name), type="jpeg", quality=92,
                            clip={"x": 0, "y": 0, "width": width, "height": height})
            page.close()
            tmp.unlink()
            print(f"{path.name} -> {name} ({width}x{height})")
        browser.close()


if __name__ == "__main__":
    main()
