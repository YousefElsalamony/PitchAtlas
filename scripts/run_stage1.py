import json
import math
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(".")
SKIP_PREFIXES = ("_pre_fix_backup", "backup", ".venv", "venv", "node_modules", ".git", "__pycache__", ".next", "dist", "build")
USER_AGENT = "PitchAtlasMaster/2.1 (https://github.com/pitchatlas; data@pitchatlas.local) python-urllib"
SPARQL_URL = "https://query.wikidata.org/sparql"
WD_API_URL = "https://www.wikidata.org/w/api.php"
TSDB_URL = "https://www.thesportsdb.com/api/v1/json/123/searchplayers.php"

EXTRA_CHAR_MAP = str.maketrans({
    "ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D",
    "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ı": "i",
})
ALIAS_TO_MANIFEST_SLUGS = {
    "zizo": ["ahmed-sayed", "ahmed-sayed-zizo", "zizo"],
    "ahmed-sayed-zizo": ["ahmed-sayed", "ahmed-sayed-zizo", "zizo"],
    "ahmed-sayed": ["ahmed-sayed", "ahmed-sayed-zizo", "zizo"],
    "sodiq-ougola": ["sodiq-ougola", "sodiq-awujoola"],
    "sodiq-awujoola": ["sodiq-awujoola", "sodiq-ougola"],
}
BAD_IMG_RE = re.compile(
    r"(flag|coat[_ ]of[_ ]arms|emblem|logo|crest|kit[_ ]|jersey|shirt|stadium|"
    r"map|icon|placeholder|silhouette|no[_ ]image|blank|signature|autograph|"
    r"medal|trophy|ball[_ ]|soccer[_ ]ball|\.svg(\?|$))",
    re.I,
)
NAT_TEAM_RE = re.compile(r"\s*(men'?s|women'?s)?\s*national\s+(association\s+)?(football|soccer)\s+team$", re.I)
WOMEN_CLUB_RE = re.compile(r"\b(femen[ií]|f[eé]minin|women|ladies|frauen|femminile)\b", re.I)

PREFERRED_WIKIS = [
    ("enwiki", "en"), ("dewiki", "de"), ("eswiki", "es"), ("frwiki", "fr"),
    ("ptwiki", "pt"), ("itwiki", "it"), ("nlwiki", "nl"), ("trwiki", "tr"),
    ("plwiki", "pl"), ("ruwiki", "ru"), ("hrwiki", "hr"), ("bgwiki", "bg"),
    ("arwiki", "ar"), ("fawiki", "fa"), ("zhwiki", "zh"), ("kowiki", "ko"),
]

AWARDS_CATALOG = [
    {"award_id": "BALLON_DOR", "award_name": "Ballon d'Or", "gender": "men", "qid": "Q166177", "search": "Ballon d'Or", "min_year": 1956},
    {"award_id": "FIFA_BALLON_DOR", "award_name": "FIFA Ballon d'Or", "gender": "men", "qid": "Q2291862", "search": "FIFA Ballon d'Or", "min_year": 2010},
    {"award_id": "FIFA_WORLD_PLAYER", "award_name": "FIFA World Player of the Year", "gender": "men", "qid": "Q182529", "search": "FIFA World Player of the Year", "min_year": 1991},
    {"award_id": "FIFA_BEST_MEN", "award_name": "The Best FIFA Men's Player", "gender": "men", "qid": "", "search": "The Best FIFA Men's Player", "min_year": 2016},
    {"award_id": "FIFA_BEST_WOMEN", "award_name": "The Best FIFA Women's Player", "gender": "women", "qid": "", "search": "The Best FIFA Women's Player", "min_year": 2016},
    {"award_id": "UEFA_MEN_POTY", "award_name": "UEFA Men's Player of the Year", "gender": "men", "qid": "Q260117", "search": "UEFA Men's Player of the Year Award", "min_year": 2011},
    {"award_id": "EUROPEAN_GOLDEN_SHOE", "award_name": "European Golden Shoe", "gender": "men", "qid": "Q233454", "search": "European Golden Shoe", "min_year": 1968},
    {"award_id": "BALLON_DOR_FEMININ", "award_name": "Ballon d'Or Féminin", "gender": "women", "qid": "Q59411480", "search": "Ballon d'Or Féminin", "min_year": 2018},
]

def is_live_path(p: Path) -> bool:
    if p.name.endswith(".bak"):
        return False
    return not any(part.startswith(SKIP_PREFIXES) or part in SKIP_PREFIXES for part in p.parts)

def clean_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "").translate(EXTRA_CHAR_MAP))
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")

def legacy_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")

def safe_str(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    return "" if s.lower() == "nan" else s

def backup_file(p: Path, stamp: str):
    if p.exists():
        shutil.copy2(p, p.with_name(f"{p.name}.{stamp}.bak"))

def http_json(url: str, post_data: dict | None = None, retries: int = 3) -> dict | None:
    for attempt in range(retries):
        try:
            if post_data is not None:
                body = urllib.parse.urlencode(post_data).encode("utf-8")
                req = urllib.request.Request(
                    url, data=body,
                    headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json,application/json", "Content-Type": "application/x-www-form-urlencoded"},
                )
            else:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=35) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (429, 502, 503, 504) and attempt < retries - 1:
                ra = e.headers.get("Retry-After")
                wait = min(10, int(ra)) if (ra and ra.isdigit()) else 2 * (attempt + 1)
                time.sleep(wait)
                continue
            print(f"  [HTTP {e.code}] {url[:75]}")
            return None
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(1.5)
                continue
            print(f"  [ERR] {url[:75]} -> {e}")
            return None
    return None

