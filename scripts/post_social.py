#!/usr/bin/env python3
"""
Posts the daily "Today in Research" summary to social media, right after the
website has been published. Each platform is skipped quietly if its keys are
not set, and a failure on one platform never stops the website update.

Repository secrets (Settings -> Secrets and variables -> Actions):

  Facebook Page
    FB_PAGE_ID            the Page's numeric ID
    FB_PAGE_TOKEN         a Page access token with pages_manage_posts

  Bluesky
    BLUESKY_HANDLE        e.g. researchboard.bsky.social
    BLUESKY_APP_PASSWORD  an app password (Settings > Privacy and security > App passwords)

  LinkedIn Page via Make.com (used when set)
    MAKE_WEBHOOK_URL      the Custom webhook address of the Make scenario

  LinkedIn via the API (only if MAKE_WEBHOOK_URL is not set)
    LINKEDIN_TOKEN       access token with w_member_social (personal profile)
                          or w_organization_social (company page)
    LINKEDIN_AUTHOR       urn:li:person:XXXX or urn:li:organization:12345
                          (optional for a personal profile - found automatically
                          if the token also has the "openid" scope)
    LINKEDIN_CLIENT_ID / LINKEDIN_CLIENT_SECRET / LINKEDIN_REFRESH_TOKEN
                          optional: if your app has refresh tokens, a fresh
                          access token is fetched on every run

Repository variables (optional): SITE_URL, FB_GRAPH_VERSION, LINKEDIN_VERSION.
Set SOCIAL_DRY_RUN=1 to print the posts without sending them.
SOCIAL_MODE=market | report | both chooses which post(s) to send (default both).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_checks as dc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
LOG = DATA / "social_log.json"
SITE = os.environ.get("SITE_URL", "").strip().rstrip("/") or "https://researchboard.net"
FB_VERSION = os.environ.get("FB_GRAPH_VERSION", "").strip() or "v23.0"
LI_VERSION = os.environ.get("LINKEDIN_VERSION", "").strip() or "202608"
DRY = os.environ.get("SOCIAL_DRY_RUN", "") not in ("", "0", "false")


def env(name: str) -> str:
    return os.environ.get(name, "").strip()


def request(method: str, url: str, data=None, headers=None, raw: bytes | None = None):
    headers = dict(headers or {})
    body = raw
    if data is not None and raw is None:
        if headers.get("Content-Type") == "application/json":
            body = json.dumps(data).encode()
        else:
            body = urllib.parse.urlencode(data).encode()
            headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode("utf-8", "replace")
            return r.status, dict(r.headers), (json.loads(text) if text.strip().startswith(("{", "[")) else text)
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"HTTP {e.code}: {text}") from None


def wait_until_live(url: str, tries: int = 10, pause: int = 30) -> bool:
    """
    The image card is published by the deploy a moment earlier, and GitHub
    Pages can take a minute or two to serve it. Make switches the LinkedIn
    scenario OFF after a single "Not Found", so only hand over a card that
    already loads.
    """
    import time
    for i in range(tries):
        try:
            req = urllib.request.Request(url, method="GET", headers={"User-Agent": "ResearchBoard-poster"})
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status == 200 and r.headers.get("Content-Type", "").startswith("image"):
                    return True
        except Exception:  # noqa: BLE001 - 404 while the deploy spreads, or a network blip
            pass
        if i < tries - 1:
            time.sleep(pause)
    return False


# --------------------------------------------------------------------------- the message

def compose() -> dict | None:
    hist = json.loads((DATA / "history.json").read_text(encoding="utf-8"))
    latest = json.loads((DATA / "latest.json").read_text(encoding="utf-8"))
    day = latest.get("latest_day")
    rec = hist.get("days", {}).get(day)
    if not rec:
        return None
    names = latest.get("country_names", {})
    d = dt.date.fromisoformat(day)
    f = lambda n: "—" if n is None else f"{n:,}"  # noqa: E731
    top = list((rec.get("countries") or {}).items())[:3]
    medals = ["🥇", "🥈", "🥉"]
    lines = [
        f"📊 Research Report: {d:%A}, {d:%B} {d.day}, {d.year} — fully counted",
        "Journals report new papers over several days, so we publish each day once all its papers are counted.",
        "",
        f"📄 {f(rec.get('papers'))} new papers from {f(rec.get('countries_active'))} countries",
        f"🧬 {f(rec.get('pubmed_added'))} records added to PubMed",
        f"🔗 {f(rec.get('citations_made'))} new citations made",
        f"🏛️ {f(rec.get('institutions_active'))} active institutions",
    ]
    if top:
        lines += ["", "Top countries:"] + [f"{medals[i]} {names.get(c, c)} — {n:,}" for i, (c, n) in enumerate(top)]
    inst = dc.real_institutions(rec.get("institutions"))[:1]
    if inst:
        lines += ["", f"Most active institution: {inst[0]['name']} ({inst[0]['count']:,} papers)"]
        if dc.institution_spike(hist.get("days", {}), day, inst[0]["id"], inst[0]["count"]):
            lines.append(f"⚠️ Note: {dc.SPIKE_NOTE}.")
    url = f"{SITE}/blog/daily-{day}.html"
    lines += ["", f"Full daily report 👉 {url}",
              "📊 Data: OpenAlex (openalex.org) for papers, citations and institutions, and PubMed (US National Library of Medicine), counted by ResearchBoard.",
              "", "#Research #Science #OpenScience #Bibliometrics #PubMed #ResearchBoard"]
    card = ROOT / "posts" / "images" / "cards" / f"daily-{day}.png"
    short = [f"📊 Research Report: {d:%a}, {d:%b} {d.day}, {d.year} — fully counted",
             f"📄 {f(rec.get('papers'))} papers · 🌍 {f(rec.get('countries_active'))} countries",
             f"🧬 {f(rec.get('pubmed_added'))} PubMed · 🔗 {f(rec.get('citations_made'))} citations"]
    if top:
        short.append(" ".join(f"{medals[i]} {names.get(c, c)}" for i, (c, _) in enumerate(top)))
    short += [f"Report: {url.split('://', 1)[-1]}", "Data: OpenAlex & PubMed", "#Science #Research"]
    return {"day": day, "text": "\n".join(lines), "url": url, "short": "\n".join(short),
            "title": f"Research Report: {d:%A}, {d:%B} {d.day}, {d.year} — fully counted",
            "card_path": card if card.exists() else None,
            "card_url": f"{SITE}/blog/images/cards/daily-{day}.png" if card.exists() else None}


def compose_market() -> dict | None:
    latest = json.loads((DATA / "latest.json").read_text(encoding="utf-8"))
    m = latest.get("market")
    if not m or m.get("flagged"):
        return None
    try:
        _days = json.loads((DATA / "history.json").read_text(encoding="utf-8")).get("days", {})
    except (OSError, ValueError):
        _days = {}

    names = latest.get("country_names", {})
    t0 = dt.datetime.fromisoformat(m["from"]); t1 = dt.datetime.fromisoformat(m["to"])
    window = f"{t0:%b} {t0.day}, {t0:%H:%M} → {t1:%b} {t1.day}, {t1:%H:%M} UTC"
    hrs = round(m.get("hours") or 24)
    span = "last 24 hours" if abs(hrs - 24) <= 2 else f"last {hrs} hours"
    lines = [f"📈 Research trends — {span}", f"⏱️ {window}", "",
             f"▲ +{m['papers_added']:,} papers added to the OpenAlex research database",
             "(papers from this year and last year indexed in these 24 hours, not only papers published today)"]
    if m.get("pubmed_yesterday"):
        lines.append(f"🧬 +{m['pubmed_yesterday']:,} records added to PubMed")
    if m.get("countries_active"):
        lines.append(f"🌍 {m['countries_active']:,} countries contributed")
    movers = m.get("countries", [])[:5]
    if movers:
        lines += ["", "Top movers:"] + [f"▲ {names.get(c['code'], c['code'])} +{c['added']:,}" for c in movers]
    inst = dc.sane_market_institutions(m, latest.get("inst_country"), _days)[:1]
    if inst:
        lines += ["", f"🏛️ Top institution: {inst[0]['name']} +{inst[0]['added']:,}"]
    lines += ["", f"Live dashboard 👉 {SITE}",
              "📊 Data: OpenAlex (openalex.org) and PubMed (US National Library of Medicine), counted by ResearchBoard.",
              "", "#Research #Science #OpenScience #ResearchTrends #ResearchBoard"]
    day = t1.date().isoformat()
    card = ROOT / "posts" / "images" / "cards" / f"market-{day}.png"
    short = [f"📈 Research trends — {span}", f"▲ +{m['papers_added']:,} papers added to the database"]
    if m.get("pubmed_yesterday"):
        short.append(f"🧬 +{m['pubmed_yesterday']:,} PubMed records")
    if movers:
        short.append("Top: " + " · ".join(f"{names.get(c['code'], c['code'])} +{c['added']:,}" for c in movers[:3]))
    short += [f"Live: {SITE.split('://', 1)[-1]}", "Data: OpenAlex & PubMed", "#Science #Research"]
    return {"day": day, "text": "\n".join(lines), "url": SITE + "/", "short": "\n".join(short),
            "title": f"Research trends — {span} to {t1:%b} {t1.day}",
            "card_path": card if card.exists() else None,
            "card_url": f"{SITE}/blog/images/cards/market-{day}.png" if card.exists() else None}


# --------------------------------------------------------------------------- Facebook

def post_facebook(msg: dict) -> str:
    page, token = env("FB_PAGE_ID"), env("FB_PAGE_TOKEN")
    if not (page and token):
        return "skipped (no FB_PAGE_ID / FB_PAGE_TOKEN)"
    base = f"https://graph.facebook.com/{FB_VERSION}/{page}"
    if DRY:
        return "dry run"
    token, note = page_token(page, token)
    page = globals().get("_FB_PAGE_OVERRIDE") or page
    base = f"https://graph.facebook.com/{FB_VERSION}/{page}"
    if msg["card_url"]:
        # photo post: the image card plus the text (the link is in the text)
        _, _, res = request("POST", f"{base}/photos", {"url": msg["card_url"], "caption": msg["text"], "access_token": token})
    else:
        _, _, res = request("POST", f"{base}/feed", {"message": msg["text"], "link": msg["url"], "access_token": token})
    return f"posted (id {res.get('post_id') or res.get('id')}){note}"


def page_token(page: str, token: str) -> tuple[str, str]:
    """
    Accept either the Page token or the admin's personal (user) token.
    With a user token, ask Facebook for the Page's own token first, because
    only a Page token may publish as the Page.
    """
    graph = f"https://graph.facebook.com/{FB_VERSION}"
    _, _, me = request("GET", f"{graph}/me?fields=id&access_token={urllib.parse.quote(token)}")
    if str(me.get("id")) == str(page):
        return token, ""
    _, _, acc = request("GET", f"{graph}/me/accounts?fields=id,name,access_token&limit=100"
                               f"&access_token={urllib.parse.quote(token)}")
    pages = acc.get("data", [])
    pick = next((p for p in pages if str(p.get("id")) == str(page)), None) \
        or next((p for p in pages if (p.get("name") or "").strip().lower() == "researchboard"), None)
    if not pick or not pick.get("access_token"):
        seen = ", ".join(f"{p.get('name')} (id {p.get('id')})" for p in pages) or "none"
        raise RuntimeError(f"this token can't reach the Page. Pages it can see: {seen}")
    note = " [note: FB_PAGE_TOKEN is a personal token; it works until it expires - " \
           "replace it with the Page token for a permanent setup]"
    if str(pick["id"]) != str(page):
        note += f" [note: the Page's API id is {pick['id']} - update FB_PAGE_ID to this]"
    globals()["_FB_PAGE_OVERRIDE"] = pick["id"]
    return pick["access_token"], note


# --------------------------------------------------------------------------- LinkedIn

def linkedin_token() -> str:
    rt, cid, secret = env("LINKEDIN_REFRESH_TOKEN"), env("LINKEDIN_CLIENT_ID"), env("LINKEDIN_CLIENT_SECRET")
    if rt and cid and secret:
        _, _, res = request("POST", "https://www.linkedin.com/oauth/v2/accessToken",
                            {"grant_type": "refresh_token", "refresh_token": rt, "client_id": cid, "client_secret": secret})
        return res["access_token"]
    return env("LINKEDIN_TOKEN")


def post_linkedin(msg: dict) -> str:
    hook = env("MAKE_WEBHOOK_URL")
    if hook:
        return post_via_make(hook, msg)
    token = linkedin_token()
    if not token:
        return "skipped (no LINKEDIN_TOKEN)"
    author = env("LINKEDIN_AUTHOR")
    if not author:
        _, _, me = request("GET", "https://api.linkedin.com/v2/userinfo", headers={"Authorization": f"Bearer {token}"})
        author = f"urn:li:person:{me['sub']}"
    if DRY:
        return f"dry run as {author}"
    h = {"Authorization": f"Bearer {token}", "LinkedIn-Version": LI_VERSION,
         "X-Restli-Protocol-Version": "2.0.0", "Content-Type": "application/json"}
    content = None
    if msg["card_path"]:
        _, _, init = request("POST", "https://api.linkedin.com/rest/images?action=initializeUpload",
                             {"initializeUploadRequest": {"owner": author}}, headers=h)
        v = init["value"]
        request("PUT", v["uploadUrl"], raw=msg["card_path"].read_bytes(),
                headers={"Authorization": f"Bearer {token}", "Content-Type": "image/png"})
        content = {"media": {"id": v["image"], "altText": msg["title"]}}
    body = {"author": author, "commentary": linkedin_escape(msg["text"]), "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
    if content:
        body["content"] = content
    _, headers, _ = request("POST", "https://api.linkedin.com/rest/posts", body, headers=h)
    return f"posted (id {headers.get('x-restli-id') or headers.get('X-RestLi-Id') or 'ok'})"


def post_via_make(hook: str, msg: dict) -> str:
    """
    Hand the post to a Make.com scenario (Custom webhook -> HTTP download ->
    LinkedIn "Create a Company Image Post"), which posts as the ResearchBoard Page.
    """
    if not msg["card_url"]:
        return "skipped (no image card today)"
    if DRY:
        return "dry run via Make"
    # Make gets the exact address we checked. The "?v=" makes it a fresh address, so a "Not Found" the
    # web cache remembered from before the card was published can't reach Make (that switched it off on Nov 10).
    import time
    image = msg["card_url"] + ("&" if "?" in msg["card_url"] else "?") + f"v={int(time.time())}"
    if not wait_until_live(image):
        raise RuntimeError("image card not online yet; not sent to Make (it would switch the scenario off)")
    payload = {"day": msg["day"], "title": msg["title"], "text": msg["text"],
               "link": msg["url"], "image_url": image}
    status, _, res = request("POST", hook, payload, headers={"Content-Type": "application/json"})
    return f"posted (sent to Make, HTTP {status}: {str(res)[:40]})"


def linkedin_escape(text: str) -> str:
    """LinkedIn's commentary field treats these characters as markup."""
    for ch in "\\|{}@[]()<>#*_~":
        text = text.replace(ch, "\\" + ch)
    # turn escaped hashtags back into real, clickable LinkedIn hashtags
    return re.sub(r"\\#(\w+)", lambda m: "{hashtag|\\#|" + m.group(1) + "}", text)


