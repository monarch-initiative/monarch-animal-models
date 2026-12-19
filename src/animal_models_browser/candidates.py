"""Candidate model organism database records for DisMech animal models.

DisMech records a confirmed link in `animal_models[].model_mappings`: the MGI
genotype, ZFIN fish or RGD strain that *is* this model (epic #15394, #15395).
This module produces the other side of that work -- the **leads**: for every
DisMech model with no mapping yet, the MOD records that may be it, with what
matched, what disagrees, and a tier.

A candidate is never an assertion. A curator reads both records before adding
an identifier; the rules here pair records by paper, gene, allele token and
disease, and all four can hold for the wrong arm of an experiment.

What the rules are, and why each one exists
-------------------------------------------
Curation of eleven tranches against MGI (epic comments on #15394) measured
where a paper-and-gene candidate list fails, and each rule below answers one of
those failures:

`SAME_PAPER`
    The record's own disease or phenotype annotations cite a paper the DisMech
    model cites. The phenotype route matters on its own: the records missed
    most often carry phenotype annotations and no disease annotation at all.
`SAME_PAPER_VIA_ALLELE`
    The record carries an allele whose *own* annotations cite the model's
    paper. MGI leaves many genotypes unannotated while annotating the allele,
    so a genotype-level publication join cannot see them.
`SAME_GENE` / `ONLY_MODEL_GENES`
    The record's genes overlap the model's genes, and -- stronger -- every gene
    it carries is one of the model's. A bare per-gene sweep is too wide on its
    own (a much-used gene accumulates compound genotypes from unrelated
    crosses), so it counts only with another rule.
`ALLELE_TOKEN`
    An allele or transgene token parsed from the DisMech `genotype` text
    (`tm1Dor`, `em1Goz`, `Tg(Nes-cre)1Kln`) appears in the record's label. This
    is what separates same-paper siblings, which is where a candidate list
    previously mis-filed records under the wrong model of one entry.
`MODELS_SAME_DISEASE`, `MODELS_SUBTYPE`, `MODELS_CLOSE_PARENT`
    The record's own `model_of` assertion lands on the entry's disease, a
    subtype, or a close parent.

Conflicts are reported next to the rules, never used to drop a row silently:
a taxon disagreement, genes the DisMech model does not name (a Cre driver or
the second half of a double mutant), an apparent zygosity disagreement, and a
disease with no MONDO path to the entry's.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from .matching import CLOSE_PARENT_MAX_DESCENDANTS
from .normalize import plain_genotype_label

MOD_PREFIXES = ("MGI", "ZFIN", "RGD")

# Species whose models can carry a `model_mappings` record at all, and the
# member database that holds it.
MOD_BY_TAXON = {
    "NCBITaxon:10090": "MGI",
    "NCBITaxon:7955": "ZFIN",
    "NCBITaxon:10116": "RGD",
}

RULE_LABELS = {
    "SAME_PAPER": "Same publication (record's own annotation)",
    "SAME_PAPER_VIA_ALLELE": "Same publication (record's allele)",
    "SAME_GENE": "Shares a gene with the model",
    "ENTRY_GENE": "Shares a causal gene of the DisMech entry",
    "ONLY_MODEL_GENES": "Carries only the model's genes",
    "ALLELE_TOKEN": "Allele or transgene named in the model's genotype",
    "MODELS_SAME_DISEASE": "Record models the entry's disease",
    "MODELS_SUBTYPE": "Record models a subtype of the entry's disease",
    "MODELS_CLOSE_PARENT": "Record models a close parent of the entry's disease",
}

CONFLICT_LABELS = {
    "TAXON_MISMATCH": "Record's taxon is not the model's species",
    "EXTRA_GENES": "Record carries genes the model does not name",
    "ZYGOSITY_DISAGREES": "Model's genotype text and the record's label disagree on zygosity",
    "DISEASE_UNRELATED": "Record's disease has no MONDO path to the entry's",
    "NO_DISEASE_ASSERTION": "Record carries no disease assertion of its own",
    "NO_SHARED_PUBLICATION": "No publication in common",
    "BETTER_MATCH_IN_ENTRY": "Another model in this entry matches this record more specifically",
}

TIER_LABELS = {
    "A": "A - same paper, same gene, allele token matches",
    "B": "B - same paper and gene",
    "C": "C - same paper only",
    "D": "D - allele token and gene, no shared paper",
    "E": "E - gene and disease, no shared paper",
}

STATUS_LABELS = {
    "CONFIRMED": "Confirmed in DisMech",
    "PENDING_PR": "Proposed in an open DisMech PR",
    "PROPOSED": "Candidate, not curated",
}

KIND_LABELS = {
    "CONFIRM_MODEL_MAPPING": "Confirm a candidate record",
    "GROUND_MODEL_GENE": "Ground a model gene in its own species",
    "CURATE_KG_MODEL": "Curate a MOD model missing from a DisMech entry",
    "REVIEW_DISEASE_DISAGREEMENT": "Review a disease disagreement",
}

NO_CANDIDATE_REASONS = {
    "SPECIES_HAS_NO_MOD": "The model's species has no Alliance member database of records",
    "SPECIES_NOT_NORMALIZED": "The model's species string maps to no single taxon",
    "NO_GENE_AND_NO_PAPER": "The model names neither a gene nor a publication",
    "NO_RECORD_MATCHED": "No record in the release matched any rule",
}

# A gene sweep on its own is too wide to offer; a model is capped at this many
# candidate rows, strongest tier first, and the row count is reported.
MAX_CANDIDATES_PER_MODEL = 12

_SUFFIX_ALLELE = re.compile(r"<([^<>]+)>")
_TRANSGENE = re.compile(r"Tg\([^)]*\)[0-9A-Za-z]*")
_TARGETED = re.compile(r"\b((?:tm|em|Gt|Rs|tn)[0-9][A-Za-z0-9.()*+-]*)")
_WORD = re.compile(r"[A-Za-z0-9]+")
_ZYGOSITY_TEXT = (
    ("HOMOZYGOUS", re.compile(r"\bhomozyg|\bnull/null|\b-/-|\(-/-\)", re.I)),
    ("HETEROZYGOUS", re.compile(r"\bheterozyg|\bhaploinsufficien|\b\+/-|\(\+/-\)", re.I)),
    ("HEMIZYGOUS", re.compile(r"\bhemizyg", re.I)),
)


def _tokens(text: str | None) -> set[str]:
    """Allele and transgene tokens in a genotype string, from either convention.

    DisMech writes free text (`Npr2(pwe/pwe) 4-bp deletion`, `Tg(SOD1*G93A)1Gur`);
    MGI and ZFIN write `Npr2<pwe>/Npr2<pwe>`. Both reduce to the same tokens.
    """
    if not text:
        return set()
    found: set[str] = set()
    for match in _SUFFIX_ALLELE.findall(text):
        found.add(match.strip())
    for match in _TRANSGENE.findall(text):
        found.add(re.sub(r"\s+", "", match))
    for match in _TARGETED.findall(text):
        found.add(match)
    # Parenthesised allele pairs: `Npr2(pwe/pwe)`, `Pde6b(rd1/rd1)`.
    for group in re.findall(r"\(([^()]*)\)", text):
        parts = [part.strip() for part in group.split("/") if part.strip()]
        if 1 <= len(parts) <= 2 and all(len(p) <= 24 and _WORD.fullmatch(p.replace("-", "")) for p in parts):
            found.update(parts)
    return {token for token in found if len(token) >= 3 and token not in {"+/+", "wild"}}


def _zygosity_from_label(label: str) -> str | None:
    """Zygosity a MOD genotype label states, or None when it does not state one."""
    parts = [p for p in label.split() if "/" in p]
    if not parts:
        return None
    for part in parts:
        left, _, right = part.partition("/")
        if right in {"Y"}:
            return "HEMIZYGOUS"
        if right == "0":
            continue  # a hemizygous transgene insertion, not a zygosity claim
        if right.endswith("<+>") or right == "+":
            return "HETEROZYGOUS"
        if left == right:
            return "HOMOZYGOUS"
    return None


def _zygosity_from_text(text: str | None) -> set[str]:
    if not text:
        return set()
    return {name for name, pattern in _ZYGOSITY_TEXT if pattern.search(text)}


def _model_genes(model: dict[str, Any]) -> tuple[set[str], set[str], set[str]]:
    """(MOD gene ids curated by DisMech, MOD gene ids derived from orthology, human genes)."""
    curated: set[str] = set()
    derived: set[str] = set()
    human: set[str] = set()
    for component in model.get("genetic_components") or []:
        gene = (component.get("model_gene") or {}).get("id")
        if gene and gene.split(":", 1)[0] in MOD_PREFIXES:
            if component.get("model_gene_basis") == "CURATED":
                curated.add(gene)
            else:
                derived.add(gene)
        human_gene = (component.get("human_gene") or {}).get("id")
        if human_gene and human_gene.startswith("HGNC:"):
            human.add(human_gene)
    return curated, derived, human


def _entry_disease(model: dict[str, Any]) -> str | None:
    associations = model.get("disease_associations") or []
    return associations[0]["disease"]["id"] if associations else None


def _disease_rules(candidate_diseases: set[str], entry_disease: str | None, kg):
    """Which disease rule the record's own assertions satisfy, and any conflict."""
    if not candidate_diseases:
        return [], ["NO_DISEASE_ASSERTION"]
    if not entry_disease:
        return [], []
    rules: list[str] = []
    if entry_disease in candidate_diseases:
        rules.append("MODELS_SAME_DISEASE")
    if any(entry_disease in kg.ancestors.get(d, ()) for d in candidate_diseases):
        rules.append("MODELS_SUBTYPE")
    if any(
        d in kg.ancestors.get(entry_disease, ())
        and kg.descendant_counts.get(d, 0) <= CLOSE_PARENT_MAX_DESCENDANTS
        for d in candidate_diseases
    ):
        rules.append("MODELS_CLOSE_PARENT")
    return rules, ([] if rules else ["DISEASE_UNRELATED"])