# ===========================================================================
# PART 1: FAST MASTER GOLD SYNC (AWARDS + GENDER + MISSING PORTRAITS)
# ===========================================================================
def resolve_award_qids():
    for spec in AWARDS_CATALOG:
        if spec["qid"]:
            continue
        params = urllib.parse.urlencode({
            "action": "wbsearchentities", "search": spec["search"],
            "language": "en", "type": "item", "limit": 5, "format": "json",
        })
        data = http_json(f"{WD_API_URL}?{params}")
        if data and data.get("search"):
            spec["qid"] = data["search"][0]["id"]
            print(f"  [RESOLVE] {spec['award_id']} -> {spec['qid']} ({data['search'][0].get('label')})")

def fetch_all_awards_single_sparql() -> list[dict]:
    resolve_award_qids()
    by_qid = {s["qid"]: s for s in AWARDS_CATALOG if s["qid"]}
    values = " ".join(f"wd:{q}" for q in by_qid)
    query = f"""
    SELECT ?award ?player ?time ?rank ?points ?club WHERE {{
      VALUES ?award {{ {values} }}
      ?player p:P166 ?st .
      ?st ps:P166 ?award .
      OPTIONAL {{ ?st pq:P585 ?time . }}
      OPTIONAL {{ ?st pq:P1352 ?rank . }}
      OPTIONAL {{ ?st pq:P1358 ?points . }}
      OPTIONAL {{ ?st pq:P54 ?club . }}
    }}
    """
    data = http_json(SPARQL_URL, post_data={"query": query, "format": "json"})
    if not data:
        print("  [WARN] SPARQL returned no data.")
        return []
    bindings = data.get("results", {}).get("bindings", [])
    print(f"  [SPARQL] Single combined query returned {len(bindings)} raw award bindings.")
    raw_rows = []
    for b in bindings:
        aq = b["award"]["value"].rsplit("/", 1)[-1]
        pq = b["player"]["value"].rsplit("/", 1)[-1]
        if aq not in by_qid or not re.match(r"^Q\d+$", pq):
            continue
        t_val = b.get("time", {}).get("value", "")
        m_yr = re.search(r"(19\d{2}|20\d{2})", t_val)
        if not m_yr:
            continue
        yr = int(m_yr.group(1))
        spec = by_qid[aq]
        if yr < spec["min_year"] or yr > 2027:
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
        cq = b.get("club", {}).get("value", "").rsplit("/", 1)[-1] if b.get("club") else ""
        if not re.match(r"^Q\d+$", cq):
            cq = ""
        raw_rows.append({"spec": spec, "pq": pq, "yr": yr, "rank": rank, "pts": pts, "cq": cq})
    return raw_rows

def fetch_wd_entities_parallel(qids: list[str], props: str = "labels|claims|sitelinks") -> dict[str, dict]:
    uniq = sorted({q for q in qids if re.match(r"^Q\d+$", q)})
    chunks = [uniq[i:i + 45] for i in range(0, len(uniq), 45)]
    out = {}

    def _job(ch):
        params = urllib.parse.urlencode({
            "action": "wbgetentities", "ids": "|".join(ch),
            "props": props, "languages": "en", "format": "json",
        })
        d = http_json(f"{WD_API_URL}?{params}")
        return d.get("entities", {}) if d else {}

    with ThreadPoolExecutor(max_workers=6) as ex:
        for fut in as_completed([ex.submit(_job, ch) for ch in chunks]):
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
        data = http_json(f"https://{lang}.wikipedia.org/w/api.php?{params}")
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

