## Summary
Describe the changes in this pull request and why they are needed.

## Verification Checklist
- [ ] `ruff check .` passes with zero warnings
- [ ] `pytest -v` passes all unit, contract, leakage, and packaging tests
- [ ] Pure-football terminology scan returns zero hits
- [ ] Frontend type-check (`npx tsc --noEmit`) and build (`npm run build`) pass (if `frontend/` changed)
- [ ] `artifacts/handoff_manifest.json` updated if report or shipped artifacts changed