def _tier(rules: set[str]) -> str | None:
    paper = bool(rules & {"SAME_PAPER", "SAME_PAPER_VIA_ALLELE"})
    gene = bool(rules & {"SAME_GENE", "ENTRY_GENE", "ONLY_MODEL_GENES"})
    token = "ALLELE_TOKEN" in rules
    disease = bool(rules & {"MODELS_SAME_DISEASE", "MODELS_SUBTYPE", "MODELS_CLOSE_PARENT"})
    if paper and gene and token:
        return "A"
    if paper and gene:
        return "B"
    if paper:
        return "C"
    if token and gene:
        return "D"
    if gene and disease:
        return "E"
    return None


class CandidateIndex:
    """The per-record facts the rules read, built once per KG slice.

    ZFIN fish components are folded in where they are given: the KG has no
    nodes for morpholinos, CRISPRs or TALENs, so without that file a reagent
    fish reaches no gene at all and could only ever be a same-paper candidate.
    """

    def __init__(self, kg, zfin=None):
        self.kg = kg
        self.zfin = zfin
        self.labels: dict[str, str] = {}
        self.backgrounds: dict[str, str | None] = {}
        self.tokens: dict[str, set[str]] = {}
        self.genes: dict[str, set[str]] = {}
        self.diseases: dict[str, set[str]] = defaultdict(set)
        self.disease_publications: dict[str, set[str]] = defaultdict(set)
        for genotype_id, node in kg.genotypes.items():
            label, background = plain_genotype_label(node.get("name") or genotype_id)
            self.labels[genotype_id] = label
            self.backgrounds[genotype_id] = background
            self.tokens[genotype_id] = _tokens(label)
            genes: set[str] = set()
            for variant in kg.variants_by_genotype.get(genotype_id, []):
                genes.update(kg.genes_by_variant.get(variant["variant"], ()))
            genes.update(kg.direct_genes_by_genotype.get(genotype_id, ()))
            if zfin is not None and genotype_id.startswith("ZFIN:"):
                for gene_id, found in zfin.genes(genotype_id).items():
                    genes.add(gene_id)
                    for item in (*found["alleles"], *found["reagents"]):
                        self.tokens[genotype_id] |= _tokens(item.get("label") or "")
            self.genes[genotype_id] = genes
        self.genotypes_by_gene: dict[str, set[str]] = defaultdict(set)
        for genotype_id, genes in self.genes.items():
            for gene in genes:
                self.genotypes_by_gene[gene].add(genotype_id)
        for row in kg.model_of:
            self.diseases[row["genotype"]].add(row["disease"])
            for publication in row["publications"].split("|"):
                if publication:
                    self.disease_publications[row["genotype"]].add(publication)

    def taxon(self, genotype_id: str) -> str | None:
        return (self.kg.genotypes.get(genotype_id) or {}).get("in_taxon") or None

    def alleles(self, genotype_id: str) -> list[dict[str, str]]:
        found = [
            {"id": v["variant"], "label": plain_genotype_label(v["variant_label"] or v["variant"])[0]}
            for v in self.kg.variants_by_genotype.get(genotype_id, [])
        ]
        if self.zfin is not None and genotype_id.startswith("ZFIN:"):
            known = {allele["id"] for allele in found}
            for item in self.zfin.genes(genotype_id).values():
                found.extend(
                    {"id": entry["id"], "label": entry["label"]}
                    for entry in (*item["alleles"], *item["reagents"])
                    if entry["id"] not in known
                )
        return found


