from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

ROOT = Path.cwd()
SKIP_DIRS = {".git", "node_modules", ".next", ".venv", "venv", "__pycache__", "dist", "build"}


def iter_files(base: Path, exts: set[str]):
    if not base.exists():
        return
    for p in base.rglob("*"):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.is_file() and p.suffix.lower() in exts:
            yield p


def backup_once(p: Path) -> None:
    bak = p.with_suffix(p.suffix + ".bak")
    if not bak.exists():
        shutil.copy2(p, bak)


# ---------------------------------------------------------------------------
# 1. Replace Israel -> Palestine across Frontend, Backend, and JSON Artifacts
# ---------------------------------------------------------------------------
print("=== [1/3] Remapping Israel -> Palestine across project ===")
patched_files: list[str] = []

# A) Patch JSON files in frontend/public & artifacts/gold (safe structured replacement)
def remap_obj(obj):
    if isinstance(obj, dict):
        new_d = {}
        for k, v in obj.items():
            nk = "Palestine" if k == "Israel" else ("PS" if k == "IL" else ("PSE" if k == "ISR" else k))
            nv = remap_obj(v)
            # If Palestine already exists and both are dicts with numeric counters, merge safely
            if nk in new_d and isinstance(new_d[nk], dict) and isinstance(nv, dict):
                for sk, sv in nv.items():
                    if isinstance(sv, (int, float)) and isinstance(new_d[nk].get(sk), (int, float)):
                        new_d[nk][sk] += sv
                    elif sk not in new_d[nk]:
                        new_d[nk][sk] = sv
            else:
                new_d[nk] = nv
        return new_d
    if isinstance(obj, list):
        return [remap_obj(x) for x in obj]
    if isinstance(obj, str):
        if obj.strip() == "Israel":
            return "Palestine"
        if obj.strip() in ("ISR", "IL"):
            return "PSE" if obj.strip() == "ISR" else "PS"
        return re.sub(r"\bIsrael\b", "Palestine", obj)
    return obj


for folder in [ROOT / "artifacts", ROOT / "frontend" / "public"]:
    for jp in iter_files(folder, {".json", ".geojson", ".topojson"}):
        if jp.stat().st_size > 25 * 1024 * 1024:
            continue
        try:
            raw = jp.read_text(encoding="utf-8")
            if "Israel" not in raw and '"ISR"' not in raw and '"376"' not in raw:
                continue
            data = json.loads(raw)
            updated = remap_obj(data)
            new_raw = json.dumps(updated, ensure_ascii=False, indent=2 if jp.stat().st_size < 500_000 else None)
            if new_raw != raw:
                backup_once(jp)
                jp.write_text(new_raw, encoding="utf-8")
                patched_files.append(str(jp.relative_to(ROOT)))
        except Exception as exc:
            print(f"  [WARN] Skipped JSON {jp.name}: {exc}")

# B) Patch Parquet country columns in artifacts/gold & artifacts/silver
try:
    import pandas as pd

    for pq in iter_files(ROOT / "artifacts", {".parquet"}):
        try:
            df = pd.read_parquet(pq)
            changed = False
            for col in df.columns:
                if df[col].dtype == object or str(df[col].dtype) == "string":
                    s = df[col].astype(str)
                    if s.str.contains(r"\bIsrael\b", regex=True, na=False).any() or s.isin(["ISR", "IL"]).any():
                        df[col] = df[col].replace({"Israel": "Palestine", "ISR": "PSE", "IL": "PS"})
                        mask = df[col].astype(str).str.contains(r"\bIsrael\b", regex=True, na=False)
                        if mask.any():
                            df.loc[mask, col] = df.loc[mask, col].astype(str).str.replace(r"\bIsrael\b", "Palestine", regex=True)
                        changed = True
            if changed:
                backup_once(pq)
                df.to_parquet(pq, index=False)
                patched_files.append(str(pq.relative_to(ROOT)))
        except Exception as exc:
            print(f"  [WARN] Skipped parquet {pq.name}: {exc}")
except ImportError:
    pass

