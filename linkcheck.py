#!/usr/bin/env python3
"""Crawl a WordPress site and check every internal and external link.

Starts from the sitemap (wp-sitemap.xml) and the homepage, follows internal HTML pages,
and checks each unique link once. Writes a JSON report with broken links, links that
block automated checks, and internal redirects, each with the pages that use them.

  python3 linkcheck.py https://example.com
  python3 linkcheck.py https://example.com --max-pages 50 --out report.json
  python3 linkcheck.py https://example.com --format md
"""
import argparse
import concurrent.futures as cf
import html
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from urllib.parse import urljoin, urldefrag, urlparse

import requests
from bs4 import BeautifulSoup

SITE = os.environ.get("SITE", "").rstrip("/")
HOST = urlparse(SITE).netloc
MAX_PAGES = int(os.environ.get("MAX_PAGES", "600"))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 wp-link-check"
SKIP_PREFIX = ("mailto:", "tel:", "javascript:", "data:", "#", "sms:", "whatsapp:")
# Paths that are not public pages (logged-in tools, feeds, APIs).
SKIP_PATHS = re.compile(r"^/(wp-admin|wp-login\.php|wp-json|feed|comments/feed|xmlrpc\.php|desk|app/|\?s=)|/feed/?$|[?&]replytocom=")
# Sites that block bots / need login: report as "unverified", not broken.
SOFT_HOSTS = ("linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com", "threads.net", "tiktok.com",
              "quora.com", "reddit.com", "medium.com", "indeed.com", "glassdoor.com", "fiverr.com", "upwork.com",
              # These often answer automated checks from cloud servers with 403/404/timeouts but work in a browser.
              "ftc.gov", "intuit.com", "mckinsey.com", "hrblock.com", "sec.gov", "consumerfinance.gov", "finra.org",
              "ssa.gov", "pcaobus.org", "bls.gov", "hhs.gov", "etsy.com", "canva.com", "tableau.com", "businesswire.com")
# Share buttons are not citations; skip them.
SHARE = re.compile(r"(facebook\.com/sharer|linkedin\.com/sharing|reddit\.com/submit|twitter\.com/intent|x\.com/intent|pinterest\.com/pin/create|wa\.me/|api\.whatsapp\.com)")

s = requests.Session()
s.headers.update({"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9"})


def norm(u):
    u, _ = urldefrag(u)
    return u


def is_internal(u):
    n = urlparse(u).netloc
    return n == HOST or n == "www." + HOST


def sitemap_urls():
    out, todo, seen = [], [SITE + "/wp-sitemap.xml"], set()
    while todo:
        u = todo.pop()
        if u in seen:
            continue
        seen.add(u)
        try:
            r = s.get(u, timeout=30)
            root = ET.fromstring(r.content)
        except Exception as e:  # noqa: BLE001
            print("sitemap fail", u, e, file=sys.stderr)
            continue
        for loc in root.iter():
            if loc.tag.endswith("loc") and loc.text:
                t = loc.text.strip()
                (todo if t.endswith(".xml") else out).append(t)
    return out


def check(u):
    """Return (status, final_url, note)."""
    host = urlparse(u).netloc.lower()
    for attempt in range(2):
        try:
            r = s.head(u, timeout=20, allow_redirects=True)
            if r.status_code in (403, 405, 400, 404, 429, 500, 501, 503) or r.status_code >= 400:
                r = s.get(u, timeout=25, allow_redirects=True, stream=True)
                r.close()
            code = r.status_code
            if code == 429 and attempt == 0:
                time.sleep(3)
                continue
            note = ""
            if code in (401, 403, 429, 999) or (code >= 400 and any(host.endswith(h) for h in SOFT_HOSTS)):
                note = "blocks automated checks; open by hand"
            return code, r.url, note
        except requests.exceptions.SSLError as e:
            return -1, u, "SSL error: " + str(e)[:120]
        except requests.exceptions.RequestException as e:
            if attempt == 0:
                time.sleep(2)
                continue
            if any(host.endswith(h) for h in SOFT_HOSTS):
                return 0, u, "timed out for the checker (site blocks bots); open by hand"
            return -1, u, type(e).__name__ + ": " + str(e)[:120]
    return -1, u, "failed"


