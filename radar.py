"""Radar Instagram di moneyadvisorscf.

Ogni mattina legge, tramite l'API ufficiale di Meta (Business Discovery),
gli ultimi post delle pagine elencate in pages.csv e scrive:

- data/snapshots/AAAA-MM-GG.json  risposta grezza del giorno
- data/posts.csv                   storico di tutti i post visti (aggiornato)
- data/report.md                   sintesi per l'agente editoriale

Variabili d'ambiente richieste:
- INSTAGRAM_TOKEN  token di accesso (segreto del repository, mai nel codice)
- IG_USER_ID       ID dell'account Instagram di moneyadvisorscf

Usa solo la libreria standard di Python.
"""

from __future__ import annotations

import csv
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

API_VERSION = "v27.0"
GRAPH = f"https://graph.facebook.com/{API_VERSION}"
MEDIA_LIMIT = 25
RECENT_DAYS = 7
TOP_N = 15
CAPTION_CHARS = 400
ROME = ZoneInfo("Europe/Rome")

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SNAPSHOTS = DATA / "snapshots"
POSTS_CSV = DATA / "posts.csv"
REPORT_MD = DATA / "report.md"
PAGES_CSV = ROOT / "pages.csv"

MEDIA_FIELDS_FULL = (
    "id,caption,like_count,comments_count,timestamp,media_type,"
    "media_product_type,permalink,view_count"
)
MEDIA_FIELDS_SAFE = (
    "id,caption,like_count,comments_count,timestamp,media_type,"
    "media_product_type,permalink"
)

POST_COLUMNS = [
    "id", "username", "timestamp", "media_type", "media_product_type",
    "like_count", "comments_count", "view_count", "followers_at_read",
    "engagement_pct", "permalink", "caption", "first_seen", "last_seen",
]


class TokenError(Exception):
    """Il token è scaduto, revocato o senza permessi."""


class GraphError(Exception):
    def __init__(self, code: int | None, message: str):
        super().__init__(message)
        self.code = code