# --------------------------------------------------------------------------- Bluesky

BSKY = "https://bsky.social/xrpc"


def bluesky_facets(text: str) -> list[dict]:
    """Make links and #hashtags clickable (Bluesky needs UTF-8 byte offsets)."""
    facets = []
    for m in re.finditer(r"(https?://\S+|(?<!\w)[a-z0-9-]+\.[a-z]{2,}(?:/\S*)?)", text):
        start = len(text[:m.start()].encode()); end = start + len(m.group(0).encode())
        uri = m.group(0) if m.group(0).startswith("http") else "https://" + m.group(0)
        facets.append({"index": {"byteStart": start, "byteEnd": end},
                       "features": [{"$type": "app.bsky.richtext.facet#link", "uri": uri}]})
    for m in re.finditer(r"(?<!\w)#(\w+)", text):
        start = len(text[:m.start()].encode()); end = start + len(m.group(0).encode())
        facets.append({"index": {"byteStart": start, "byteEnd": end},
                       "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": m.group(1)}]})
    return facets


def post_bluesky(msg: dict) -> str:
    handle, password = env("BLUESKY_HANDLE").lstrip("@"), env("BLUESKY_APP_PASSWORD")
    if not (handle and password):
        return "skipped (no BLUESKY_HANDLE / BLUESKY_APP_PASSWORD)"
    text = msg.get("short") or msg["text"]
    if len(text) > 300:
        text = text[:297].rsplit("\n", 1)[0]
    if DRY:
        return f"dry run ({len(text)} chars)"
    h = {"Content-Type": "application/json"}
    _, _, sess = request("POST", f"{BSKY}/com.atproto.server.createSession",
                         {"identifier": handle, "password": password}, headers=h)
    auth = {"Authorization": f"Bearer {sess['accessJwt']}"}
    record = {"$type": "app.bsky.feed.post", "text": text, "langs": ["en"],
              "createdAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
              "facets": bluesky_facets(text)}
    if msg.get("card_path"):
        _, _, up = request("POST", f"{BSKY}/com.atproto.repo.uploadBlob", raw=msg["card_path"].read_bytes(),
                           headers={**auth, "Content-Type": "image/png"})
        record["embed"] = {"$type": "app.bsky.embed.images", "images": [
            {"alt": msg["title"], "image": up["blob"], "aspectRatio": {"width": 1200, "height": 630}}]}
    _, _, res = request("POST", f"{BSKY}/com.atproto.repo.createRecord",
                        {"repo": sess["did"], "collection": "app.bsky.feed.post", "record": record},
                        headers={**h, **auth})
    return f"posted ({res.get('uri', 'ok')})"


