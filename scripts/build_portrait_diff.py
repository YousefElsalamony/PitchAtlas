import argparse
import html
import json
import re
import shutil
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import pandas as pd

USER_AGENT = "PitchAtlasBot/1.4 (https://github.com/pitchatlas; pitchatlas-data@example.org) python-urllib"
TSDB_URL = "https://www.thesportsdb.com/api/v1/json/123/searchplayers.php"
WD_API_URL = "https://www.wikidata.org/w/api.php"
COMMONS_API_URL = "https://commons.wikimedia.org/w/api.php"

PREFERRED_WIKIS = [
    ("enwiki", "en"), ("dewiki", "de"), ("eswiki", "es"), ("frwiki", "fr"),
    ("ptwiki", "pt"), ("itwiki", "it"), ("nlwiki", "nl"), ("trwiki", "tr"),
    ("plwiki", "pl"), ("ruwiki", "ru"), ("hrwiki", "hr"), ("srwiki", "sr"),
    ("bgwiki", "bg"), ("arwiki", "ar"), ("fawiki", "fa"), ("zhwiki", "zh"),
    ("kowiki", "ko"), ("dawiki", "da"),
]

FOOTBALLER_QIDS = {"Q937857", "Q628099", "Q193592"}
BAD_IMG_RE = re.compile(
    r"(flag|coat[_ ]of[_ ]arms|emblem|logo|crest|kit[_ ]|jersey|shirt|stadium|"
    r"map|icon|placeholder|silhouette|no[_ ]image|blank|signature|autograph|"
    r"medal|trophy|ball[_ ]|soccer[_ ]ball|\.svg(\?|$))",
    re.I,
)
FOOTBALL_DESC_RE = re.compile(
    r"\b(football|soccer|striker|midfielder|defender|goalkeeper|winger|forward|manager)\b",
    re.I,
)

EXTRA_CHAR_MAP = str.maketrans({
    "ø": "o", "Ø": "O", "ł": "l", "Ł": "L",
    "đ": "d", "Đ": "D", "ß": "ss", "æ": "ae",
    "Æ": "AE", "œ": "oe", "Œ": "OE", "ı": "i",
})

ALIAS_TO_MANIFEST_SLUGS = {
    "zizo": ["ahmed-sayed", "ahmed-sayed-zizo", "zizo"],
    "ahmed-sayed-zizo": ["ahmed-sayed", "ahmed-sayed-zizo", "zizo"],
    "ahmed-sayed": ["ahmed-sayed", "ahmed-sayed-zizo", "zizo"],
    "sodiq-ougola": ["sodiq-ougola", "sodiq-awujoola"],
    "sodiq-awujoola": ["sodiq-awujoola", "sodiq-ougola"],
}

def clean_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "").translate(EXTRA_CHAR_MAP))
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")

def legacy_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")

def extract_year(val) -> int | None:
    m = re.search(r"(18\d{2}|19\d{2}|20\d{2})", str(val or ""))
    return int(m.group(1)) if m else None

def era_ok(born_str: str | None, active_years: set[int]) -> bool:
    if not active_years or not born_str:
        return True
    by = extract_year(born_str)
    if not by:
        return True
    return (min(active_years) - by >= 14) and (max(active_years) - by <= 55)

def is_good_image_url(url: str | None) -> bool:
    if not url or not url.startswith("http"):
        return False
    return not bool(BAD_IMG_RE.search(urllib.parse.unquote(url)))