def run_master_gold_sync(stamp: str):
    t0 = time.time()
    print("\n=== [1/3] MASTER GOLD SYNC (AWARDS + MEN/WOMEN + MISSING PORTRAITS) ===")
    gold_dir = ROOT / "artifacts/gold/history"
    awards_p = gold_dir / "awards_history.parquet"
    scorers_p = gold_dir / "season_top_scorers.parquet"
    roster_p = gold_dir / "player_season_roster.parquet"
    public_dir = ROOT / "frontend/public"
    manifest_p = public_dir / "players/manifest.json"

    adf = pd.read_parquet(awards_p)
    sdf = pd.read_parquet(scorers_p)
    rdf = pd.read_parquet(roster_p)

    # Fix Puskas James Rodriguez & Zlatan
    for df in (rdf, adf):
        if {"player_qid", "season_label"}.issubset(df.columns):
            mj = (df["player_qid"].astype(str) == "Q368441") & (df["season_label"].astype(str) == "2013/14")
            mz = (df["player_qid"].astype(str) == "Q46896") & (df["season_label"].astype(str) == "2012/13")
            df.loc[mj, "club_name"] = "Colombia"
            df.loc[mz, "club_name"] = "Sweden"
            if "nationality" in df.columns:
                df.loc[mj, "nationality"] = "Colombia"

    # Fetch all 8 awards in ONE SPARQL call
    raw_awards = fetch_all_awards_single_sparql()

    # Collect all QIDs (existing + new awards) to fetch labels + P21 + P1532/P27 + P18 + sitelinks
    existing_qids = {
        safe_str(q)
        for df in (adf, sdf, rdf)
        if "player_qid" in df.columns
        for q in df["player_qid"].dropna()
        if re.match(r"^Q\d+$", safe_str(q))
    }
    new_player_qids = {r["pq"] for r in raw_awards}
    all_player_qids = sorted(existing_qids | new_player_qids)
    print(f"  [{time.time()-t0:.1f}s] Fetching Wikidata metadata for {len(all_player_qids)} players...")
    p_ents = fetch_wd_entities_parallel(all_player_qids, props="labels|claims|sitelinks")

    # Collect referenced club & country QIDs so we get clean English labels
    aux_qids = {r["cq"] for r in raw_awards if r["cq"]}
    player_nat_qid = {}
    player_gender = {}
    player_p18 = {}
    player_sitelinks = {}
    player_label = {}

    for q, ent in p_ents.items():
        lbl = ent.get("labels", {}).get("en", {}).get("value", "")
        if lbl:
            player_label[q] = lbl
        claims = ent.get("claims", {})
        g_ids = {c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id") for c in claims.get("P21", [])}
        player_gender[q] = "women" if "Q6581072" in g_ids else "men"
        # Prefer sporting country P1532 over citizenship P27
        nat_q = ""
        for prop in ("P1532", "P27"):
            arr = claims.get(prop, [])
            if arr:
                nat_q = arr[0].get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id", "")
                if nat_q:
                    break
        if nat_q:
            player_nat_qid[q] = nat_q
            aux_qids.add(nat_q)
        for c in claims.get("P18", []):
            fname = c.get("mainsnak", {}).get("datavalue", {}).get("value")
            if fname and not BAD_IMG_RE.search(fname):
                player_p18[q] = f"https://commons.wikimedia.org/wiki/Special:FilePath/{urllib.parse.quote(fname)}?width=450"
                break
        player_sitelinks[q] = {k: v.get("title", "") for k, v in ent.get("sitelinks", {}).items() if v.get("title")}

    aux_ents = fetch_wd_entities_parallel(sorted(aux_qids), props="labels") if aux_qids else {}
    aux_lbl = {q: e.get("labels", {}).get("en", {}).get("value", "") for q, e in aux_ents.items()}

    # Build clean award rows with strict Men vs Women filter
    dedup_new = {}
    for r in raw_awards:
        pq = r["pq"]
        spec = r["spec"]
        pname = player_label.get(pq, "")
        if not pname:
            continue
        pg = player_gender.get(pq, spec["gender"])
        if pg != spec["gender"]:
            continue
        club = NAT_TEAM_RE.sub("", aux_lbl.get(r["cq"], "")).strip()
        nat = aux_lbl.get(player_nat_qid.get(pq, ""), "")
        key = (spec["award_id"], r["yr"], pq)
        if key not in dedup_new or (club and not dedup_new[key]["club_name"]):
            dedup_new[key] = {
                "award_id": spec["award_id"],
                "award_name": spec["award_name"],
                "gender": spec["gender"],
                "year": r["yr"],
                "season_label": f"{r['yr'] - 1}/{str(r['yr'])[-2:]}",
                "rank": r["rank"],
                "player_id": clean_slug(pname),
                "player_name": pname,
                "player_qid": pq,
                "club_name": club,
                "nationality": nat,
                "points": r["pts"],
                "source": "wikidata_master_sync",
            }

    if "gender" not in adf.columns:
        adf["gender"] = "men"
    new_df = pd.DataFrame(list(dedup_new.values()))
    if not new_df.empty:
        print("  New awards fetched by award_id:")
        print("   ", new_df["award_id"].value_counts().to_dict())
        existing_keys = set(zip(adf["award_id"].astype(str), adf["year"].astype(str), adf["player_name"].map(clean_slug)))
        mask_add = ~new_df.apply(lambda r: (str(r["award_id"]), str(r["year"]), clean_slug(str(r["player_name"]))) in existing_keys, axis=1)
        to_add = new_df.loc[mask_add]
        print(f"  -> Merging {len(to_add)} brand-new award rows into awards_history.parquet")
        adf = pd.concat([adf, to_add], ignore_index=True)

    # Cross-table slug -> gender fallback (catches any blank-QID female players too)
    slug_gender = {}
    for q, g in player_gender.items():
        if q in player_label:
            slug_gender[clean_slug(player_label[q])] = g
    for df in (adf, sdf, rdf):
        for _, r in df.iterrows():
            q = safe_str(r.get("player_qid"))
            nm = safe_str(r.get("player_name"))
            if q in player_gender and nm:
                slug_gender[clean_slug(nm)] = player_gender[q]

    for name, df in (("awards", adf), ("scorers", sdf), ("roster", rdf)):
        g_by_q = df["player_qid"].astype(str).map(player_gender)
        g_by_s = df["player_name"].astype(str).map(lambda n: slug_gender.get(clean_slug(n)))
        g_by_club = df["club_name"].fillna("").astype(str).map(lambda c: "women" if WOMEN_CLUB_RE.search(c) else None) if "club_name" in df.columns else None
        g_by_award = df["award_id"].astype(str).map(lambda a: "women" if "FEMININ" in a or "WOMEN" in a else None) if "award_id" in df.columns else None
        g = g_by_q.fillna(g_by_s)
        if g_by_club is not None:
            g = g.fillna(g_by_club)
        if g_by_award is not None:
            g = g.fillna(g_by_award)
        df["gender"] = g.fillna("men")
        print(f"  [GENDER] {name}: men={int((df['gender']=='men').sum())}, women={int((df['gender']=='women').sum())}")

    # Re-route any female player inside men's BALLON_DOR -> BALLON_DOR_FEMININ
    mis = (adf["gender"] == "women") & (adf["award_id"].astype(str) == "BALLON_DOR")
    if mis.any():
        print(f"  [FIXED] Moving {int(mis.sum())} female row(s) BALLON_DOR -> BALLON_DOR_FEMININ")
        adf.loc[mis, "award_id"] = "BALLON_DOR_FEMININ"
        adf.loc[mis, "award_name"] = "Ballon d'Or Féminin"
        adf = adf.drop_duplicates(subset=["award_id", "year", "player_name"], keep="first").reset_index(drop=True)

    # Save all 3 Gold parquets with .bak backups
    for p, df in ((awards_p, adf), (scorers_p, sdf), (roster_p, rdf)):
        backup_file(p, stamp)
        df.to_parquet(p, index=False)
        print(f"  [SAVED] {p} ({len(df):,} rows)")

    # Parallel missing portrait fill (strict dual-slug + alias check, ZERO overwrites)
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    canon = manifest.get("by_player_canonical", {})
    bseason = manifest.get("by_player_season", {})

    def has_local_portrait(name: str) -> bool:
        cands = []
        for s in (clean_slug(name), legacy_slug(name)):
            cands.extend(ALIAS_TO_MANIFEST_SLUGS.get(s, [s]))
        for s in dict.fromkeys(cands):
            val = canon.get(s)
            p = val if isinstance(val, str) else (val.get("path") or val.get("url") if isinstance(val, dict) else None)
            if p and (public_dir / p.lstrip("/")).exists():
                return True
            for k, v in bseason.items():
                if k.startswith(f"{s}::"):
                    p2 = v if isinstance(v, str) else (v.get("path") or v.get("url") if isinstance(v, dict) else None)
                    if p2 and (public_dir / p2.lstrip("/")).exists():
                        return True
        return False

    missing = {}
    for df in (adf, sdf, rdf):
        for _, r in df.iterrows():
            nm = safe_str(r.get("player_name"))
            if not nm:
                continue
            sl = clean_slug(nm)
            if sl in missing or has_local_portrait(nm):
                continue
            q = safe_str(r.get("player_qid"))
            missing[sl] = {"name": nm, "slug": sl, "qid": q if re.match(r"^Q\d+$", q) else ""}

    print(f"  [{time.time()-t0:.1f}s] Truly missing portraits (after dual-slug check): {len(missing)}")
    found_urls = {}
    for sl, info in missing.items():
        if info["qid"] and info["qid"] in player_p18:
            found_urls[sl] = player_p18[info["qid"]]

    def _wiki_job(site_key, lang):
        tmap = {}
        for sl, info in missing.items():
            if sl in found_urls or not info["qid"]:
                continue
            title = player_sitelinks.get(info["qid"], {}).get(site_key)
            if title:
                tmap.setdefault(title, []).append(sl)
        if not tmap:
            return {}
        thumbs = batch_wiki_pageimages(lang, list(tmap.keys()))
        res = {}
        for title, url in thumbs.items():
            for sl in tmap[title]:
                res[sl] = url
        return res

    with ThreadPoolExecutor(max_workers=6) as ex:
        for fut in as_completed([ex.submit(_wiki_job, sk, lg) for sk, lg in PREFERRED_WIKIS]):
            for sl, url in fut.result().items():
                found_urls.setdefault(sl, url)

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
        for fut in as_completed([ex.submit(_dl_one, sl, url) for sl, url in found_urls.items()]):
            res = fut.result()
            if res:
                sl, rel = res
                manifest.setdefault("by_player_canonical", {})[sl] = rel
                saved_imgs += 1

    if saved_imgs:
        backup_file(manifest_p, stamp)
        manifest_p.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"  [PORTRAITS] Downloaded & registered {saved_imgs} new portraits (remaining missing: {len(missing) - saved_imgs}) in {time.time()-t0:.1f}s")

