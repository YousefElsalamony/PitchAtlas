import argparse
import json
import re
import shutil
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import pandas as pd

USER_AGENT = "PitchAtlasMasterSync/2.0 (https://github.com/pitchatlas; pitchatlas-data@example.org) python-urllib"
SPARQL_URL = "https://query.wikidata.org/sparql"
WD_API_URL = "https://www.wikidata.org/w/api.php"
COMMONS_API_URL = "https://commons.wikimedia.org/w/api.php"
TSDB_URL = "https://www.thesportsdb.com/api/v1/json/123/searchplayers.php"

TSDB_LOCK = threading.Lock()
LAST_TSDB_TS = 0.0

AWARDS_CATALOG = [
    {"award_id": "BALLON_DOR", "award_name": "Ballon d'Or", "gender": "men", "qid": "Q166177", "min_year": 1956},
    {"award_id": "FIFA_BALLON_DOR", "award_name": "FIFA Ballon d'Or", "gender": "men", "qid": "Q2291862", "min_year": 2010},
    {"award_id": "FIFA_WORLD_PLAYER", "award_name": "FIFA World Player of the Year", "gender": "men", "qid": "Q182529", "min_year": 1991},
    {"award_id": "FIFA_BEST_MEN", "award_name": "The Best FIFA Men's Player", "gender": "men", "qid": "Q28156245", "min_year": 2016},
    {"award_id": "UEFA_MEN_POTY", "award_name": "UEFA Men's Player of the Year", "gender": "men", "qid": "Q260117", "min_year": 2011},
    {"award_id": "EUROPEAN_GOLDEN_SHOE", "award_name": "European Golden Shoe", "gender": "men", "qid": "Q233454", "min_year": 1968},
    {"award_id": "BALLON_DOR_FEMININ", "award_name": "Ballon d'Or Féminin", "gender": "women", "qid": "Q59411480", "min_year": 2018},
]

PREFERRED_WIKIS = [
    ("enwiki", "en"), ("dewiki", "de"), ("eswiki", "es"), ("frwiki", "fr"),
    ("ptwiki", "pt"), ("itwiki", "it"), ("nlwiki", "nl"), ("trwiki", "tr"),
    ("plwiki", "pl"), ("ruwiki", "ru"), ("hrwiki", "hr"), ("bgwiki", "bg"),
    ("arwiki", "ar"), ("fawiki", "fa"), ("zhwiki", "zh"), ("kowiki", "ko"),
]

BAD_IMG_RE = re.compile(
    r"(flag|coat[_ ]of[_ ]arms|emblem|logo|crest|kit[_ ]|jersey|shirt|stadium|"
    r"map|icon|placeholder|silhouette|no[_ ]image|blank|signature|autograph|"
    r"medal|trophy|ball[_ ]|soccer[_ ]ball|\.svg(\?|$))",
    re.I,
)
NAT_TEAM_RE = re.compile(r"\s*(men'?s|women'?s)?\s*national\s+(association\s+)?(football|soccer)\s+team$", re.I)

EXTRA_CHAR_MAP = str.maketrans({
    "ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D",
    "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ı": "i",
})

def clean_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "").translate(EXTRA_CHAR_MAP))
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")