def _candidate_pool(model, index, gene_ids, publications, entry_disease) -> set[str]:
    """Records worth scoring for one model: paper routes plus a bounded gene sweep."""
    kg = index.kg
    pool: set[str] = set()
    for publication in publications:
        pool |= kg.genotypes_by_publication.get(publication, set())
        for allele in kg.alleles_by_publication.get(publication, set()):
            pool |= kg.genotypes_by_allele.get(allele, set())
    for gene in gene_ids:
        pool |= index.genotypes_by_gene.get(gene, set())
    return pool


def _named_genes(text: str, genes: set[str], kg) -> set[str]:
    """The genes among `genes` whose symbol the model's own text names.

    A DisMech entry often has several causal genes -- Lafora disease has EPM2A
    and NHLRC1 -- and sweeping all of them offers an `Nhlrc1` genotype for an
    `Epm2a-/-` model. When the model's own text names one of them, that is the
    gene it is about, and the others are dropped from the sweep.
    """
    if not genes or not text:
        return set()
    words = {word.casefold() for word in _WORD.findall(text)}
    return {gene for gene in genes if (kg.gene(gene).get("symbol") or "").casefold() in words}


def entry_sweep_genes(context: dict[str, Any], taxon: str | None, kg) -> set[str]:
    """MOD orthologs, in one species, of the DisMech entry's causal genes."""
    if not taxon:
        return set()
    genes: set[str] = set()
    for human_gene in context.get("causal_genes") or []:
        for match in kg.correspondences(human_gene=human_gene):
            model_gene = match["model_gene"]
            if (kg.gene(model_gene).get("taxon") or {}).get("id") == taxon:
                genes.add(model_gene)
    return genes


