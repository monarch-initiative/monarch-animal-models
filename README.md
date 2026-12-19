# Monarch Animal Models

Monarch Animal Models is a generated, read-only catalog and browser of
whole-organism disease models from two curated sources:

- **DisMech** `animal_models` entries, with their links into DisMech
  pathographs (`modeled_mechanisms`), evidence, and publications.
- **Alliance member genotype-to-disease assertions** (MGI, ZFIN, RGD) carried
  by the [Monarch KG](https://monarchinitiative.org/) as `biolink:model_of`
  edges, with each genotype's alleles and genes.
- **ZFIN fish components** ([`fish_components_fish.txt`](https://zfin.org/downloads)),
  which supply the genes targeted by morpholinos, CRISPRs, and TALENs. The KG
  has no nodes for these reagents, so without this file 40% of ZFIN fish reach
  no gene. Each gene link records which source supplied it.

It is a sibling of [monarch-nams](https://github.com/monarch-initiative/monarch-nams)
and follows the same pattern: copy sources with provenance, normalize into
reusable JSON, validate, and package a static faceted browser. There is no
database, server, or curation surface in this repository.

## What it shows

- **Animal models.** Every record from either source in one shape, with
  facets for source, species, model category, disease, human gene, model
  organism gene, pathograph relationship, and counterpart status.
- **Where the sources meet.** Each KG disease association is placed relative
  to DisMech entries (exact entry, more specific than an entry, or no entry).
  DisMech and KG records that cite the same publication, or share species and
  human gene with the same or a closely related disease, are linked as
  *counterpart candidates*, labeled with every rule that matched.

- **What to curate next.** A generated [curation worklist](#curation-worklist)
  of candidate MGI, ZFIN and RGD records for DisMech animal models, model genes
  to ground in their own species, and database models no DisMech entry covers.

The catalog JSON also carries **disease coverage rows** (not shown in the
browser): one per DisMech disorder entry, plus each KG model disease with no
exact DisMech entry, counting exact-disease models, KG models of subtypes, and
KG models of close parents. They serve as curation worklists, for example
DisMech entries with KG models but none curated in DisMech.

## Curation worklist

`dist/data/worklist.tsv` and `dist/data/worklist.json` are rebuilt on every
build, and `worklist.html` is the view of them. They answer one question for
DisMech: which model organism database record is this animal model, and what
else is waiting to be curated.

Four kinds of row, each asking for a different act:

| Kind | What it asks |
|---|---|
| `CONFIRM_MODEL_MAPPING` | Read this DisMech model against this MGI genotype, ZFIN fish or RGD strain, and add the identifier to `model_mappings` if it is the same model |
| `GROUND_MODEL_GENE` | Bind a model's gene in its own species instead of to the human `hgnc:` gene, or at all |
| `CURATE_KG_MODEL` | A database record models a DisMech entry's own disease and no DisMech model of that entry corresponds to it |
| `REVIEW_DISEASE_DISAGREEMENT` | One publication, two diseases with no MONDO path between them: DisMech's entry and the database's assertion |

**A row is a lead, never evidence.** It pairs records by publication, gene,
allele token and disease, and every one of those can hold for the wrong arm of
an experiment. A curator reads both records before adding an identifier; that
rule is DisMech's own, in its CLAUDE.md.

A row's `status` says whether the link is already curated: `CONFIRMED` when
DisMech `main` carries it, `PENDING_PR` when one of the open DisMech pull
requests in [`config/pending_dismech_prs.json`](config/pending_dismech_prs.json)
already adds it (so the same model is not curated twice), and `PROPOSED`
otherwise. The file therefore shrinks by itself as DisMech pull requests merge.
Refresh the pending list with `just refresh-pending` when the open pull
requests change.

### How candidates are found, and how well

| Rule | Why it exists |
|---|---|
| `SAME_PAPER` | The record's own disease *or phenotype* annotations cite a paper the model cites. The phenotype route finds records MGI never gave a disease annotation |
| `SAME_PAPER_VIA_ALLELE` | The paper reaches the record's *allele*, not the record: MGI leaves many genotypes unannotated |
| `SAME_GENE`, `ENTRY_GENE`, `ONLY_MODEL_GENES` | The record carries the model's gene, or a causal gene of the entry (most DisMech mouse models name no gene at all). When the model's own text names one of the entry's genes, only that gene is swept |
| `ALLELE_TOKEN` | An allele or transgene from the model's genotype text (`tm1Dor`, `em1Goz`, `Tg(Nes-cre)1Kln`) appears in the record's label. This is what separates same-paper siblings |
| `MODELS_SAME_DISEASE`, `MODELS_SUBTYPE`, `MODELS_CLOSE_PARENT` | The record's own `model_of` assertion lands on the entry's disease or near it |

Tiers A to E rank those combinations, strongest first. Disagreements -- a
taxon mismatch, genes the model does not name, an apparent zygosity
disagreement, an unrelated disease, another model of the same entry matching
more specifically -- are reported next to the rules and never used to drop a
row silently.

The build measures the rules against the links DisMech has already curated
(`stats.worklist.rule_measurement` in `worklist.json`, and the figures on the
page): what share of those links the rules offer for the right model, how many
candidate rows those models carry, and how often a record is offered under a
model of an entry that a *different* model of the same entry actually maps.
That last figure is the known hazard of a per-model menu and is published
rather than hidden.

## Destination model

[`schema/monarch_animal_models.yaml`](schema/monarch_animal_models.yaml) is the
LinkML model for the catalog. Its `AnimalModel` extends NAMO `AnimalModel`
(species, strain, life stage, environment) with genetic composition. The
**human disease gene**, the **model organism gene**, and the
**correspondence** between them are separate, because the relationship is not
always one-to-one orthology: zebrafish co-orthologs, human transgenes,
syntenic-region models, and models with no gene at all.

Every derived value carries a `ValueBasis`:

| Basis | Meaning |
|---|---|
| `CURATED` | Stated by the source record |
| `SAFE_MAPPING` | Mapped from curated free text by a documented exact-match table |
| `DERIVED` | Computed by this pipeline from another source (KG orthology) |
| `NOT_REPORTED` | The source recorded nothing |
| `NOT_NORMALIZED` | The source recorded a value no documented rule maps |

Orthology support currently comes from the Monarch KG (PANTHER families, and
ZFIN and Xenbase ortholog assertions). `OrthologySupport` reserves method-count
and best-score fields so a richer source, such as Alliance combined orthology,
can be layered in without a schema change.

Catalog records also carry flat, facet-friendly fields (`*_label`,
`*_symbols`, `counterpart_status`, …) derived from the schema fields for the
browser.

## Quick start

```bash
just build    # sync DisMech, slice the KG, download ZFIN components, build dist/
just check    # build, validate, and test
just serve    # http://localhost:4174
```

The default layout assumes sibling clones at `../dismech` and `../namo`.
Set `DISMECH_ROOT` and `NAMO_ROOT` (a `.env` file works) when they live
elsewhere.

`just kg-slice` queries the latest published Monarch KG DuckDB file over HTTPS;
DuckDB reads only the pages the queries touch, so this takes well under a minute
without downloading the 6.7 GB file. Set `KG_DUCKDB` to a local file to use
that instead (and `KG_VERSION` to record its release).

## Pipeline

```text
DisMech kb/disorders, kb/modules ── sync ──► .cache/dismech (+ provenance.json)
Monarch KG DuckDB (remote or local) ─ kg-slice ─► .cache/kg (gzipped TSVs + provenance.json)
ZFIN fish_components_fish.txt ─── zfin-sync ──► .cache/zfin (gzipped + provenance.json)
NAMO schema ───────────────────────────────────┐
                                                ▼
                      build ──► dist/data/catalog.json   full reusable catalog
                                dist/data/index.js       slim records for search and facets
                                dist/data/details/*.js   full records, loaded on demand
                                dist/data/worklist.json    curation worklist, full rows
                                dist/data/worklist.tsv     the same rows, flat
                                dist/data/worklist-index.js slim rows for worklist.html
                                dist/index.html, worklist.html, assets/
```

`build` refuses to run if any copied input no longer matches its checksum.
`validate` fails closed on inconsistent output: dangling ids, counterparts not
linked from both sides, bases that disagree with the evidence, and counts
that disagree with the records.

## Rules

These are the only places the pipeline turns one value into another:

- **Species** and **model category**: exact-match tables in
  [`normalize.py`](src/animal_models_browser/normalize.py). Multi-species
  values ("Mouse and rat") and compound descriptions stay raw.
- **Disease precision**: MONDO `rdfs:subClassOf` closure from the KG. An
  ancestor counts as a *close parent* only when it has at most
  `CLOSE_PARENT_MAX_DESCENDANTS` (20) MONDO descendants; without a cutoff,
  single KG models of umbrella terms would make nearly every entry look covered.
- **Genes for ZFIN fish**: the KG's allele -> gene links, completed from ZFIN
  fish components for reagent-targeted genes and alleles the KG leaves
  without a gene. Gene symbols are never parsed out of fish names.
- **Model genes for DisMech records**: KG orthologs of the curated HGNC gene,
  restricted to the record's normalized species, labeled `DERIVED`.
- **Counterpart candidates**: same publication; or same species, same human
  gene, and the same disease, a subtype, or a close parent.

Nothing is scored, ranked, or inferred from missing metadata.

## Source disclaimer

DisMech is an AI-curated research resource and is not medical advice. See the
[full DisMech disclaimer](https://dismech.monarchinitiative.org/elements/disclaimer/).

## License

BSD-3-Clause. Source data retains the licensing and attribution of DisMech,
the Monarch KG and its upstream sources, and NAMO.
