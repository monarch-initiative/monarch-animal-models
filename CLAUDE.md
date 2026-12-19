# CLAUDE.md

Monarch Animal Models is a generated, read-only catalog and faceted browser of
whole-organism disease models from DisMech `animal_models` and Alliance member
(MGI, ZFIN, RGD) `model_of` assertions in the Monarch KG. NAMO supplies the
`AnimalModel` class the destination schema extends. See AGENTS.md for the
boundaries.

## Commands

```bash
just refresh-pending # re-read open DisMech PRs into config/pending_dismech_prs.json
just build       # sync DisMech, slice the KG, generate dist/
just test        # Python and JavaScript tests
just check       # build, validate, and test
just serve       # serve dist/ at http://localhost:4174
just lint-schema # linkml-lint the destination schema
```

Set `DISMECH_ROOT`, `NAMO_ROOT`, or `KG_DUCKDB` when the inputs are elsewhere.

## Layout

- `schema/monarch_animal_models.yaml`: destination LinkML model
- `src/animal_models_browser/`: `dismech_source.py` (sync, records,
  neighborhoods), `kg_source.py` (slice, records), `normalize.py` (safe
  mappings), `matching.py` (precision, counterparts, coverage), `pipeline.py`
  (build, validate)
- `src/animal_models_browser/candidates.py`: candidate MOD records for a
  DisMech model (rules, conflicts, tiers); `worklist.py`: the four kinds of
  worklist row, and the measurement of the rules against DisMech's own curation
- `config/*.browser.json`: facets, search fields, and sorts per view
- `config/pending_dismech_prs.json`: links open DisMech PRs already add,
  refreshed by `just refresh-pending`
- `src/site/`: static browser; `core.js` is shared with monarch-nams