# ===========================================================================
# PART 2: COMPACT REPO + BACKEND + FRONTEND AUDIT -> audit_summary.txt
# ===========================================================================
def write_compact_audit():
    print("\n=== [2/3] WRITING COMPACT audit_summary.txt ===")
    lines = ["=== PITCHATLAS COMPACT DATA & CODE INVENTORY ==="]
    data_files = sorted(p for ext in ("*.parquet", "*.csv") for p in ROOT.rglob(ext) if is_live_path(p))
    lines.append(f"\n[1] LIVE CSV / PARQUET FILES ({len(data_files)} files):")
    for p in data_files:
        try:
            df = pd.read_parquet(p) if p.suffix == ".parquet" else pd.read_csv(p, low_memory=False)
            cols = list(df.columns)
            ccol = next((c for c in ("comp_id", "competition_code", "competition", "league_code", "league", "Div", "award_id") if c in cols), None)
            ycol = next((c for c in ("year_start", "year", "season_label", "season", "Season", "Date", "date", "match_date") if c in cols), None)
            yr_rng = "-"
            if ycol:
                ys = df[ycol].astype(str).str.extract(r"(18\d{2}|19\d{2}|20\d{2})")[0].dropna().astype(int)
                if not ys.empty:
                    yr_rng = f"{int(ys.min())}..{int(ys.max())}"
            cinfo = ""
            if ccol:
                vc = df[ccol].astype(str).value_counts().head(8)
                cinfo = f" | {ccol}({df[ccol].nunique()}): " + ", ".join(f"{k}:{v}" for k, v in vc.items())
            lines.append(f"  {p} | {len(df):,} rows | yrs={yr_rng}{cinfo}")
        except Exception as e:
            lines.append(f"  {p} | ERR: {str(e)[:60]}")

    lines.append("\n[2] GOLD HISTORY TABLES COVERAGE:")
    gold_dir = ROOT / "artifacts/gold/history"
    for gp in sorted(gold_dir.glob("*.parquet")):
        gdf = pd.read_parquet(gp)
        ccol = next((c for c in ("comp_id", "award_id") if c in gdf.columns), None)
        scol = next((c for c in ("season_label", "year") if c in gdf.columns), None)
        lines.append(f"\n  >> {gp.name} ({len(gdf):,} rows) cols={list(gdf.columns)}")
        if ccol and scol:
            grp = gdf.groupby(ccol)[scol].agg(["nunique", "min", "max"]).reset_index()
            for _, r in grp.iterrows():
                lines.append(f"     {r[ccol]:22s} seasons={int(r['nunique']):3d} ({r['min']} .. {r['max']})")

    lines.append("\n[3] BACKEND & FRONTEND WIRING FILES:")
    code_hits = []
    for ext in ("*.py", "*.ts", "*.tsx"):
        for p in sorted(ROOT.rglob(ext)):
            if not is_live_path(p) or p.parent == ROOT:
                continue
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            if any(k in txt for k in ("awards_history", "season_standings", "editions.parquet", "/history", "getHistory", "Ballon", "FastAPI", "APIRouter")):
                routes = re.findall(r'@\w+\.(?:get|post)\(["\']([^"\']+)["\']', txt)
                rstr = f" routes={routes[:8]}" if routes else ""
                code_hits.append(f"  {p}{rstr}")
    lines.extend(code_hits[:45])

    out_p = ROOT / "audit_summary.txt"
    out_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"  [SAVED] {out_p} ({len(lines)} lines) -> Ready to paste/upload for Stage 2!")