def http_get_json(url: str, max_retries: int = 3, max_wait: int = 15) -> dict | None:
    for attempt in range(max_retries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (429, 502, 503, 504) and attempt < max_retries - 1:
                ra = e.headers.get("Retry-After")
                raw_wait = int(ra) if (ra and ra.isdigit()) else 3 * (2 ** attempt)
                if raw_wait > max_wait:
                    print(f"  [SKIP] HTTP 429 ({raw_wait}s backoff) on {urllib.parse.urlparse(url).netloc}")
                    return None
                time.sleep(raw_wait)
                continue
            return None
        except Exception:
            if attempt < max_retries - 1:
                time.sleep(1.5)
                continue
            return None
    return None

def download_bytes(url: str, max_retries: int = 3) -> tuple[bytes | None, str]:
    for attempt in range(max_retries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                raw = resp.read()
                if len(raw) < 2000 or "text/html" in ctype or "svg" in ctype:
                    return None, ctype
                return raw, ctype
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503, 504) and attempt < max_retries - 1:
                time.sleep(3 * (attempt + 1))
                continue
            return None, ""
        except Exception:
            if attempt < max_retries - 1:
                time.sleep(1.5)
                continue
            return None, ""
    return None, ""

def load_deduped_players() -> list[dict]:
    files = [
        Path("artifacts/gold/history/season_top_scorers.parquet"),
        Path("artifacts/gold/history/player_season_roster.parquet"),
        Path("artifacts/gold/history/awards_history.parquet"),
    ]
    raw_rows = []
    slug_qid_years = defaultdict(lambda: defaultdict(list))

    for p in files:
        if not p.exists():
            continue
        df = pd.read_parquet(p)
        yr_col = next((c for c in ("season_label", "year", "season") if c in df.columns), None)
        for _, r in df.iterrows():
            name = str(r.get("player_name", "") or "").strip()
            if not name or name.lower() == "nan":
                continue
            qid = str(r.get("player_qid", "") or "").strip()
            if not re.match(r"^Q\d+$", qid):
                qid = ""
            durl = str(r.get("direct_headshot_url", "") or "").strip()
            if not durl.startswith("http"):
                durl = ""
            yr = extract_year(r.get(yr_col)) if yr_col else None
            slug = clean_slug(name)
            if qid and yr:
                slug_qid_years[slug][qid].append(yr)
            elif qid:
                slug_qid_years[slug][qid]
            raw_rows.append((name, slug, qid, yr, durl))

    entries = {}
    for name, slug, qid, yr, durl in raw_rows:
        resolved_qid = qid
        if not resolved_qid and slug in slug_qid_years:
            cand_qids = slug_qid_years[slug]
            if len(cand_qids) == 1:
                only_q, yrs = next(iter(cand_qids.items()))
                if not yr or not yrs or (min(yrs) - 15 <= yr <= max(yrs) + 15):
                    resolved_qid = only_q
            elif yr:
                era_hits = [q for q, yrs in cand_qids.items() if yrs and min(yrs) - 15 <= yr <= max(yrs) + 15]
                if len(era_hits) == 1:
                    resolved_qid = era_hits[0]

        dedup_key = resolved_qid or f"slug:{slug}"
        if dedup_key not in entries:
            entries[dedup_key] = {
                "key": dedup_key,
                "name": name,
                "slug": slug,
                "legacy_slug": legacy_slug(name),
                "qid": resolved_qid,
                "direct_url": durl,
                "years": set(),
            }
        if yr:
            entries[dedup_key]["years"].add(yr)
        if durl and not entries[dedup_key]["direct_url"]:
            entries[dedup_key]["direct_url"] = durl
        if len(name) > len(entries[dedup_key]["name"]):
            entries[dedup_key]["name"] = name

    return sorted(entries.values(), key=lambda d: (d["slug"], d["qid"]))

def classify_tier(path: str) -> str:
    low = path.lower()
    if "portrait_verified" in low:
        return "portrait_verified"
    if "studio_365" in low:
        return "studio_365"
    if low.endswith(".webp"):
        return "exact_season_webp"
    return "existing_local"

def resolve_existing_portrait(player: dict, manifest: dict, public_dir: Path) -> tuple[str, str]:
    canon = manifest.get("by_player_canonical", {})
    bseason = manifest.get("by_player_season", {})

    slugs = []
    for s in (player["slug"], player["legacy_slug"]):
        slugs.extend(ALIAS_TO_MANIFEST_SLUGS.get(s, [s]))
    slugs = list(dict.fromkeys(slugs))

    for s in slugs:
        val = canon.get(s)
        path = val if isinstance(val, str) else (val.get("path") or val.get("url") if isinstance(val, dict) else None)
        if path and (public_dir / path.lstrip("/")).exists():
            return path, classify_tier(path)

    for s in slugs:
        sks = sorted(k for k in bseason if k.startswith(f"{s}::"))
        for sk in reversed(sks):
            val = bseason[sk]
            path = val if isinstance(val, str) else (val.get("path") or val.get("url") if isinstance(val, dict) else None)
            if path and (public_dir / path.lstrip("/")).exists():
                return path, classify_tier(path)

    return "", "MISSING"

def resolve_missing_qid(player: dict) -> str:
    for q_text in (player["name"], f"{player['name']} footballer"):
        params = urllib.parse.urlencode({
            "action": "wbsearchentities",
            "search": q_text,
            "language": "en",
            "type": "item",
            "limit": 15,
            "format": "json",
        })
        data = http_get_json(f"{WD_API_URL}?{params}")
        time.sleep(0.25)
        if not data:
            continue
        cand_ids = [
            item["id"]
            for item in data.get("search", [])
            if FOOTBALL_DESC_RE.search(item.get("description") or "") or not item.get("description")
        ]
        if not cand_ids:
            continue
        ent_params = urllib.parse.urlencode({
            "action": "wbgetentities",
            "ids": "|".join(cand_ids),
            "props": "claims",
            "format": "json",
        })
        edata = http_get_json(f"{WD_API_URL}?{ent_params}")
        time.sleep(0.25)
        if not edata:
            continue
        for q in cand_ids:
            claims = edata.get("entities", {}).get(q, {}).get("claims", {})
            occs = {
                c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
                for c in claims.get("P106", [])
            }
            if not (occs & FOOTBALLER_QIDS):
                continue
            p569 = claims.get("P569", [])
            born = p569[0].get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("time") if p569 else None
            if era_ok(born, player["years"]):
                return q
    return ""

def fetch_wd_meta_batch(qids: list[str]) -> dict[str, dict]:
    out = {}
    for i in range(0, len(qids), 30):
        chunk = qids[i:i + 30]
        params = urllib.parse.urlencode({
            "action": "wbgetentities",
            "ids": "|".join(chunk),
            "props": "claims|sitelinks",
            "format": "json",
        })
        data = http_get_json(f"{WD_API_URL}?{params}")
        if not data:
            continue
        for q, ent in data.get("entities", {}).items():
            claims = ent.get("claims", {})
            p18_url = ""
            for c in claims.get("P18", []):
                fname = c.get("mainsnak", {}).get("datavalue", {}).get("value")
                if fname and not BAD_IMG_RE.search(fname):
                    p18_url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{urllib.parse.quote(fname)}?width=450"
                    break
            p373_cat = ""
            p373 = claims.get("P373", [])
            if p373:
                p373_cat = p373[0].get("mainsnak", {}).get("datavalue", {}).get("value") or ""
            sitelinks = {k: v.get("title", "") for k, v in ent.get("sitelinks", {}).items() if v.get("title")}
            out[q] = {"p18": p18_url, "p373": p373_cat, "sitelinks": sitelinks}
        time.sleep(0.5)
    return out

def batch_wiki_pageimages(lang: str, titles: list[str]) -> dict[str, str]:
    """Fetch pageimages for up to 40 titles per single MediaWiki API request."""
    out = {}
    unique_titles = list(dict.fromkeys(t for t in titles if t))
    for i in range(0, len(unique_titles), 40):
        chunk = unique_titles[i:i + 40]
        params = urllib.parse.urlencode({
            "action": "query",
            "titles": "|".join(chunk),
            "redirects": 1,
            "prop": "pageimages",
            "piprop": "thumbnail",
            "pilicense": "any",
            "pithumbsize": 500,
            "format": "json",
        })
        data = http_get_json(f"https://{lang}.wikipedia.org/w/api.php?{params}")
        time.sleep(0.35)
        if not data:
            continue
        qblock = data.get("query", {})
        norm_map = {n["from"]: n["to"] for n in qblock.get("normalized", [])}
        redir_map = {r["from"]: r["to"] for r in qblock.get("redirects", [])}
        page_thumbs = {}
        for page in qblock.get("pages", {}).values():
            src = (page.get("thumbnail") or {}).get("source")
            if is_good_image_url(src):
                page_thumbs[page.get("title", "")] = src
        for orig in chunk:
            cur = norm_map.get(orig, orig)
            cur = redir_map.get(cur, cur)
            if cur in page_thumbs:
                out[orig] = page_thumbs[cur]
    return out

def probe_commons_category(cat: str) -> str | None:
    if not cat:
        return None
    params = urllib.parse.urlencode({
        "action": "query",
        "list": "categorymembers",
        "cmtitle": f"Category:{cat}",
        "cmtype": "file",
        "cmlimit": 12,
        "format": "json",
    })
    data = http_get_json(f"{COMMONS_API_URL}?{params}")
    time.sleep(0.25)
    if not data:
        return None
    for m in data.get("query", {}).get("categorymembers", []):
        fname = m.get("title", "").replace("File:", "", 1)
        if re.search(r"\.(jpe?g|png|webp)$", fname, re.I) and not BAD_IMG_RE.search(fname):
            return f"https://commons.wikimedia.org/wiki/Special:FilePath/{urllib.parse.quote(fname)}?width=450"
    return None

def probe_tsdb(player: dict, force: bool = False) -> tuple[str | None, str]:
    if not force and player["years"] and max(player["years"]) < 2015:
        return None, ""
    ascii_name = unicodedata.normalize("NFKD", player["name"].translate(EXTRA_CHAR_MAP)).encode("ascii", "ignore").decode("ascii")
    queries = list(dict.fromkeys([player["name"], ascii_name]))
    target_slug = player["slug"]

    for qname in queries:
        params = urllib.parse.urlencode({"p": qname})
        data = http_get_json(f"{TSDB_URL}?{params}")
        time.sleep(2.1)
        if not data:
            continue
        for p in (data.get("player") or []):
            if (p.get("strSport") or "").lower() != "soccer":
                continue
            cand_slug = clean_slug(p.get("strPlayer") or "")
            alt_slugs = {clean_slug(x) for x in re.split(r"[,;/]", p.get("strPlayerAlternate") or "") if x.strip()}
            if cand_slug != target_slug and target_slug not in alt_slugs:
                continue
            if not era_ok(p.get("dateBorn"), player["years"]):
                continue
            for field, tag in (("strCutout", "TSDB_CUTOUT"), ("strThumb", "TSDB_THUMB")):
                url = (p.get(field) or "").strip()
                if url:
                    return url, tag
    return None, ""

def render_html(rows: list[dict], out_path: Path):
    cards = []
    for r in rows:
        cur_img = (
            f'<img src="frontend/public{html.escape(r["existing_path"])}" alt="current" />'
            if r["existing_path"] else '<div class="empty">NO LOCAL PORTRAIT</div>'
        )
        cand_img = (
            f'<img src="{html.escape(r["cand_url"])}" alt="candidate" />'
            if r["cand_url"] else '<div class="empty">MISS</div>'
        )
        cards.append(f"""
        <div class="card {r['action'].lower()}">
          <div class="hdr">
            <strong>{html.escape(r['name'])}</strong>
            <span class="qid">{html.escape(r['qid'] or 'no-QID')}</span>
            <span class="badge">{html.escape(r['action'])}</span>
          </div>
          <div class="pair">
            <div class="col">
              <div class="lbl">Current: {html.escape(r['existing_tier'])}</div>
              {cur_img}
              <div class="path">{html.escape(r['existing_path'] or '-')}</div>
            </div>
            <div class="col">
              <div class="lbl">Probe: {html.escape(r['cand_source'])}</div>
              {cand_img}
            </div>
          </div>
        </div>""")

    doc = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>PitchAtlas Portrait Diff</title>
<style>
body{{background:#0f1115;color:#e6e8ec;font-family:system-ui,sans-serif;margin:24px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(380px,1fr));gap:16px}}
.card{{background:#181c24;border:1px solid #2b3240;border-radius:10px;padding:12px}}
.card.fill_missing{{border-color:#2ea043}}.card.upgrade_candidate{{border-color:#388bfd}}
.card.true_miss{{border-color:#f85149}}.card.keep_existing{{border-color:#6e7681}}
.hdr{{display:flex;gap:8px;align-items:center;margin-bottom:10px;flex-wrap:wrap}}
.qid{{color:#8b949e;font-size:12px}}.badge{{margin-left:auto;font-size:11px;padding:2px 8px;border-radius:99px;background:#262d3d}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}
.col{{background:#11141a;border-radius:8px;padding:8px;text-align:center}}
.lbl{{font-size:11px;color:#9da7b3;margin-bottom:6px}}.path{{font-size:10px;color:#6e7681;margin-top:4px;word-break:break-all}}
img{{max-width:100%;height:150px;object-fit:contain;border-radius:6px}}
.empty{{height:150px;display:flex;align-items:center;justify-content:center;color:#6e7681;font-size:12px}}
</style></head><body>
<h2>PitchAtlas Deduplicated Portrait Diff ({len(rows)} probed)</h2>
<div class="grid">{''.join(cards)}</div>
</body></html>"""
    out_path.write_text(doc, encoding="utf-8")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--players", help="Comma-separated player names to probe")
    parser.add_argument("--missing-only", action="store_true", help="Only probe players missing a local portrait")
    parser.add_argument("--list-missing", action="store_true", help="List missing players and exit")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out", default="qid_portrait_diff.html")
    parser.add_argument("--apply-missing", action="store_true", help="Download & register FILL_MISSING portraits only")
    args = parser.parse_args()

    public_dir = Path("frontend/public")
    manifest_p = public_dir / "players/manifest.json"
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))

    all_players = load_deduped_players()
    for p in all_players:
        p["existing_path"], p["existing_tier"] = resolve_existing_portrait(p, manifest, public_dir)

    missing_list = [p for p in all_players if p["existing_tier"] == "MISSING"]
    print(f"Deduplicated unique players: {len(all_players)} | Existing local: {len(all_players) - len(missing_list)} | Truly missing: {len(missing_list)}")

    if args.list_missing:
        for p in missing_list:
            print(f"  {p['name']} | slug={p['slug']} | qid={p['qid'] or '-'} | yrs={sorted(p['years'])[:4]}")
        return

    queue = all_players
    force_tsdb = False
    if args.players:
        wanted = {clean_slug(x.strip()) for x in args.players.split(",") if x.strip()}
        queue = [p for p in queue if p["slug"] in wanted]
        force_tsdb = True
    if args.missing_only:
        queue = [p for p in queue if p["existing_tier"] == "MISSING"]
    if args.limit > 0:
        queue = queue[:args.limit]

    # Step 1: Resolve QIDs for no-QID players
    for p in queue:
        if not p["qid"]:
            found_q = resolve_missing_qid(p)
            if found_q:
                p["qid"] = found_q
                print(f"  [QID] Resolved {p['name']} -> {found_q}")

    # Step 2: Batch Wikidata P18 + sitelinks + Commons P373
    wd_qids = list(dict.fromkeys(p["qid"] for p in queue if p["qid"]))
    wd_meta = fetch_wd_meta_batch(wd_qids) if wd_qids else {}

    # Step 3: Fast per-player direct URL, TSDB (modern only), and Wikidata P18
    found: dict[str, tuple[str, str]] = {}
    for p in queue:
        if p["direct_url"] and is_good_image_url(p["direct_url"]):
            found[p["key"]] = (p["direct_url"], "PARQUET_DIRECT")
            continue
        u, src = probe_tsdb(p, force=force_tsdb)
        if u:
            found[p["key"]] = (u, src)
            continue
        meta = wd_meta.get(p["qid"], {}) if p["qid"] else {}
        if meta.get("p18"):
            found[p["key"]] = (meta["p18"], f"WIKIDATA({p['qid']})")

    # Step 4: Batched multi-language Wikipedia pageimages (1 HTTP call per language!)
    for site_key, lang in PREFERRED_WIKIS:
        batch_map = {}  # title -> list[player_key]
        for p in queue:
            if p["key"] in found or not p["qid"]:
                continue
            title = wd_meta.get(p["qid"], {}).get("sitelinks", {}).get(site_key)
            if title:
                batch_map.setdefault(title, []).append(p["key"])
        if not batch_map:
            continue
        thumbs = batch_wiki_pageimages(lang, list(batch_map.keys()))
        for title, img_url in thumbs.items():
            for pkey in batch_map[title]:
                found.setdefault(pkey, (img_url, f"WIKI_{lang.upper()}"))

    # Step 5: Commons category P373 for any remaining players with a category
    for p in queue:
        if p["key"] in found or not p["qid"]:
            continue
        cat = wd_meta.get(p["qid"], {}).get("p373")
        if cat:
            img = probe_commons_category(cat)
            if img:
                found[p["key"]] = (img, "COMMONS_CAT")

    results = []
    for i, p in enumerate(queue, 1):
        cand_url, cand_source = found.get(p["key"], ("", ""))
        if p["existing_path"] and cand_url:
            action = "UPGRADE_CANDIDATE"
        elif p["existing_path"] and not cand_url:
            action = "KEEP_EXISTING"
        elif not p["existing_path"] and cand_url:
            action = "FILL_MISSING"
        else:
            action = "TRUE_MISS"

        print(f"[{i}/{len(queue)}] {p['name']} ({p['qid'] or 'no-QID'}) -> {cand_source or 'MISS'} | local={p['existing_tier']} => {action}")
        results.append({
            **p,
            "cand_url": cand_url,
            "cand_source": cand_source or "MISS",
            "action": action,
        })

    out_p = Path(args.out)
    render_html(results, out_p)
    fill_cnt = sum(1 for r in results if r["action"] == "FILL_MISSING")
    miss_cnt = sum(1 for r in results if r["action"] == "TRUE_MISS")
    print(f"\nWrote {out_p} | FILL_MISSING={fill_cnt} | TRUE_MISS={miss_cnt}")

    if args.apply_missing and fill_cnt:
        filled = 0
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        for r in results:
            if r["action"] != "FILL_MISSING":
                continue
            raw, ctype = download_bytes(r["cand_url"])
            if not raw:
                print(f"  [SKIP] Download failed/invalid for {r['name']}")
                continue
            ext = ".png" if ("png" in ctype or r["cand_source"] == "TSDB_CUTOUT") else (".webp" if "webp" in ctype else ".jpg")
            rel = f"/players/{r['slug']}/canonical{ext}"
            dest = public_dir / rel.lstrip("/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            manifest.setdefault("by_player_canonical", {})[r["slug"]] = rel
            filled += 1
            time.sleep(0.35)
        if filled:
            shutil.copy2(manifest_p, manifest_p.with_name(f"{manifest_p.name}.{stamp}.bak"))
            manifest_p.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"[APPLIED] Downloaded & registered {filled} missing portraits in {manifest_p}")

if __name__ == "__main__":
    main()
