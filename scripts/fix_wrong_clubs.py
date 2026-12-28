import argparse
import json
import re
import shutil
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import pandas as pd

USER_AGENT = "PitchAtlasClubAudit/1.1 (https://localhost; local-data-fix)"
SPARQL_URL = "https://query.wikidata.org/sparql"

INTL_COMP_RE = re.compile(
    r"(world[-_ ]?cup|euro|copa[-_ ]?am|afcon|africa[-_ ]?cup|asian[-_ ]?cup|confederations|olympic|nations[-_ ]?league|\bWC\b|\bEC\b|\bCA\b|\bAC\b)",
    re.I,
)
NAT_TEAM_RE = re.compile(r"(men'?s national|women'?s national|national .*?(football|soccer) team)", re.I)
YOUTH_RE = re.compile(r"(\bu-?(1[5-9]|2[0-3])\b|under-(1[5-9]|2[0-3])|\byouth\b|\bacademy\b|\bprimavera\b|\bcastilla\b|\bjuvenil\b|\bii\b|\b b$)", re.I)

STOP_TOKENS = {
    "fc", "cf", "sc", "ac", "as", "sv", "ss", "cd", "ud", "rc", "rcd", "ca", "sl",
    "sk", "fk", "afc", "cfc", "bk", "ik", "if", "nk", "gnk", "pfk", "club", "de",
    "la", "el", "del", "football", "soccer", "sporting", "atletico", "real",
    "united", "city", "olympique", "borussia", "eintracht", "vfb", "vfl", "tsv",
    "rb", "ogc", "osc", "us", "ssc", "uc", "acf", "hellas", "stade", "1", "04",
    "05", "1899", "1909", "men", "mens", "national", "association", "team",
}

CLUB_EQUIV = {
    "inter milan": "internazionale",
    "internazionale milano": "internazionale",
    "psg": "paris saint germain",
    "man utd": "manchester united",
    "man united": "manchester united",
    "man city": "manchester city",
    "spurs": "tottenham hotspur",
    "wolves": "wolverhampton wanderers",
    "bayern munchen": "bayern munich",
    "fc bayern munchen": "fc bayern munich",
    "athletic bilbao": "athletic club",
    "ulsan hd fc": "ulsan hyundai fc",
    "ulsan hd": "ulsan hyundai",
    "al ahly sc": "al ahly",
    "al ittihad alexandria": "al ittihad alexandria",
}

NAT_CANON = {
    "emirates": "United Arab Emirates",
    "uae": "United Arab Emirates",
    "united arab emirates": "United Arab Emirates",
    "korea republic": "South Korea",
    "republic of korea": "South Korea",
    "china pr": "China",
    "people s republic of china": "China",
    "iran": "Iran",
    "islamic republic of iran": "Iran",
}

# Verified historical overrides for multi-club transfer seasons
VERIFIED_OVERRIDES = {
    ("José Roberto Rodrigues Mota", "2010"): "Suwon Samsung Bluewings FC",
    ("Leandro Montera da Silva", "2009"): "Gamba Osaka",
    ("Nantawat Tansopa", "2008"): "Krung Thai Bank F.C.",
    ("Emmanuel Clottey", "2012"): "Berekum Chelsea F.C.",
    ("Jonathan Calleri", "2016"): "São Paulo FC",
    ("Thiago Ribeiro", "2010"): "Cruzeiro E.C.",
    ("Santiago Salcedo", "2005"): "Cerro Porteño",
    ("Luís Fabiano", "2004"): "São Paulo FC",
    ("Francisco Bertocchi", "1970"): "Liga Deportiva Universitaria de Quito",
    ("Salva Ballesta", "1999/00"): "Racing de Santander",
    ("Franco Cucinotta", "1976/77"): "FC Zürich",
    ("Claudio Pizarro", "2009/10"): "SV Werder Bremen",
    ("Dániel Zsóri", "2018/19"): "Debreceni VSC",
    ("Wendell Silva Lira", "2014/15"): "Goianésia Esporte Clube",
    ("Yoon Bit-garam", "2020"): "Ulsan HD FC",
}

