# Får inte följa med i PR-grenen

Notis för det privata repot. Bygg PR-grenen **ny från `upstream/main`** och lägg in
färdiga ändringar i rena commits. Pusha aldrig `dragonbane` till `fork`: historiken
(från commit `751de19`) innehåller materialet nedan.

## Utelämna helt
- Den här filen (`NOT-FOR-PR.md`)
- `docs/production/` (plan och anteckningar, git-ignorerad)
- `world-kits/*/private/` (tabeller ur böckerna, git-ignorerad)
- `world-state/`, `source-material/`, säkerhetskopior

## Rensat i arbetsträdet (finns kvar i historiken)
- Repots `ruleset.json` har bara strukturen, nu i `world-kits/dragonbane/`
- Sessionsfrågorna läses ur kampanjens `terms`
- Testdata och tester är påhittade
- Det svenska avsnittet ligger i `CLAUDE.local.md` (git-ignorerad)

## Kvar att göra
- `lib/dragonbane_books.py`: svenska rubrikord och typsnitt (layoutprofil, steg 3)
- `tests/test_dragonbane_stage2.py`: parsertestens påhittade text är svensk

## Kontrollera före PR
- Sök igenom hela diffen efter bokcitat, sidhänvisningar och egennamn ur äventyret.
- `README.md`: Dragonbane-avsnittet ska stämma med läget då.
