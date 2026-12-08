# Får inte följa med i PR-grenen

Notis för det privata repot. Bygg PR-grenen **ny från `upstream/main`** och lägg in
färdiga ändringar i rena commits. Pusha aldrig `dragonbane` till `fork`: historiken
(från commit `751de19`) innehåller materialet nedan.

## Utelämna helt
- Den här filen (`NOT-FOR-PR.md`)
- `docs/production/` (plan och anteckningar, git-ignorerad)
- `world-kits/*/private/` (tabeller ur böckerna, git-ignorerad)
- `world-state/`, `source-material/`, säkerhetskopior

## Rensa eller skriv om först
- `world-kits/drakar-och-demoner/ruleset.json`: färdighetslista och skapartabeller ur regelboken
- `lib/roll_under.py`: sessionsfrågorna ordagrant ur boken
- `tests/fixtures/dod/`: inte granskade för bokinnehåll
- Tester som återger bokens tabeller, till exempel i `tests/test_dod_chargen.py`
- `CLAUDE.md`: det svenska avsnittet "Spoilerfri visning"

## Kontrollera före PR
- Sök igenom hela diffen efter bokcitat, sidhänvisningar och egennamn ur äventyret.
- `README.md`: Dragonbane-avsnittet ska stämma med läget då.