# ===========================================================================
# PART 3: WRITE & RUN LIVE 2026/27 SYNC + REAL DIXON-COLES / MONTE CARLO ENGINE
# ===========================================================================
LIVE_SYNC_CODE = r'''import json
import math
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

USER_AGENT = "PitchAtlasLiveSync/2.0 (https://github.com/pitchatlas) python-urllib"
ROOT = Path(__file__).resolve().parent.parent
LIVE_DIR = ROOT / "artifacts/gold/live"
LIVE_DIR.mkdir(parents=True, exist_ok=True)

LEAGUES = [
    {"comp_id": "EPL", "name": "Premier League", "espn": "eng.1", "ucl": 4, "rel": 3},
    {"comp_id": "SP1", "name": "La Liga", "espn": "esp.1", "ucl": 4, "rel": 3},
    {"comp_id": "SA",  "name": "Serie A", "espn": "ita.1", "ucl": 4, "rel": 3},
    {"comp_id": "BL1", "name": "Bundesliga", "espn": "ger.1", "ucl": 4, "rel": 3},
    {"comp_id": "FL1", "name": "Ligue 1", "espn": "fra.1", "ucl": 3, "rel": 3},
    {"comp_id": "UCL", "name": "UEFA Champions League", "espn": "uefa.champions", "ucl": 8, "rel": 0},
    {"comp_id": "EGY", "name": "Egyptian Premier League", "espn": "egy.1", "ucl": 2, "rel": 3},
    {"comp_id": "SAU", "name": "Saudi Pro League", "espn": "ksa.1", "ucl": 3, "rel": 3},
]

# Full 2026/27 season split in 4 windows so ESPN never truncates at 100 events
DATE_CHUNKS = [
    "20260715-20261015",
    "20261016-20270115",
    "20270116-20270415",
    "20270416-20270620",
]

def fetch_espn_chunk(espn_code: str, date_rng: str) -> list[dict]:
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{espn_code}/scoreboard?dates={date_rng}&limit=500"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []
    rows = []
    for ev in data.get("events", []):
        comps = ev.get("competitions") or []
        if not comps:
            continue
        c = comps[0]
        teams = c.get("competitors") or []
        if len(teams) != 2:
            continue
        home = next((t for t in teams if t.get("homeAway") == "home"), teams[0])
        away = next((t for t in teams if t.get("homeAway") == "away"), teams[1])
        st = (ev.get("status") or {}).get("type") or {}
        completed = bool(st.get("completed", False))
        state = st.get("state", "pre")
        hg = int(home["score"]) if completed and str(home.get("score", "")).isdigit() else None
        ag = int(away["score"]) if completed and str(away.get("score", "")).isdigit() else None
        rows.append({
            "event_id": str(ev.get("id", "")),
            "date": str(ev.get("date", ""))[:10],
            "state": state,
            "completed": completed,
            "is_neutral": bool(c.get("neutralSite", False)),
            "home_team": (home.get("team") or {}).get("displayName", ""),
            "away_team": (away.get("team") or {}).get("displayName", ""),
            "home_goals": hg,
            "away_goals": ag,
        })
    return rows

def fit_attack_defense_dixon_coles(played: pd.DataFrame, half_life_days: float = 150.0) -> dict:
    """Fast time-decayed Dixon-Coles MLE (uses SciPy if available, pure-NumPy fallback otherwise)."""
    df = played.dropna(subset=["home_goals", "away_goals"]).copy()
    teams = sorted(set(df["home_team"]).union(set(df["away_team"])))
    t_idx = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    if n < 2 or len(df) < 10:
        return {"attack": {t: 0.0 for t in teams}, "defense": {t: 0.0 for t in teams}, "home_adv": 0.22, "rho": -0.08}

    dates = pd.to_datetime(df["date"], errors="coerce")
    t_now = dates.max()
    days_ago = (t_now - dates).dt.days.fillna(0).clip(lower=0).to_numpy(dtype=float)
    w = np.exp(-(math.log(2.0) / half_life_days) * days_ago)

    hi = df["home_team"].map(t_idx).to_numpy()
    ai = df["away_team"].map(t_idx).to_numpy()
    hg = df["home_goals"].astype(float).to_numpy()
    ag = df["away_goals"].astype(float).to_numpy()

    try:
        from scipy.optimize import minimize

        def nll(p):
            att, dfn, ha, rho = p[:n], p[n:2*n], p[2*n], p[2*n+1]
            lam = np.exp(np.clip(att[hi] + dfn[ai] + ha, -4, 3))
            mu = np.exp(np.clip(att[ai] + dfn[hi], -4, 3))
            tau = np.ones_like(lam)
            m00 = (hg == 0) & (ag == 0)
            m10 = (hg == 1) & (ag == 0)
            m01 = (hg == 0) & (ag == 1)
            m11 = (hg == 1) & (ag == 1)
            tau[m00] = np.maximum(1e-6, 1.0 - lam[m00] * mu[m00] * rho)
            tau[m10] = np.maximum(1e-6, 1.0 + mu[m10] * rho)
            tau[m01] = np.maximum(1e-6, 1.0 + lam[m01] * rho)
            tau[m11] = np.maximum(1e-6, 1.0 - rho)
            ll = w * (np.log(tau) + hg * np.log(lam) - lam + ag * np.log(mu) - mu)
            reg = 0.05 * (np.sum(att ** 2) + np.sum(dfn ** 2))
            return -np.sum(ll) + reg

        x0 = np.zeros(2 * n + 2)
        x0[2 * n] = 0.22
        x0[2 * n + 1] = -0.08
        bounds = [(-2.0, 2.0)] * (2 * n) + [(0.0, 0.7), (-0.2, 0.2)]
        cons = [{"type": "eq", "fun": lambda p: np.mean(p[:n])}]
        res = minimize(nll, x0, method="SLSQP", bounds=bounds, constraints=cons, options={"maxiter": 80})
        p = res.x
        return {"attack": dict(zip(teams, p[:n])), "defense": dict(zip(teams, p[n:2*n])), "home_adv": float(p[2*n]), "rho": float(p[2*n+1])}
    except Exception:
        # Zero-dependency pure-NumPy regularized Poisson IRLS fallback
        avg_g = max(0.8, float(np.average(np.concatenate([hg, ag]), weights=np.concatenate([w, w]))))
        ha = math.log(max(1.05, float(np.average(hg, weights=w) / max(0.3, np.average(ag, weights=w)))))
        att = np.zeros(n)
        dfn = np.zeros(n)
        for _ in range(18):
            for i in range(n):
                hm = (hi == i)
                am = (ai == i)
                scored = np.sum(w[hm] * hg[hm]) + np.sum(w[am] * ag[am]) + 1.5 * avg_g
                exp_s = np.sum(w[hm] * np.exp(dfn[ai[hm]] + ha)) + np.sum(w[am] * np.exp(dfn[hi[am]])) + 1.5
                att[i] = math.log(max(0.15, scored / max(0.15, exp_s)))
                conceded = np.sum(w[hm] * ag[hm]) + np.sum(w[am] * hg[am]) + 1.5 * avg_g
                exp_c = np.sum(w[hm] * np.exp(att[ai[hm]])) + np.sum(w[am] * np.exp(att[hi[am]] + ha)) + 1.5
                dfn[i] = math.log(max(0.15, conceded / max(0.15, exp_c)))
            att -= att.mean()
        return {"attack": dict(zip(teams, att)), "defense": dict(zip(teams, dfn)), "home_adv": ha, "rho": -0.08}

def compute_elo(played: pd.DataFrame) -> dict[str, float]:
    ratings = {}
    for r in played.dropna(subset=["home_goals", "away_goals"]).sort_values("date").itertuples(index=False):
        rh, ra = ratings.get(r.home_team, 1500.0), ratings.get(r.away_team, 1500.0)
        eh = 1.0 / (1.0 + 10.0 ** (-((rh + (0.0 if r.is_neutral else 65.0) - ra) / 400.0)))
        hg, ag = int(r.home_goals), int(r.away_goals)
        sh = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        gd = abs(hg - ag)
        mov = math.log(gd + 1.0) * (2.2 / (abs(rh - ra) * 0.001 + 2.2)) if gd > 0 else 1.0
        d = 24.0 * mov * (sh - eh)
        ratings[r.home_team] = rh + d
        ratings[r.away_team] = ra - d
    return ratings

def match_probs_dc(model: dict, home: str, away: str, neutral: bool = False) -> dict:
    ha = 0.0 if neutral else model["home_adv"]
    lam = float(np.exp(np.clip(model["attack"].get(home, 0.0) + model["defense"].get(away, 0.0) + ha, -3.5, 2.5)))
    mu = float(np.exp(np.clip(model["attack"].get(away, 0.0) + model["defense"].get(home, 0.0), -3.5, 2.5)))
    ks = np.arange(8)
    facts = np.array([math.factorial(k) for k in ks], dtype=float)
    px = np.exp(-lam) * (lam ** ks) / facts
    py = np.exp(-mu) * (mu ** ks) / facts
    grid = np.outer(px, py)
    rho = model["rho"]
    grid[0, 0] *= max(1e-6, 1.0 - lam * mu * rho)
    grid[1, 0] *= max(1e-6, 1.0 + mu * rho)
    grid[0, 1] *= max(1e-6, 1.0 + lam * rho)
    grid[1, 1] *= max(1e-6, 1.0 - rho)
    grid /= grid.sum()
    return {
        "p_home": round(float(np.tril(grid, -1).sum()) * 100, 1),
        "p_draw": round(float(np.trace(grid)) * 100, 1),
        "p_away": round(float(np.triu(grid, 1).sum()) * 100, 1),
        "xG_home": round(lam, 2),
        "xG_away": round(mu, 2),
    }

def build_table_and_simulate(comp_spec: dict, df: pd.DataFrame, n_sims: int = 10000):
    played = df[df["completed"]].copy()
    rem = df[~df["completed"]].copy()
    teams = sorted(set(df["home_team"]).union(set(df["away_team"])))
    if not teams or played.empty:
        return pd.DataFrame(), pd.DataFrame()

    stats = {t: {"mp": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "pts": 0} for t in teams}
    for r in played.itertuples(index=False):
        if pd.isna(r.home_goals) or pd.isna(r.away_goals):
            continue
        hg, ag = int(r.home_goals), int(r.away_goals)
        sh, sa = stats[r.home_team], stats[r.away_team]
        sh["mp"] += 1; sa["mp"] += 1
        sh["gf"] += hg; sh["ga"] += ag
        sa["gf"] += ag; sa["ga"] += hg
        if hg > ag:
            sh["w"] += 1; sh["pts"] += 3; sa["l"] += 1
        elif ag > hg:
            sa["w"] += 1; sa["pts"] += 3; sh["l"] += 1
        else:
            sh["d"] += 1; sh["pts"] += 1; sa["d"] += 1; sa["pts"] += 1

    model = fit_attack_defense_dixon_coles(played)
    elo = compute_elo(played)

    n_teams = len(teams)
    t_idx = {t: i for i, t in enumerate(teams)}
    pts = np.broadcast_to(np.array([stats[t]["pts"] for t in teams], dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    gd = np.broadcast_to(np.array([stats[t]["gf"] - stats[t]["ga"] for t in teams], dtype=np.int32)[:, None], (n_teams, n_sims)).copy()
    gf = np.broadcast_to(np.array([stats[t]["gf"] for t in teams], dtype=np.int32)[:, None], (n_teams, n_sims)).copy()

    rng = np.random.default_rng(42)
    att, dfn, ha = model["attack"], model["defense"], model["home_adv"]
    upcoming_rows = []

    for fx in rem.sort_values("date").itertuples(index=False):
        hi, ai = t_idx[fx.home_team], t_idx[fx.away_team]
        lam = float(np.exp(np.clip(att.get(fx.home_team, 0.0) + dfn.get(fx.away_team, 0.0) + (0.0 if fx.is_neutral else ha), -3.5, 2.5)))
        mu = float(np.exp(np.clip(att.get(fx.away_team, 0.0) + dfn.get(fx.home_team, 0.0), -3.5, 2.5)))
        hg_s = rng.poisson(lam, size=n_sims)
        ag_s = rng.poisson(mu, size=n_sims)
        pts[hi] += (hg_s > ag_s) * 3 + (hg_s == ag_s)
        pts[ai] += (ag_s > hg_s) * 3 + (hg_s == ag_s)
        gd[hi] += (hg_s - ag_s)
        gd[ai] += (ag_s - hg_s)
        gf[hi] += hg_s
        gf[ai] += ag_s
        if len(upcoming_rows) < 15:
            mp = match_probs_dc(model, fx.home_team, fx.away_team, fx.is_neutral)
            upcoming_rows.append({
                "comp_id": comp_spec["comp_id"], "date": fx.date,
                "home_team": fx.home_team, "away_team": fx.away_team, **mp,
            })

    score = pts * 1_000_000.0 + gd * 1_000.0 + gf + rng.uniform(0, 0.01, size=(n_teams, n_sims))
    order = np.argsort(-score, axis=0)
    ranks = np.empty_like(order)
    ranks[order, np.arange(n_sims)[None, :]] = np.arange(1, n_teams + 1)[:, None]

    ucl_spots, rel_spots = comp_spec["ucl"], comp_spec["rel"]
    table_rows = []
    for i, t in enumerate(teams):
        st = stats[t]
        table_rows.append({
            "comp_id": comp_spec["comp_id"],
            "comp_name": comp_spec["name"],
            "team": t,
            "mp": st["mp"], "w": st["w"], "d": st["d"], "l": st["l"],
            "gf": st["gf"], "ga": st["ga"], "gd": st["gf"] - st["ga"], "pts": st["pts"],
            "elo": round(elo.get(t, 1500.0), 1),
            "exp_pts": round(float(pts[i].mean()), 1),
            "title_prob": round(float((ranks[i] == 1).mean()) * 100, 2),
            "ucl_prob": round(float((ranks[i] <= ucl_spots).mean()) * 100, 2) if ucl_spots else 0.0,
            "relegation_prob": round(float((ranks[i] > n_teams - rel_spots).mean()) * 100, 2) if rel_spots else 0.0,
        })
    tdf = pd.DataFrame(table_rows).sort_values(["pts", "gd", "gf", "exp_pts"], ascending=False).reset_index(drop=True)
    tdf.insert(2, "pos", np.arange(1, len(tdf) + 1))
    return tdf, pd.DataFrame(upcoming_rows)

def main():
    t0 = time.time()
    all_matches, all_tables, all_upcoming = [], [], []
    jobs = [(lg, rng) for lg in LEAGUES for rng in DATE_CHUNKS]
    by_comp = {lg["comp_id"]: {} for lg in LEAGUES}

    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = {ex.submit(fetch_espn_chunk, lg["espn"], rng): lg for lg, rng in jobs}
        for fut in as_completed(futs):
            lg = futs[fut]
            for r in fut.result():
                r["comp_id"] = lg["comp_id"]
                by_comp[lg["comp_id"]][r["event_id"]] = r

    for lg in LEAGUES:
        rows = list(by_comp[lg["comp_id"]].values())
        if not rows:
            print(f"  [LIVE] {lg['comp_id']:4s}: 0 events returned")
            continue
        df = pd.DataFrame(rows)
        all_matches.append(df)
        tdf, udf = build_table_and_simulate(lg, df, n_sims=10000)
        if not tdf.empty:
            all_tables.append(tdf)
        if not udf.empty:
            all_upcoming.append(udf)
        print(f"  [LIVE] {lg['comp_id']:4s}: played={int(df['completed'].sum()):3d} | remaining={int((~df['completed']).sum()):3d} | teams={len(tdf)}")

    updated_at = datetime.now(timezone.utc).isoformat()
    if all_matches:
        mdf = pd.concat(all_matches, ignore_index=True)
        mdf.to_parquet(LIVE_DIR / "live_matches_current.parquet", index=False)
    if all_tables:
        tdf_all = pd.concat(all_tables, ignore_index=True)
        tdf_all.to_parquet(LIVE_DIR / "live_standings_probs.parquet", index=False)
        (LIVE_DIR / "live_standings_probs.json").write_text(
            json.dumps({"updated_at": updated_at, "rows": tdf_all.to_dict("records")}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        print("\n--- LIVE PREVIEW: EPL TOP 6 (2026/27 + 10,000 Monte Carlo Sims) ---")
        epl = tdf_all[tdf_all["comp_id"] == "EPL"].head(6)
        if not epl.empty:
            print(epl[["pos", "team", "mp", "pts", "gd", "elo", "exp_pts", "title_prob", "ucl_prob"]].to_string(index=False))
        egy = tdf_all[tdf_all["comp_id"] == "EGY"].head(5)
        if not egy.empty:
            print("\n--- LIVE PREVIEW: EGYPTIAN PREMIER LEAGUE TOP 5 ---")
            print(egy[["pos", "team", "mp", "pts", "gd", "elo", "exp_pts", "title_prob"]].to_string(index=False))
    if all_upcoming:
        udf_all = pd.concat(all_upcoming, ignore_index=True)
        udf_all.to_parquet(LIVE_DIR / "upcoming_match_probs.parquet", index=False)
        (LIVE_DIR / "upcoming_match_probs.json").write_text(
            json.dumps({"updated_at": updated_at, "rows": udf_all.to_dict("records")}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        print("\n--- NEXT UPCOMING MATCH PROBABILITIES (Dixon-Coles) ---")
        print(udf_all.head(8).to_string(index=False))

    print(f"\n[LIVE SYNC COMPLETE] Finished all leagues in {time.time()-t0:.1f}s -> {LIVE_DIR}")

if __name__ == "__main__":
    main()
'''