def graph_get(path: str, params: dict[str, str], token: str) -> dict:
    query = urllib.parse.urlencode({**params, "access_token": token})
    url = f"{GRAPH}/{path}?{query}"
    request = urllib.request.Request(url, headers={"User-Agent": "moneyadvisor-radar"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        try:
            body = json.loads(err.read().decode("utf-8"))
            error = body.get("error", {})
            code = error.get("code")
            message = error.get("message", str(err))
        except Exception:
            code, message = None, str(err)
        if code == 190:
            raise TokenError(message) from None
        raise GraphError(code, message) from None


def read_pages() -> list[dict[str, str]]:
    with PAGES_CSV.open(encoding="utf-8") as handle:
        return [row for row in csv.DictReader(handle) if row.get("username", "").strip()]


def fetch_page(ig_user_id: str, username: str, token: str) -> dict:
    """Legge profilo e ultimi post di un account professionale."""
    last_error: GraphError | None = None
    for media_fields in (MEDIA_FIELDS_FULL, MEDIA_FIELDS_SAFE):
        fields = (
            f"business_discovery.username({username})"
            f"{{username,name,followers_count,media_count,"
            f"media.limit({MEDIA_LIMIT}){{{media_fields}}}}}"
        )
        try:
            data = graph_get(ig_user_id, {"fields": fields}, token)
            return data["business_discovery"]
        except GraphError as err:
            last_error = err
            # Se il problema è un campo non disponibile, riprova senza view_count.
            if err.code != 100:
                break
    assert last_error is not None
    raise last_error


def parse_time(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")


def engagement(post: dict, followers: int) -> float:
    if not followers:
        return 0.0
    interactions = (post.get("like_count") or 0) + (post.get("comments_count") or 0)
    return round(interactions / followers * 100, 3)


def load_posts() -> dict[str, dict[str, str]]:
    if not POSTS_CSV.exists():
        return {}
    with POSTS_CSV.open(encoding="utf-8", newline="") as handle:
        return {row["id"]: row for row in csv.DictReader(handle)}


def save_posts(posts: dict[str, dict[str, str]]) -> None:
    rows = sorted(posts.values(), key=lambda r: r.get("timestamp", ""), reverse=True)
    with POSTS_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=POST_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in POST_COLUMNS})


def short(text: str | None, limit: int = CAPTION_CHARS) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_report(now: datetime, pages: list[dict], results: dict, errors: dict) -> str:
    cutoff = now - timedelta(days=RECENT_DAYS)
    lines = [
        f"# Radar Instagram · {now.astimezone(ROME):%d/%m/%Y %H:%M}",
        "",
        "Dati letti con l'API ufficiale di Meta (Business Discovery). "
        "Engagement = (like + commenti) / follower × 100. "
        "\"× mediana\" confronta il post con la mediana degli ultimi "
        f"{MEDIA_LIMIT} post della stessa pagina: sopra 1,5 è un post che ha funzionato più del solito.",
        "",
        "## Pagine",
        "",
        "| Pagina | Ruolo | Follower | Post ultimi 7 giorni | Engagement mediano % |",
        "| --- | --- | ---: | ---: | ---: |",
    ]

    candidates = []
    for page in pages:
        username = page["username"]
        info = results.get(username)
        if not info:
            lines.append(f"| {username} | {page['ruolo']} | errore | | |")
            continue
        followers = info.get("followers_count") or 0
        media = info.get("media", {}).get("data", [])
        rates = [engagement(post, followers) for post in media]
        median = statistics.median(rates) if rates else 0.0
        recent = [post for post in media if parse_time(post["timestamp"]) >= cutoff]
        lines.append(
            f"| {username} | {page['ruolo']} | {followers:,} | {len(recent)} | {median:.2f} |".replace(",", ".")
        )
        for post in recent:
            rate = engagement(post, followers)
            ratio = rate / median if median else 0.0
            candidates.append((ratio, rate, username, page, post))

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    lines += [
        "",
        f"## Post degli ultimi {RECENT_DAYS} giorni, dal più sopra la media",
        "",
        "Usali come radar dei temi: cosa interessa al pubblico adesso. "
        "Non vanno copiati né riscritti. Per ogni pagina vale la colonna \"cosa prendere\" di pages.csv.",
        "",
    ]
    if not candidates:
        lines.append("Nessun post recente trovato.")
    for ratio, rate, username, page, post in candidates[:TOP_N]:
        when = parse_time(post["timestamp"]).astimezone(ROME)
        views = post.get("view_count")
        views_text = f" · {views} visualizzazioni" if views else ""
        lines += [
            f"### @{username} · {when:%d/%m %H:%M} · {post.get('media_product_type') or post.get('media_type')}",
            f"{ratio:.1f}× mediana · {rate:.2f}% · {post.get('like_count', 0)} like · "
            f"{post.get('comments_count', 0)} commenti{views_text}",
            f"Da prendere: {page['cosa_prendere']}",
            f"{post.get('permalink', '')}",
            "",
            f"> {short(post.get('caption'))}",
            "",
        ]

    if errors:
        lines += ["## Errori", ""]
        for username, message in errors.items():
            lines.append(f"- {username}: {message}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    token = os.environ.get("INSTAGRAM_TOKEN", "").strip()
    ig_user_id = os.environ.get("IG_USER_ID", "").strip()
    if not token or not ig_user_id:
        print("Mancano INSTAGRAM_TOKEN o IG_USER_ID.", file=sys.stderr)
        return 2

    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    today = now.astimezone(ROME).strftime("%Y-%m-%d")
    pages = read_pages()
    results: dict[str, dict] = {}
    errors: dict[str, str] = {}

    for page in pages:
        username = page["username"].strip()
        try:
            results[username] = fetch_page(ig_user_id, username, token)
        except TokenError as err:
            REPORT_MD.write_text(
                f"# Radar Instagram · {now.astimezone(ROME):%d/%m/%Y %H:%M}\n\n"
                "**ATTENZIONE: il token di Meta è scaduto o non è più valido.** "
                "Va rigenerato ed esteso, poi aggiornato nel segreto INSTAGRAM_TOKEN del repository.\n\n"
                f"Messaggio di Meta: {err}\n",
                encoding="utf-8",
            )
            print(f"Token non valido: {err}", file=sys.stderr)
            return 1
        except GraphError as err:
            errors[username] = f"codice {err.code}: {err}"
        time.sleep(1)

    (SNAPSHOTS / f"{today}.json").write_text(
        json.dumps({"read_at": now.isoformat(), "pages": results, "errors": errors},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )

    posts = load_posts()
    seen_at = now.isoformat(timespec="seconds")
    for username, info in results.items():
        followers = info.get("followers_count") or 0
        for post in info.get("media", {}).get("data", []):
            row = posts.get(post["id"], {"first_seen": seen_at})
            row.update({
                "id": post["id"],
                "username": username,
                "timestamp": post.get("timestamp", ""),
                "media_type": post.get("media_type", ""),
                "media_product_type": post.get("media_product_type", ""),
                "like_count": post.get("like_count", ""),
                "comments_count": post.get("comments_count", ""),
                "view_count": post.get("view_count", ""),
                "followers_at_read": followers,
                "engagement_pct": engagement(post, followers),
                "permalink": post.get("permalink", ""),
                "caption": " ".join((post.get("caption") or "").split()),
                "last_seen": seen_at,
            })
            posts[post["id"]] = row
    save_posts(posts)

    REPORT_MD.write_text(build_report(now, pages, results, errors), encoding="utf-8")
    print(f"Lette {len(results)} pagine su {len(pages)}; errori: {len(errors)}.")
    # Fallisce (e GitHub manda un'email) solo se non è stata letta nessuna pagina.
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())
