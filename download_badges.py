import json
import os
import re
import time
import urllib.parse
import urllib.request

OUT_DIR = r"D:\Zewail City\Year 2\Semester 1\PitchAtlas\frontend\public\badges"
os.makedirs(OUT_DIR, exist_ok=True)

def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")

print("Fetching club list from local PitchAtlas API...")
with urllib.request.urlopen("http://127.0.0.1:8000/ratings/clubs?limit=700", timeout=15) as resp:
    data = json.loads(resp.read().decode("utf-8"))

clubs = data if isinstance(data, list) else (data.get("clubs") or data.get("items") or data.get("rows") or [])
manifest = {}

for idx, c in enumerate(clubs[:120], 1):
    team = str(c.get("team") or c.get("club") or c.get("name") or "").strip()
    if not team:
        continue
    slug = slugify(team)
    out_file = os.path.join(OUT_DIR, f"{slug}.png")
    if os.path.exists(out_file):
        manifest[team] = f"/badges/{slug}.png"
        continue
    try:
        q = urllib.parse.quote(team)
        url = f"https://www.thesportsdb.com/api/v1/json/3/searchteams.php?t={q}"
        with urllib.request.urlopen(url, timeout=10) as r:
            res = json.loads(r.read().decode("utf-8"))
        teams = res.get("teams") or []
        badge_url = next((t.get("strBadge") or t.get("strTeamBadge") for t in teams if t.get("strSport") == "Soccer" and (t.get("strBadge") or t.get("strTeamBadge"))), None)
        if badge_url:
            urllib.request.urlretrieve(badge_url, out_file)
            manifest[team] = f"/badges/{slug}.png"
            print(f"[{idx}] Downloaded: {team}")
        else:
            print(f"[{idx}] Not found: {team}")
        time.sleep(0.25)
    except Exception as e:
        print(f"[{idx}] Skipped {team}: {e}")

with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8") as f:
    json.dump(manifest, f, indent=2, ensure_ascii=False)
print(f"\nDone! Saved {len(manifest)} club badges to {OUT_DIR}")