def setup_and_run_live_sync():
    print("\n=== [3/3] INSTALLING & RUNNING LIVE 2026/27 SYNC + PROBABILITY ENGINE ===")
    live_script = ROOT / "scripts/live_daily_sync.py"
    live_script.parent.mkdir(parents=True, exist_ok=True)
    live_script.write_text(LIVE_SYNC_CODE, encoding="utf-8")

    # Run it immediately so real probabilities are computed & printed right now
    subprocess.run([sys.executable, str(live_script)], check=False)

    # Create clean .bat wrapper & register 30-minute Task Scheduler job (no PowerShell quoting bugs)
    bat_p = ROOT / "run_live_sync.bat"
    bat_p.write_text(f'@echo off\r\ncd /d "%~dp0"\r\n"{sys.executable}" scripts\\live_daily_sync.py\r\n', encoding="ascii")
    res = subprocess.run(
        ["schtasks", "/Create", "/TN", "PitchAtlas_LiveSync", "/TR", str(bat_p.resolve()), "/SC", "MINUTE", "/MO", "30", "/F"],
        capture_output=True, text=True,
    )
    if res.returncode == 0:
        print("  [SCHEDULER] Registered PitchAtlas_LiveSync (runs automatically every 30 mins).")
    else:
        print(f"  [SCHEDULER NOTE] {res.stderr.strip() or res.stdout.strip()}")

if __name__ == "__main__":
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_master_gold_sync(stamp)
    write_compact_audit()
    setup_and_run_live_sync()