def safe_str(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    return "" if s.lower() == "nan" else s

def http_get_json(url: str, max_retries: int = 3) -> dict | None:
    for attempt in range(max_retries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (429, 502, 503, 504) and attempt < max_retries - 1:
                ra = e.headers.get("Retry-After")
                wait = min(12, int(ra)) if (ra and ra.isdigit()) else 2 * (attempt + 1)
                time.sleep(wait)
                continue
            return None
        except Exception:
            if attempt < max_retries - 1:
                time.sleep(1.5)
                continue
            return None
    return None

def sparql_query(query: str) -> list[dict]:
    params = urllib.parse.urlencode({"query": query, "format": "json"})
    data = http_get_json(f"{SPARQL_URL}?{params}")
    if not data:
        return []
    return data.get("results", {}).get("bindings", [])

def backup_file(p: Path, stamp: str):
    if p.exists():
        shutil.copy2(p, p.with_name(f"{p.name}.{stamp}.bak"))

# ---------------------------------------------------------------------------
# PHASE 1: Fetch missing FIFA / UEFA / Golden Shoe / Women's Ballon d'Or
# ---------------------------------------------------------------------------
def fetch_award_from_wd(spec: dict) -> list[dict]:
    qid = spec["qid"]
    query = f"""
    SELECT ?player ?playerLabel ?genderId ?time ?rank ?points ?clubLabel ?sportCountryLabel ?citizenLabel WHERE {{
      ?player p:P166 ?st .
      ?st ps:P166 wd:{qid} .
      OPTIONAL {{ ?st pq:P585 ?time . }}
      OPTIONAL {{ ?st pq:P1352 ?rank . }}
      OPTIONAL {{ ?st pq:P1358 ?points . }}
      OPTIONAL {{ ?st pq:P54 ?club . }}
      OPTIONAL {{ ?player wdt:P21 ?genderId . }}
      OPTIONAL {{ ?player wdt:P1532 ?sportCountry . }}
      OPTIONAL {{ ?player wdt:P27 ?citizen . }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    """
    rows = sparql_query(query)
    dedup = {}
    for b in rows:
        p_uri = b.get("player", {}).get("value", "")
        pqid = p_uri.rsplit("/", 1)[-1]
        pname = b.get("playerLabel", {}).get("value", "")
        if not pname or re.match(r"^Q\d+$", pname):
            continue
        t_val = b.get("time", {}).get("value", "")
        m_yr = re.search(r"(19\d{2}|20\d{2})", t_val)
        if not m_yr:
            continue
        yr = int(m_yr.group(1))
        if yr < spec["min_year"] or yr > 2027:
            continue

        g_uri = b.get("genderId", {}).get("value", "")
        g_qid = g_uri.rsplit("/", 1)[-1]
        if g_qid == "Q6581072":
            player_gender = "women"
        elif g_qid == "Q6581097":
            player_gender = "men"
        else:
            player_gender = spec["gender"]

        # Strict gender guard: never allow women inside men's awards or men inside women's awards
        if player_gender != spec["gender"]:
            continue

        rank_raw = b.get("rank", {}).get("value")
        try:
            rank = int(float(rank_raw)) if rank_raw else 1
        except ValueError:
            rank = 1
        pts_raw = b.get("points", {}).get("value")
        try:
            pts = float(pts_raw) if pts_raw else None
        except ValueError:
            pts = None

        club = b.get("clubLabel", {}).get("value", "")
        if re.match(r"^Q\d+$", club):
            club = ""
        club = NAT_TEAM_RE.sub("", club).strip()

        nat = b.get("sportCountryLabel", {}).get("value", "") or b.get("citizenLabel", {}).get("value", "")
        if re.match(r"^Q\d+$", nat):
            nat = ""

        key = (spec["award_id"], yr, pqid)
        if key not in dedup or (club and not dedup[key]["club_name"]):
            dedup[key] = {
                "award_id": spec["award_id"],
                "award_name": spec["award_name"],
                "gender": spec["gender"],
                "year": yr,
                "season_label": f"{yr - 1}/{str(yr)[-2:]}",
                "rank": rank,
                "player_id": clean_slug(pname),
                "player_name": pname,
                "player_qid": pqid,
                "club_name": club,
                "nationality": nat,
                "points": pts,
                "source": "wikidata_master_sync",
            }
    return list(dedup.values())

# ---------------------------------------------------------------------------
# PHASE 2: Batch Wikidata P21 (gender) + P18 + sitelinks in parallel
# ---------------------------------------------------------------------------
def fetch_wd_entities_parallel(qids: list[str]) -> dict[str, dict]:
    chunks = [qids[i:i + 45] for i in range(0, len(qids), 45)]
    out = {}

    def _fetch_chunk(chunk):
        params = urllib.parse.urlencode({
            "action": "wbgetentities",
            "ids": "|".join(chunk),
            "props": "claims|sitelinks",
            "format": "json",
        })
        data = http_get_json(f"{WD_API_URL}?{params}")
        res = {}
        if not data:
            return res
        for q, ent in data.get("entities", {}).items():
            claims = ent.get("claims", {})
            # P21 sex/gender
            g_ids = {c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id") for c in claims.get("P21", [])}
            gender = "women" if "Q6581072" in g_ids else ("men" if "Q6581097" in g_ids else "men")
            # P18 portrait
            p18 = ""
            for c in claims.get("P18", []):
                fname = c.get("mainsnak", {}).get("datavalue", {}).get("value")
                if fname and not BAD_IMG_RE.search(fname):
                    p18 = f"https://commons.wikimedia.org/wiki/Special:FilePath/{urllib.parse.quote(fname)}?width=450"
                    break
            # P373 commons category
            p373 = ""
            c373 = claims.get("P373", [])
            if c373:
                p373 = c373[0].get("mainsnak", {}).get("datavalue", {}).get("value") or ""
            sitelinks = {k: v.get("title", "") for k, v in ent.get("sitelinks", {}).items() if v.get("title")}
            res[q] = {"gender": gender, "p18": p18, "p373": p373, "sitelinks": sitelinks}
        return res

    with ThreadPoolExecutor(max_workers=6) as ex:
        for fut in as_completed([ex.submit(_fetch_chunk, ch) for ch in chunks]):
            out.update(fut.result())
    return out

def batch_wiki_pageimages(lang: str, titles: list[str]) -> dict[str, str]:
    out = {}
    uniq = list(dict.fromkeys(t for t in titles if t))
    for i in range(0, len(uniq), 45):
        chunk = uniq[i:i + 45]
        params = urllib.parse.urlencode({
            "action": "query", "titles": "|".join(chunk), "redirects": 1,
            "prop": "pageimages", "piprop": "thumbnail", "pilicense": "any",
            "pithumbsize": 500, "format": "json",
        })
        data = http_get_json(f"https://{lang}.wikipedia.org/w/api.php?{params}")
        if not data:
            continue
        qb = data.get("query", {})
        nmap = {n["from"]: n["to"] for n in qb.get("normalized", [])}
        rmap = {r["from"]: r["to"] for r in qb.get("redirects", [])}
        thumbs = {}
        for page in qb.get("pages", {}).values():
            src = (page.get("thumbnail") or {}).get("source")
            if src and not BAD_IMG_RE.search(urllib.parse.unquote(src)):
                thumbs[page.get("title", "")] = src
        for orig in chunk:
            cur = rmap.get(nmap.get(orig, orig), nmap.get(orig, orig))
            if cur in thumbs:
                out[orig] = thumbs[cur]
    return out

def download_image(url: str) -> tuple[bytes | None, str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read()
            if len(raw) < 2000 or "text/html" in ctype or "svg" in ctype:
                return None, ctype
            return raw, ctype
    except Exception:
        return None, ""

def main():
    t0 = time.time()
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Write all updates to Gold parquets & manifest.json")
    args = parser.parse_args()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    gold_dir = Path("artifacts/gold/history")
    awards_p = gold_dir / "awards_history.parquet"
    scorers_p = gold_dir / "season_top_scorers.parquet"
    roster_p = gold_dir / "player_season_roster.parquet"
    public_dir = Path("frontend/public")
    manifest_p = public_dir / "players/manifest.json"

    adf = pd.read_parquet(awards_p)
    sdf = pd.read_parquet(scorers_p)
    rdf = pd.read_parquet(roster_p)

    # 1) Fix Puskas James Rodriguez & Zlatan Ibrahimovic
    for df in (rdf, adf):
        if "player_qid" in df.columns and "season_label" in df.columns:
            mj = (df["player_qid"].astype(str) == "Q368441") & (df["season_label"].astype(str) == "2013/14")
            mz = (df["player_qid"].astype(str) == "Q46896") & (df["season_label"].astype(str) == "2012/13")
            df.loc[mj, "club_name"] = "Colombia"
            df.loc[mz, "club_name"] = "Sweden"
            if "nationality" in df.columns:
                df.loc[mj, "nationality"] = "Colombia"

    # 2) Parallel fetch missing FIFA / UEFA / Golden Shoe / Ballon d'Or Feminin
    print(f"[{time.time()-t0:.1f}s] Fetching FIFA/UEFA/Golden Shoe/Women's Ballon d'Or in parallel...")
    fetched_rows = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(fetch_award_from_wd, spec): spec["award_id"] for spec in AWARDS_CATALOG}
        for fut in as_completed(futs):
            aid = futs[fut]
            rows = fut.result()
            print(f"  + {aid}: {len(rows)} verified rows")
            fetched_rows.extend(rows)

    new_adf = pd.DataFrame(fetched_rows)
    if "gender" not in adf.columns:
        adf["gender"] = "men"

    # Merge fetched awards without duplicating existing (award_id, year, player_qid)
    if not new_adf.empty:
        existing_keys = set(zip(adf["award_id"].astype(str), adf["year"].astype(str), adf["player_qid"].astype(str)))
        to_add = new_adf[
            ~new_adf.apply(lambda r: (str(r["award_id"]), str(r["year"]), str(r["player_qid"])) in existing_keys, axis=1)
        ]
        print(f"  -> Adding {len(to_add)} brand-new award rows (total awards will be {len(adf) + len(to_add)})")
        adf = pd.concat([adf, to_add], ignore_index=True)

    # 3) Batch Wikidata P21 gender verification + portrait metadata for ALL QIDs across all 3 tables
    all_qids = sorted({
        safe_str(q)
        for df in (adf, sdf, rdf)
        if "player_qid" in df.columns
        for q in df["player_qid"].dropna()
        if re.match(r"^Q\d+$", safe_str(q))
    })
    print(f"[{time.time()-t0:.1f}s] Fetching P21 gender + portrait metadata for {len(all_qids)} QIDs in parallel...")
    wd_meta = fetch_wd_entities_parallel(all_qids)
    gender_map = {q: info["gender"] for q, info in wd_meta.items()}

    # Apply strict gender column to all 3 gold tables
    for name, df in (("awards", adf), ("scorers", sdf), ("roster", rdf)):
        df["gender"] = df["player_qid"].astype(str).map(gender_map).fillna("men")
        w_cnt = int((df["gender"] == "women").sum())
        m_cnt = int((df["gender"] == "men").sum())
        print(f"  [GENDER] {name}: men={m_cnt}, women={w_cnt}")

    # Re-route any female player stuck inside men's BALLON_DOR -> BALLON_DOR_FEMININ
    misrouted = (adf["gender"] == "women") & (adf["award_id"].astype(str) == "BALLON_DOR")
    if misrouted.any():
        print(f"  [FIXED] Re-routing {int(misrouted.sum())} female row(s) from BALLON_DOR -> BALLON_DOR_FEMININ")
        adf.loc[misrouted, "award_id"] = "BALLON_DOR_FEMININ"
        adf.loc[misrouted, "award_name"] = "Ballon d'Or Féminin"
        adf = adf.drop_duplicates(subset=["award_id", "year", "player_qid"], keep="first").reset_index(drop=True)

    # 4) Parallel portrait recovery ONLY for players missing a local portrait
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    canon = manifest.get("by_player_canonical", {})
    bseason = manifest.get("by_player_season", {})

    def has_local(slug: str) -> bool:
        val = canon.get(slug)
        p = val if isinstance(val, str) else (val.get("path") if isinstance(val, dict) else None)
        if p and (public_dir / p.lstrip("/")).exists():
            return True
        for k, v in bseason.items():
            if k.startswith(f"{slug}::"):
                p2 = v if isinstance(v, str) else (v.get("path") if isinstance(v, dict) else None)
                if p2 and (public_dir / p2.lstrip("/")).exists():
                    return True
        return False

    missing_players = {}
    for df in (adf, sdf, rdf):
        for _, r in df.iterrows():
            nm = safe_str(r.get("player_name"))
            if not nm:
                continue
            sl = clean_slug(nm)
            if sl in missing_players or has_local(sl):
                continue
            q = safe_str(r.get("player_qid"))
            missing_players[sl] = {"name": nm, "slug": sl, "qid": q if re.match(r"^Q\d+$", q) else ""}

    print(f"[{time.time()-t0:.1f}s] Truly missing portraits across all tables: {len(missing_players)}")

    found_urls = {}
    # 4a) Direct P18 hits
    for sl, info in missing_players.items():
        q = info["qid"]
        if q and wd_meta.get(q, {}).get("p18"):
            found_urls[sl] = wd_meta[q]["p18"]

    # 4b) Parallel batched multi-language Wikipedia pageimages
    def _wiki_lang_job(site_key, lang):
        tmap = {}
        for sl, info in missing_players.items():
            if sl in found_urls or not info["qid"]:
                continue
            title = wd_meta.get(info["qid"], {}).get("sitelinks", {}).get(site_key)
            if title:
                tmap.setdefault(title, []).append(sl)
        if not tmap:
            return {}
        thumbs = batch_wiki_pageimages(lang, list(tmap.keys()))
        hits = {}
        for title, url in thumbs.items():
            for sl in tmap[title]:
                hits[sl] = url
        return hits

    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(_wiki_lang_job, sk, lg) for sk, lg in PREFERRED_WIKIS]
        for fut in as_completed(futs):
            for sl, url in fut.result().items():
                found_urls.setdefault(sl, url)

    print(f"[{time.time()-t0:.1f}s] Ready to download {len(found_urls)} missing portraits (zero overwrites).")

    if not args.apply:
        print(f"\nDRY-RUN FINISHED in {time.time()-t0:.1f}s. Run with --apply to save everything.")
        return

    # Save Gold Parquets with backups
    for p, df in ((awards_p, adf), (scorers_p, sdf), (roster_p, rdf)):
        backup_file(p, stamp)
        df.to_parquet(p, index=False)
        print(f"[SAVED] {p} ({len(df):,} rows)")

    # Parallel download of missing portraits
    saved_imgs = 0
    def _dl_one(sl, url):
        raw, ctype = download_image(url)
        if not raw:
            return None
        ext = ".png" if "png" in ctype else (".webp" if "webp" in ctype else ".jpg")
        rel = f"/players/{sl}/canonical{ext}"
        dest = public_dir / rel.lstrip("/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
        return sl, rel

    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(_dl_one, sl, url) for sl, url in found_urls.items()]
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                sl, rel = res
                manifest.setdefault("by_player_canonical", {})[sl] = rel
                saved_imgs += 1

    if saved_imgs:
        backup_file(manifest_p, stamp)
        manifest_p.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"[SAVED] Downloaded & registered {saved_imgs} portraits in {manifest_p}")

    print(f"\nALL DONE in {time.time()-t0:.1f}s!")

if __name__ == "__main__":
    main()