# C) Patch source files (TS/TSX/JS/PY) for Israel -> Palestine & ISO 376 -> Palestine
for folder in [ROOT / "frontend" / "src", ROOT / "app"]:
    for sp in iter_files(folder, {".ts", ".tsx", ".js", ".jsx", ".py"}):
        src = sp.read_text(encoding="utf-8", errors="ignore")
        orig = src

        # Replace explicit "Israel" strings / keys
        src = re.sub(r'(["\'])Israel\1', r'\1Palestine\1', src)
        src = re.sub(r'(["\'])ISR\1', r'\1PSE\1', src)
        src = re.sub(r'(["\'])IL\1(?=\s*[:,\}\]])', r'\1PS\1', src)

        # In map/country files, also ensure ISO numeric 376 maps to Palestine
        if any(k in src.lower() for k in ("topojson", "world-atlas", "d3-geo", "geonaturalearth", "geomercator", "countries-110m", "countries-50m")):
            # Normalize feature name helper injection if world-atlas countries are parsed
            if "normalizeCountryName" not in src and "properties" in src:
                helper = (
                    "\nconst _PALESTINE_ALIASES = new Set(['Israel', 'West Bank', 'Gaza', 'Gaza Strip', 'State of Palestine', 'Occupied Palestinian Territory', 'ISR', '376']);\n"
                    "function normalizeCountryName(raw: string, id?: string | number): string {\n"
                    "  const s = String(raw || '').trim();\n"
                    "  const sid = String(id ?? '').trim();\n"
                    "  if (_PALESTINE_ALIASES.has(s) || sid === '376' || sid === '275') return 'Palestine';\n"
                    "  if (s === 'United States of America') return 'United States';\n"
                    "  if (s === 'Czechia') return 'Czech Republic';\n"
                    "  if (s === 'Côte d\\'Ivoire' || s === 'Cote d\\'Ivoire') return 'Ivory Coast';\n"
                    "  if (s === 'Türkiye') return 'Turkey';\n"
                    "  if (s === 'Korea, Republic of') return 'South Korea';\n"
                    "  return s;\n"
                    "}\n"
                )
                # Inject right after last import statement
                imports = list(re.finditer(r'^import\s+[^\n]+;\s*$', src, flags=re.M))
                if imports:
                    pos = imports[-1].end()
                    src = src[:pos] + "\n" + helper + src[pos:]

            # Replace common feature.properties.name reads with normalizeCountryName(...)
            src = re.sub(
                r'(\b\w+)\.properties\??\.name\b',
                r'normalizeCountryName(\1.properties?.name, \1.id)',
                src,
            )

            # Fix 1: Filter out Antarctica (ISO 010) so map framing is clean & centered
            src = re.sub(
                r'(\.features)\b(?!\.filter\([^)]*010)',
                r'\1.filter((f: any) => String(f?.id ?? "") !== "010" && String(f?.properties?.name ?? "") !== "Antarctica")',
                src,
                count=2,
            )

            # Fix 2: Crisp borders when zooming (non-scaling-stroke)
            if "non-scaling-stroke" not in src:
                src = re.sub(
                    r'(<path\b(?![^>]*vectorEffect)[^>]*?)(/?>)',
                    r'\1 vectorEffect="non-scaling-stroke"\2',
                    src,
                )

            # Fix 3: Ensure SVG has clean preserveAspectRatio & smooth cursor
            src = re.sub(
                r'<svg\b(?![^>]*preserveAspectRatio)',
                '<svg preserveAspectRatio="xMidYMid meet"',
                src,
            )

            # Fix 4: Clamp tooltip positioning so it never overflows off right/bottom edges
            src = re.sub(
                r'left:\s*tooltip\.x\s*\+\s*\d+',
                'left: Math.min(Math.max(tooltip.x + 14, 12), (typeof window !== "undefined" ? window.innerWidth - 260 : 800))',
                src,
            )
            src = re.sub(
                r'top:\s*tooltip\.y\s*\+\s*\d+',
                'top: Math.min(Math.max(tooltip.y + 14, 12), (typeof window !== "undefined" ? window.innerHeight - 140 : 500))',
                src,
            )

        if src != orig:
            backup_once(sp)
            sp.write_text(src, encoding="utf-8")
            patched_files.append(str(sp.relative_to(ROOT)))

# ---------------------------------------------------------------------------
# 2. Add Backend Response Middleware so Israel NEVER leaks from any API route
# ---------------------------------------------------------------------------
print("=== [2/3] Adding Palestine Normalization Middleware in app/history_routes.py ===")
hr = ROOT / "app" / "history_routes.py"
if hr.exists():
    hr_src = hr.read_text(encoding="utf-8")
    if "palestine_normalize_middleware" not in hr_src:
        mw_block = '''
    @app.middleware("http")
    async def palestine_normalize_middleware(request, call_next):
        from starlette.responses import Response
        response = await call_next(request)
        ctype = (response.headers.get("content-type") or "").lower()
        if "application/json" in ctype:
            body = b""
            async for chunk in response.body_iterator:
                body += chunk
            try:
                txt = body.decode("utf-8")
                if "Israel" in txt or '"ISR"' in txt:
                    txt = txt.replace("Israel", "Palestine").replace('"ISR"', '"PSE"')
                    body = txt.encode("utf-8")
            except Exception:
                pass
            headers = dict(response.headers)
            headers.pop("content-length", None)
            return Response(content=body, status_code=response.status_code, headers=headers, media_type="application/json")
        return response
'''
        hr_src = hr_src.replace(
            'def register_history_routes(app: Any) -> None:',
            'def register_history_routes(app: Any) -> None:\n' + mw_block,
        )
        backup_once(hr)
        hr.write_text(hr_src, encoding="utf-8")
        patched_files.append("app/history_routes.py")

print("=== [3/3] Summary of patched map & data files ===")
for f in sorted(set(patched_files)):
    print(f"  [OK] {f}")
if not patched_files:
    print("  [INFO] No additional files needed patching.")