# Known suspicious Wikidata rows that should stay in MANUAL_REVIEW instead of auto-fixing
SKIP_AUTO = {
    ("Rodrigo Mendes", "2012"),
}

EXTRA_CHAR_MAP = str.maketrans({
    "ø": "o", "Ø": "O", "ł": "l", "Ł": "L",
    "đ": "d", "Đ": "D", "ß": "ss", "æ": "ae",
    "Æ": "AE", "œ": "oe", "Œ": "OE", "ı": "i",
})

def safe_str(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    return "" if s.lower() == "nan" else s

def norm_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").translate(EXTRA_CHAR_MAP))
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return CLUB_EQUIV.get(s, s)

def club_tokens(s: str) -> set[str]:
    n = norm_text(s)
    toks = {t for t in n.split() if t and t not in STOP_TOKENS}
    return toks or set(n.split())

def clubs_match(a: str, b: str) -> bool:
    na, nb = norm_text(a), norm_text(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    ta, tb = club_tokens(a), club_tokens(b)
    if not ta or not tb:
        return False
    inter = ta & tb
    return bool(inter) and (len(inter) / min(len(ta), len(tb)) >= 0.6)

def clean_nat_label(label: str) -> str:
    s = re.sub(r"\s*(men'?s|women'?s)?\s*national\s+(association\s+)?(football|soccer)\s+team$", "", label, flags=re.I).strip()
    return NAT_CANON.get(norm_text(s), s)

def parse_season_bounds(val) -> tuple[int | None, int | None]:
    s = safe_str(val)
    m = re.search(r"(18\d{2}|19\d{2}|20\d{2})\s*[-/]\s*(\d{2,4})", s)
    if m:
        y1 = int(m.group(1))
        y2_raw = m.group(2)
        y2 = int(y2_raw) if len(y2_raw) == 4 else (y1 // 100) * 100 + int(y2_raw)
        if y2 < y1:
            y2 += 100
        return y1, y2
    m = re.search(r"(18\d{2}|19\d{2}|20\d{2})", s)
    if m:
        y = int(m.group(1))
        return y, y
    return None, None

def parse_wd_year(val: str | None) -> int | None:
    if not val:
        return None
    m = re.search(r"(\d{4})", val)
    return int(m.group(1)) if m else None

def query_wikidata_batch(qids: list[str]) -> dict:
    values = " ".join(f"wd:{q}" for q in qids)
    sparql = f"""
    SELECT ?p ?teamLabel ?start ?end ?sportCountryLabel ?citizenLabel WHERE {{
      VALUES ?p {{ {values} }}
      OPTIONAL {{
        ?p p:P54 ?stmt .
        ?stmt ps:P54 ?team .
        OPTIONAL {{ ?stmt pq:P580 ?start . }}
        OPTIONAL {{ ?stmt pq:P582 ?end . }}
      }}
      OPTIONAL {{ ?p wdt:P1532 ?sportCountry . }}
      OPTIONAL {{ ?p wdt:P27 ?citizen . }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    """
    params = urllib.parse.urlencode({"query": sparql, "format": "json"})
    req = urllib.request.Request(
        f"{SPARQL_URL}?{params}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            if attempt == 2:
                print(f"  [WARN] SPARQL batch failed ({len(qids)} QIDs): {e}")
                return {"results": {"bindings": []}}
            time.sleep(2 * (attempt + 1))

def fetch_wd_history(qids: list[str]) -> dict[str, dict]:
    out = {q: {"clubs": [], "nat_teams": [], "countries": set()} for q in qids}
    seen_stints = defaultdict(set)
    chunk_size = 40
    for i in range(0, len(qids), chunk_size):
        chunk = qids[i:i + chunk_size]
        print(f"  Querying Wikidata P54 [{i + 1}-{min(i + chunk_size, len(qids))}/{len(qids)}]...")
        data = query_wikidata_batch(chunk)
        for b in data.get("results", {}).get("bindings", []):
            q = b["p"]["value"].rsplit("/", 1)[-1]
            if q not in out:
                continue
            sc = b.get("sportCountryLabel", {}).get("value")
            ct = b.get("citizenLabel", {}).get("value")
            if sc and not re.match(r"^Q\d+$", sc):
                out[q]["countries"].add(clean_nat_label(sc))
            if ct and not re.match(r"^Q\d+$", ct):
                out[q]["countries"].add(clean_nat_label(ct))
            tlabel = b.get("teamLabel", {}).get("value")
            if not tlabel or re.match(r"^Q\d+$", tlabel):
                continue
            sy = parse_wd_year(b.get("start", {}).get("value"))
            ey = parse_wd_year(b.get("end", {}).get("value"))
            key = (q, tlabel, sy, ey)
            if key in seen_stints[q]:
                continue
            seen_stints[q].add(key)
            if NAT_TEAM_RE.search(tlabel):
                if not YOUTH_RE.search(tlabel):
                    out[q]["nat_teams"].append((tlabel, sy, ey))
            elif not YOUTH_RE.search(tlabel):
                out[q]["clubs"].append((tlabel, sy, ey))
        time.sleep(0.35)
    return out

def active_in_season(stints: list[tuple[str, int | None, int | None]], y1: int, y2: int) -> list[str]:
    dated = sorted((s for s in stints if s[1] is not None), key=lambda x: x[1])
    exact = []
    for idx, (label, sy, ey) in enumerate(dated):
        if ey is not None:
            eff_end = ey
        else:
            later_starts = [s2 for _, s2, _ in dated[idx + 1:] if s2 > sy]
            if later_starts:
                # Cap open-ended stint when a later club stint begins
                eff_end = min(later_starts)
            else:
                eff_end = 2027 if sy >= 2018 else sy + 4
        if sy <= y2 and eff_end >= y1:
            exact.append(label)
    return list(dict.fromkeys(exact))

def is_intl_row(comp_val: str, club_val: str) -> bool:
    if NAT_TEAM_RE.search(club_val or ""):
        return True
    return bool(INTL_COMP_RE.search(comp_val or ""))

def is_egy_row(comp_val: str) -> bool:
    return "egy" in (comp_val or "").lower()

def slug_candidates(name: str) -> list[str]:
    ascii_nfkd = unicodedata.normalize("NFKD", (name or "").translate(EXTRA_CHAR_MAP))
    s1 = re.sub(r"[^a-z0-9]+", "-", ascii_nfkd.encode("ascii", "ignore").decode("ascii").lower()).strip("-")
    s2 = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return list(dict.fromkeys([s for s in (s1, s2) if s]))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Write verified club fixes to parquets & manifest.json")
    parser.add_argument("--report", default="club_audit_report.csv", help="Save full audit CSV")
    args = parser.parse_args()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    scorers_p = Path("artifacts/gold/history/season_top_scorers.parquet")
    roster_p = Path("artifacts/gold/history/player_season_roster.parquet")
    manifest_p = Path("frontend/public/players/manifest.json")

    sdf = pd.read_parquet(scorers_p)
    rdf = pd.read_parquet(roster_p)
    comp_col = next((c for c in ("comp_id", "competition_code", "competition", "league_code", "league") if c in sdf.columns), None)
    ed_col = "edition_id" if "edition_id" in sdf.columns else None
    print(f"Loaded scorers={len(sdf)} rows, roster={len(rdf)} rows | comp_col={comp_col}")

    qids = sorted({
        safe_str(q)
        for df in (sdf, rdf)
        if "player_qid" in df.columns
        for q in df["player_qid"].dropna()
        if re.match(r"^Q\d+$", safe_str(q))
    })
    print(f"Unique QIDs to verify on Wikidata: {len(qids)}")
    wd = fetch_wd_history(qids)

    fixes = {}  # (player_name, season_label, old_club) -> (new_club, reason)
    audit_rows = []
    combined = pd.concat([sdf, rdf], ignore_index=True)

    for _, row in combined.iterrows():
        pname = safe_str(row.get("player_name"))
        season = safe_str(row.get("season_label"))
        old_club = safe_str(row.get("club_name"))
        qid = safe_str(row.get("player_qid"))
        comp = safe_str(row.get(comp_col)) if comp_col else ""
        edition = safe_str(row.get(ed_col)) if ed_col else ""
        key = (pname, season, old_club)
        if key in fixes:
            continue

        # 0) Verified manual overrides
        if (pname, season) in VERIFIED_OVERRIDES:
            target = VERIFIED_OVERRIDES[(pname, season)]
            if not clubs_match(old_club, target):
                fixes[key] = (target, "verified_override")
                audit_rows.append({"status": "AUTO_FIX", "reason": "verified_override", "player": pname, "qid": qid, "comp": comp, "edition": edition, "season": season, "old_club": old_club, "new_club": target, "candidates": ""})
            continue

        if (pname, season) == ("James Rodríguez", "2013/14") and not old_club:
            if "puskas" in comp.lower() or "puskas" in edition.lower():
                fixes[key] = ("Colombia", "verified_puskas_override")
                audit_rows.append({"status": "AUTO_FIX", "reason": "verified_puskas_override", "player": pname, "qid": qid, "comp": comp, "edition": edition, "season": season, "old_club": old_club, "new_club": "Colombia", "candidates": ""})
                continue

        if (pname, season) in SKIP_AUTO:
            audit_rows.append({"status": "MANUAL_REVIEW", "reason": "skipped_suspicious_wd_row", "player": pname, "qid": qid, "comp": comp, "edition": edition, "season": season, "old_club": old_club, "new_club": "", "candidates": "Verify player/year (Rodrigo Mendes won 2002 Libertadores w/ Gremio)"})
            continue

        # 1) Egyptian Al Ittihad disambiguation
        if is_egy_row(comp) and norm_text(old_club) == "al ittihad":
            fixes[key] = ("Al Ittihad Alexandria", "egy_al_ittihad_disambig")
            audit_rows.append({"status": "AUTO_FIX", "reason": "egy_al_ittihad_disambig", "player": pname, "qid": qid, "comp": comp, "edition": edition, "season": season, "old_club": old_club, "new_club": "Al Ittihad Alexandria", "candidates": ""})
            continue

        if not re.match(r"^Q\d+$", qid) or qid not in wd:
            continue
        y1, y2 = parse_season_bounds(season)
        if not y1:
            continue

        info = wd[qid]
        if is_intl_row(comp, old_club):
            active_nats = [clean_nat_label(t) for t in active_in_season(info["nat_teams"], y1, y2)]
            all_nats = list(dict.fromkeys(clean_nat_label(t) for t, _, _ in info["nat_teams"]))
            nat_cands = list(dict.fromkeys(active_nats or all_nats or sorted(info["countries"])))
            if not nat_cands:
                continue
            old_clean = clean_nat_label(old_club)
            if any(clubs_match(old_clean, c) for c in nat_cands):
                if NAT_TEAM_RE.search(old_club) or old_club != old_clean:
                    fixes[key] = (old_clean, "strip_verbose_nat_suffix")
                    audit_rows.append({"status": "AUTO_FIX", "reason": "strip_verbose_nat_suffix", "player": pname, "qid": qid, "comp": comp, "edition": edition, "season": season, "old_club": old_club, "new_club": old_clean, "candidates": "; ".join(nat_cands)})
                continue
            if len(nat_cands) == 1:
                fixes[key] = (nat_cands[0], "wrong_nat_champion")
                audit_rows.append({"status": "AUTO_FIX", "reason": "wrong_nat_champion", "player": pname, "qid": qid, "comp": comp, "edition": edition, "season": season, "old_club": old_club, "new_club": nat_cands[0], "candidates": "; ".join(nat_cands)})
            else:
                audit_rows.append({"status": "MANUAL_REVIEW", "reason": "ambiguous_nat_team", "player": pname, "qid": qid, "comp": comp, "edition": edition, "season": season, "old_club": old_club, "new_club": "", "candidates": "; ".join(nat_cands)})
        else:
            active_clubs = active_in_season(info["clubs"], y1, y2)
            all_clubs = list(dict.fromkeys(t for t, _, _ in info["clubs"]))
            if not active_clubs:
                continue
            if old_club and any(clubs_match(old_club, c) for c in active_clubs):
                continue
            wide_clubs = active_in_season(info["clubs"], y1 - 1, y2 + 1)
            if old_club and any(clubs_match(old_club, c) for c in wide_clubs):
                continue
            if len(active_clubs) == 1:
                reason = "fill_blank_club" if not old_club else "wrong_club_champion"
                fixes[key] = (active_clubs[0], reason)
                audit_rows.append({"status": "AUTO_FIX", "reason": reason, "player": pname, "qid": qid, "comp": comp, "edition": edition, "season": season, "old_club": old_club, "new_club": active_clubs[0], "candidates": "; ".join(active_clubs)})
            else:
                in_career = bool(old_club) and any(clubs_match(old_club, c) for c in all_clubs)
                if not in_career:
                    audit_rows.append({"status": "MANUAL_REVIEW", "reason": "multi_club_season_mismatch", "player": pname, "qid": qid, "comp": comp, "edition": edition, "season": season, "old_club": old_club, "new_club": "", "candidates": "; ".join(active_clubs)})

    adf = pd.DataFrame(audit_rows).drop_duplicates()
    if not adf.empty:
        adf.to_csv(args.report, index=False, encoding="utf-8-sig")

    auto_df = adf[adf["status"] == "AUTO_FIX"] if not adf.empty else pd.DataFrame()
    rev_df = adf[adf["status"] == "MANUAL_REVIEW"] if not adf.empty else pd.DataFrame()

    print(f"\n=== CLUB AUDIT SUMMARY (saved to {args.report}) ===")
    print(f"  AUTO_FIX ready: {len(auto_df)} unique (player, season, old_club) entries")
    if not auto_df.empty:
        print(auto_df["reason"].value_counts().to_string())
        non_strip = auto_df[auto_df["reason"] != "strip_verbose_nat_suffix"]
        print(f"\nNon-suffix AUTO_FIX rows ({len(non_strip)}):")
        print(non_strip[["reason", "comp", "player", "season", "old_club", "new_club"]].to_string(index=False))
    print(f"\n  MANUAL_REVIEW remaining: {len(rev_df)}")
    if not rev_df.empty:
        print(rev_df[["reason", "comp", "edition", "player", "season", "old_club", "candidates"]].to_string(index=False))

    if not args.apply or not fixes:
        if not args.apply:
            print("\nDry-run complete. If the table above looks clean, run: python .\\fix_wrong_clubs.py --apply")
        return

    for p, df in ((scorers_p, sdf), (roster_p, rdf)):
        changed = 0
        for idx, row in df.iterrows():
            key = (safe_str(row.get("player_name")), safe_str(row.get("season_label")), safe_str(row.get("club_name")))
            if key in fixes:
                df.at[idx, "club_name"] = fixes[key][0]
                changed += 1
        if changed:
            shutil.copy2(p, p.with_name(f"{p.name}.{stamp}.bak"))
            df.to_parquet(p, index=False)
            print(f"[APPLIED] Updated {changed} rows in {p}")

    if manifest_p.exists():
        mdata = json.loads(manifest_p.read_text(encoding="utf-8"))
        bseason = mdata.get("by_player_season", {})
        m_changed = 0
        for (pname, season, old_club), (new_club, _) in fixes.items():
            for slug in slug_candidates(pname):
                mk = f"{slug}::{season}"
                entry = bseason.get(mk)
                if isinstance(entry, dict):
                    for fld in ("club", "club_name"):
                        if safe_str(entry.get(fld)) == old_club:
                            entry[fld] = new_club
                            m_changed += 1
        if m_changed:
            shutil.copy2(manifest_p, manifest_p.with_name(f"{manifest_p.name}.{stamp}.bak"))
            manifest_p.write_text(json.dumps(mdata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"[APPLIED] Synced {m_changed} entries in {manifest_p}")

if __name__ == "__main__":
    main()