def model_candidates(model, index, *, mapped_records: set[str], entry_genes=()) -> dict[str, Any]:
    """Candidate rows for one DisMech animal model, strongest tier first."""
    taxon = (model.get("species") or {}).get("id")
    curated_genes, derived_genes, human_genes = _model_genes(model)
    gene_ids = curated_genes | derived_genes
    sweep_genes = {gene for gene in entry_genes if gene not in gene_ids}
    publications = set(model.get("publications") or [])
    genotype_text = " ".join(
        str(value)
        for value in (
            (model.get("genotype") or {}).get("label"),
            model.get("name"),
            model.get("description"),
        )
        if value
    )
    model_tokens = _tokens((model.get("genotype") or {}).get("label")) | _tokens(model.get("name"))
    for component in model.get("genetic_components") or []:
        for allele in component.get("alleles") or []:
            model_tokens |= _tokens(allele.get("label"))
    stated_zygosity = _zygosity_from_text(genotype_text)
    entry_disease = _entry_disease(model)
    named = _named_genes(genotype_text, sweep_genes, index.kg)
    if named:
        sweep_genes = named
    all_genes = gene_ids | sweep_genes

    if not taxon:
        reason = "SPECIES_NOT_NORMALIZED" if model.get("species_as_curated") else "SPECIES_HAS_NO_MOD"
        return {"rows": [], "reason": reason, "pool": 0}
    if taxon not in MOD_BY_TAXON:
        return {"rows": [], "reason": "SPECIES_HAS_NO_MOD", "pool": 0}
    if not all_genes and not publications:
        return {"rows": [], "reason": "NO_GENE_AND_NO_PAPER", "pool": 0}

    pool = _candidate_pool(model, index, all_genes, publications, entry_disease)
    scored: list[dict[str, Any]] = []
    for genotype_id in pool:
        if index.taxon(genotype_id) != taxon:
            continue  # a different species' record is never this model
        candidate_genes = index.genes.get(genotype_id, set())
        rules: list[str] = []
        shared_publications = sorted(
            publications & index.kg.publications_by_genotype.get(genotype_id, set())
        )
        allele_publications: set[str] = set()
        for allele in index.kg.variants_by_genotype.get(genotype_id, []):
            allele_publications |= index.kg.publications_by_allele.get(allele["variant"], set())
        shared_via_allele = sorted((publications & allele_publications) - set(shared_publications))
        if shared_publications:
            rules.append("SAME_PAPER")
        if shared_via_allele:
            rules.append("SAME_PAPER_VIA_ALLELE")
        if candidate_genes & gene_ids:
            rules.append("SAME_GENE")
        if candidate_genes & sweep_genes:
            rules.append("ENTRY_GENE")
        if candidate_genes and candidate_genes <= all_genes:
            rules.append("ONLY_MODEL_GENES")
        shared_tokens = sorted(model_tokens & index.tokens.get(genotype_id, set()))
        if shared_tokens:
            rules.append("ALLELE_TOKEN")
        candidate_diseases = index.diseases.get(genotype_id, set())
        disease_rules, disease_conflicts = _disease_rules(candidate_diseases, entry_disease, index.kg)
        rules.extend(disease_rules)

        tier = _tier(set(rules))
        if tier is None:
            continue
        conflicts = list(disease_conflicts)
        extra_genes = sorted(candidate_genes - all_genes) if all_genes else []
        if extra_genes:
            conflicts.append("EXTRA_GENES")
        if not shared_publications and not shared_via_allele:
            conflicts.append("NO_SHARED_PUBLICATION")
        label_zygosity = _zygosity_from_label(index.labels[genotype_id])
        if stated_zygosity and label_zygosity and label_zygosity not in stated_zygosity:
            conflicts.append("ZYGOSITY_DISAGREES")
        scored.append(
            {
                "record_id": genotype_id,
                "record_label": index.labels[genotype_id],
                "record_background": index.backgrounds.get(genotype_id),
                "record_source": genotype_id.split(":", 1)[0],
                "record_alleles": index.alleles(genotype_id),
                "record_genes": sorted(candidate_genes),
                "record_gene_symbols": [
                    index.kg.gene(gene)["symbol"] for gene in sorted(candidate_genes)
                ],
                "record_diseases": [
                    {"id": d, "label": index.kg.disease_labels.get(d) or d}
                    for d in sorted(candidate_diseases)
                ],
                "record_publications": sorted(index.disease_publications.get(genotype_id, set()))
                or sorted(index.kg.publications_by_genotype.get(genotype_id, set()))[:5],
                "shared_publications": shared_publications,
                "shared_publications_via_allele": shared_via_allele,
                "shared_tokens": shared_tokens,
                "extra_genes": extra_genes,
                "rules": rules,
                "rule_labels": [RULE_LABELS[rule] for rule in rules],
                "conflicts": conflicts,
                "conflict_labels": [CONFLICT_LABELS[c] for c in conflicts],
                "tier": tier,
                "tier_label": TIER_LABELS[tier],
                "already_mapped": genotype_id in mapped_records,
            }
        )
    scored.sort(
        key=lambda row: (
            row["tier"],
            -len(row["rules"]),
            len(row["conflicts"]),
            row["record_id"],
        )
    )
    return {
        "rows": scored[:MAX_CANDIDATES_PER_MODEL],
        "truncated": max(0, len(scored) - MAX_CANDIDATES_PER_MODEL),
        "total": len(scored),
        "reason": None if scored else "NO_RECORD_MATCHED",
        "pool": len(pool),
    }