def markdown_report(broken):
    """Render one row per broken link, with all its referring pages."""
    def cell(url):
        escaped = html.escape(url, quote=False).replace("|", "&#124;").replace("`", "&#96;")
        return f"<code>{escaped}</code>"

    if not broken:
        return "No broken links found.\n"

    lines = ["| Broken link | Status | Linked from |", "| --- | --- | --- |"]
    for row in broken:
        pages = "<br>".join(cell(page) for page in row["pages"])
        lines.append(f'| {cell(row["url"])} | {row["status"]} | {pages} |')
    return "\n".join(lines) + "\n"


def main():
    global SITE, HOST, MAX_PAGES
    ap = argparse.ArgumentParser(description="Check every link on a WordPress site.")
    ap.add_argument("site", nargs="?", default=SITE, help="site root, e.g. https://example.com (or set SITE)")
    ap.add_argument("--max-pages", type=int, default=MAX_PAGES, help="stop crawling after this many pages (default 600)")
    ap.add_argument("--format", choices=("json", "md"), default="json", help="report format (default: json)")
    ap.add_argument("--out", help="report path (default: link-check.json or link-check.md)")
    args = ap.parse_args()
    if not args.site:
        ap.error("give the site URL, e.g. python3 linkcheck.py https://example.com")
    if args.out is None:
        args.out = f"link-check.{args.format}"
    SITE, MAX_PAGES = args.site.rstrip("/"), args.max_pages
    HOST = urlparse(SITE).netloc
    t0 = time.time()
    start = [SITE + "/"] + sitemap_urls()
    queue, pages_seen = list(dict.fromkeys(norm(x) for x in start)), set()
    links = defaultdict(set)  # target -> pages that link to it
    anchors = {}
    pages = 0
    while queue and pages < MAX_PAGES:
        page = queue.pop(0)
        if page in pages_seen:
            continue
        pages_seen.add(page)
        try:
            r = s.get(page, timeout=30)
        except requests.exceptions.RequestException as e:
            links[page].add("(start)")
            continue
        pages += 1
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            if not h or h.startswith(SKIP_PREFIX):
                continue
            u = norm(urljoin(r.url, h))
            if not u.startswith("http") or SHARE.search(u):
                continue
            if is_internal(u) and SKIP_PATHS.search(urlparse(u).path + ("?" + urlparse(u).query if urlparse(u).query else "")):
                continue
            links[u].add(page)
            anchors.setdefault(u, a.get_text(" ", strip=True)[:80])
            if is_internal(u) and u not in pages_seen and not re.search(r"\.(png|jpe?g|webp|gif|svg|pdf|zip|apk|xml|txt|ico|woff2?)$", u, re.I):
                if "/page/" not in u:
                    queue.append(u)
        for tag, attr in (("img", "src"), ("link", "href"), ("script", "src")):
            for el in soup.find_all(tag, **{attr: True}):
                u = norm(urljoin(r.url, el[attr]))
                if is_internal(u) and tag == "img":
                    links[u].add(page)

    targets = sorted(links)
    print(f"crawled {pages} pages, checking {len(targets)} unique links", file=sys.stderr)
    results = {}
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        for u, res in zip(targets, ex.map(check, targets)):
            results[u] = res

    broken, soft, redirects = [], [], []
    for u in targets:
        code, final, note = results[u]
        pages_for_link = sorted(links[u])
        row = {"url": u, "status": code, "text": anchors.get(u, ""), "internal": is_internal(u),
               "pages": pages_for_link[:15], "page_count": len(pages_for_link)}
        if note and code != -1:  # includes code 0 = soft timeout
            row["note"] = note
            soft.append(row)
        elif code == -1 or code >= 400:
            row["note"] = note
            if args.format == "md":
                row["pages"] = pages_for_link
            broken.append(row)
        elif norm(final).rstrip("/") != u.rstrip("/") and is_internal(u):
            row["final"] = final
            redirects.append(row)
    out = {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "site": SITE,
        "pages_crawled": pages,
        "links_checked": len(targets),
        "internal_links": sum(1 for u in targets if is_internal(u)),
        "external_links": sum(1 for u in targets if not is_internal(u)),
        "broken_count": len(broken),
        "broken": sorted(broken, key=lambda r: (not r["internal"], -r["page_count"])),
        "unverified": soft,
        "internal_redirects": redirects,
        "seconds": round(time.time() - t0),
    }
    folder = os.path.dirname(args.out)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        if args.format == "md":
            f.write(markdown_report(out["broken"]))
        else:
            json.dump(out, f, indent=1)
    print(json.dumps({k: out[k] for k in ("pages_crawled", "links_checked", "broken_count")}))


if __name__ == "__main__":
    main()