# --------------------------------------------------------------------------- main

def main() -> int:
    mode = env("SOCIAL_MODE") or "both"          # market | report | spotlight | both
    jobs = []
    if mode == "bd":                             # Bangladesh 24-hour post: Facebook only
        import country_watch
        jobs.append(("_bd", country_watch.compose()))
    if mode == "spotlight":
        import spotlight
        jobs.append(("_spotlight", spotlight.compose_spotlight()))
    if mode in ("market", "both"):
        jobs.append(("_market", compose_market()))
    if mode in ("report", "both"):
        jobs.append(("", compose()))
    log = json.loads(LOG.read_text(encoding="utf-8")) if LOG.exists() else {}
    changed = False
    for suffix, msg in jobs:
        kind = suffix.strip("_") or "report"
        if not msg:
            print(f"{kind}: nothing to post")
            continue
        print(f"----- {kind} message -----\n" + msg["text"] + "\n-------------------")
        platforms = (("facebook", post_facebook), ("linkedin", post_linkedin), ("bluesky", post_bluesky))
        if suffix == "_bd":
            platforms = platforms[:1]
        for name, fn in platforms:
            key = name + suffix
            done = log.get(key, [])
            if msg["day"] in done:
                print(f"{key}: already posted for {msg['day']}")
                continue
            try:
                result = fn(msg)
            except Exception as e:  # noqa: BLE001 - one platform must not block the other
                result = f"FAILED: {e}"
            print(f"{key}: {result}")
            if result.startswith("posted"):
                log[key] = (done + [msg["day"]])[-60:]
                changed = True
    if changed and not DRY:
        LOG.write_text(json.dumps(log, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
