"""The curation worklist: what to do next in DisMech, as rows a machine can read.

Four kinds of row, kept apart because each asks a curator for a different act:

`CONFIRM_MODEL_MAPPING`
    A DisMech animal model and one MOD record that may be it. The main output.
    Read both records, then add the identifier to `model_mappings` in DisMech.
`GROUND_MODEL_GENE`
    A model in a species with an Alliance member database whose gene is
    unbound, or bound to the human `hgnc:` gene, with the model organism gene
    the KG's orthology offers.
`CURATE_KG_MODEL`
    An MGI, ZFIN or RGD record that models a DisMech entry's own disease, where
    no DisMech model of that entry corresponds to it. The lead is to curate the
    model, in DisMech, from the paper -- not to copy the row.
`REVIEW_DISEASE_DISAGREEMENT`
    The same publication curated to two diseases with no MONDO path between
    them: DisMech's entry, and the MOD's own assertion.

Every row carries its basis and a rank, and every row from the KG is a lead:
the KG row is never the evidence. Rows whose link is already curated in DisMech
are kept with `status: CONFIRMED` so the file shows its own shrinkage, and rows
an open DisMech pull request already covers are marked `PENDING_PR` so the same
work is not done twice.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .candidates import (
    CONFLICT_LABELS,
    KIND_LABELS,
    MOD_BY_TAXON,
    NO_CANDIDATE_REASONS,
    RULE_LABELS,
    STATUS_LABELS,
    TIER_LABELS,
    CandidateIndex,
    entry_sweep_genes,
    model_candidates,
)

KIND_ORDER = (
    "CONFIRM_MODEL_MAPPING",
    "GROUND_MODEL_GENE",
    "CURATE_KG_MODEL",
    "REVIEW_DISEASE_DISAGREEMENT",
)
TIER_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "": 5}
STATUS_ORDER = {"PROPOSED": 0, "PENDING_PR": 1, "CONFIRMED": 2}

# Columns of the flat TSV, in order. The JSON carries the same rows with their
# list fields unjoined.
TSV_COLUMNS = (
    "rank",
    "kind",
    "status",
    "tier",
    "dismech_entry",
    "dismech_entry_url",
    "dismech_model",
    "dismech_model_url",
    "species",
    "genotype_text",
    "model_genes",
    "human_genes",
    "model_publications",
    "record_id",
    "record_url",
    "record_source",
    "record_label",
    "record_background",
    "record_genes",
    "record_diseases",
    "record_publications",
    "shared_publications",
    "rules",
    "conflicts",
    "candidates_for_this_model",
    "note",
)

MONARCH_ENTITY = "https://monarchinitiative.org"

GROUNDING_RULE_LABELS = {
    "ORTHOLOG_FROM_KG": "Model organism gene offered by the KG's orthology",
}


def _pending_index(pending: dict[str, Any]) -> dict[tuple[str, str], list[str]]:
    """(DisMech entry id, record CURIE) -> the open PRs that add that link."""
    index: dict[tuple[str, str], list[str]] = defaultdict(list)
    for item in pending.get("mappings") or []:
        key = (str(item["dismech_entry"]), str(item["record_id"]))
        label = f"#{item['pull_request']}"
        if label not in index[key]:
            index[key].append(label)
    return dict(index)


def _joined(value: Any) -> str:
    if isinstance(value, list):
        return "|".join(str(item) for item in value)
    return "" if value is None else str(value)


def worklist_tsv(rows: list[dict[str, Any]]) -> str:
    lines = ["\t".join(TSV_COLUMNS)]
    for row in rows:
        lines.append(
            "\t".join(_joined(row.get(column)).replace("\t", " ").replace("\n", " ") for column in TSV_COLUMNS)
        )
    return "\n".join(lines) + "\n"


def _candidate_row(model, context, candidate, *, status, pull_requests, candidate_count):
    return {
        "kind": "CONFIRM_MODEL_MAPPING",
        "status": status,
        "pull_requests": pull_requests,
        "tier": candidate["tier"],
        "tier_label": TIER_LABELS[candidate["tier"]],
        "dismech_entry": context["id"],
        "dismech_entry_name": context["name"],
        "dismech_entry_url": context["page_url"],
        "dismech_model": model["name"],
        "dismech_model_id": model["id"],
        "dismech_model_url": model["source_record_url"],
        "species": (model.get("species") or {}).get("label") or model.get("species_as_curated"),
        "genotype_text": (model.get("genotype") or {}).get("label"),
        "model_genes": [
            (component.get("model_gene") or {}).get("symbol")
            for component in model.get("genetic_components") or []
            if (component.get("model_gene") or {}).get("symbol")
        ],
        "human_genes": [
            (component.get("human_gene") or {}).get("symbol")
            for component in model.get("genetic_components") or []
            if (component.get("human_gene") or {}).get("symbol")
        ],
        "model_publications": model.get("publications") or [],
        "record_id": candidate["record_id"],
        "record_url": f"{MONARCH_ENTITY}/{candidate['record_id']}",
        "record_source": candidate["record_source"],
        "record_label": candidate["record_label"],
        "record_background": candidate["record_background"],
        "record_alleles": [allele["label"] for allele in candidate["record_alleles"]],
        "record_genes": candidate["record_gene_symbols"],
        "record_diseases": [disease["label"] for disease in candidate["record_diseases"]],
        "record_disease_ids": [disease["id"] for disease in candidate["record_diseases"]],
        "record_publications": candidate["record_publications"],
        "shared_publications": candidate["shared_publications"]
        + candidate["shared_publications_via_allele"],
        "rules": candidate["rules"],
        "rule_labels": candidate["rule_labels"],
        "conflicts": candidate["conflicts"],
        "conflict_labels": candidate["conflict_labels"],
        "candidates_for_this_model": candidate_count,
        "note": None,
    }


def build_worklist(
    dismech_models: list[dict[str, Any]],
    kg_models: list[dict[str, Any]],
    contexts: list[dict[str, Any]],
    diseases: list[dict[str, Any]],
    kg,
    pending: dict[str, Any],
    zfin=None,
) -> dict[str, Any]:
    """Every worklist row, plus the measurement of the candidate rules."""
    index = CandidateIndex(kg, zfin)
    context_by_id = {context["id"]: context for context in contexts}
    pending_by_key = _pending_index(pending)
    kg_by_id = {model["id"]: model for model in kg_models}

    curated_by_model: dict[str, set[str]] = {}
    curated_records_by_entry: dict[str, set[str]] = defaultdict(set)
    for model in dismech_models:
        records = {m["record_id"] for m in model.get("model_mappings") or []}
        if records:
            curated_by_model[model["id"]] = records
            curated_records_by_entry[model["context_id"]] |= records
    pending_records_by_entry: dict[str, set[str]] = defaultdict(set)
    for (entry, record) in pending_by_key:
        pending_records_by_entry[entry].add(record)

    sweep_cache: dict[tuple[str, str | None], set[str]] = {}
    candidates_by_model: dict[str, dict[str, Any]] = {}
    for model in dismech_models:
        context = context_by_id.get(model["context_id"]) or {}
        taxon = (model.get("species") or {}).get("id")
        key = (model["context_id"], taxon)
        if key not in sweep_cache:
            sweep_cache[key] = entry_sweep_genes(context, taxon, kg)
        candidates_by_model[model["id"]] = model_candidates(
            model,
            index,
            mapped_records=curated_records_by_entry.get(model["context_id"], set()),
            entry_genes=sweep_cache[key],
        )

    # Entry-wise pass: a record offered to two models of one entry, where one of
    # them names its allele and the other does not, is a mis-filing risk -- the
    # failure mode a previous candidate list hit four times. Say so on the
    # weaker row instead of dropping it.
    specific_owner: dict[tuple[str, str], set[str]] = defaultdict(set)
    for model in dismech_models:
        for candidate in candidates_by_model[model["id"]]["rows"]:
            if "ALLELE_TOKEN" in candidate["rules"]:
                specific_owner[(model["context_id"], candidate["record_id"])].add(model["id"])
    for model in dismech_models:
        for candidate in candidates_by_model[model["id"]]["rows"]:
            owners = specific_owner.get((model["context_id"], candidate["record_id"]), set())
            if owners and model["id"] not in owners:
                candidate["conflicts"].append("BETTER_MATCH_IN_ENTRY")
                candidate["conflict_labels"].append(CONFLICT_LABELS["BETTER_MATCH_IN_ENTRY"])

    rows: list[dict[str, Any]] = []
    no_candidate_counts: dict[str, int] = defaultdict(int)
    for model in dismech_models:
        context = context_by_id.get(model["context_id"]) or {}
        result = candidates_by_model[model["id"]]
        curated = curated_by_model.get(model["id"], set())
        if not result["rows"]:
            reason = result.get("reason")
            if reason:
                no_candidate_counts[reason] += 1
            if not curated and reason and reason != "SPECIES_HAS_NO_MOD":
                rows.append(
                    {
                        **_no_candidate_row(model, context, reason),
                    }
                )
            continue
        for candidate in result["rows"]:
            record = candidate["record_id"]
            pull_requests = pending_by_key.get((model["context_id"], record), [])
            if record in curated:
                status = "CONFIRMED"
            elif pull_requests:
                status = "PENDING_PR"
            else:
                status = "PROPOSED"
            row = _candidate_row(
                model,
                context,
                candidate,
                status=status,
                pull_requests=pull_requests,
                candidate_count=result["total"],
            )
            if result.get("truncated"):
                row["note"] = f"{result['truncated']} further candidate(s) not shown"
            rows.append(row)
            if "SAME_PAPER" in candidate["rules"] and "DISEASE_UNRELATED" in candidate["conflicts"]:
                rows.append(_disagreement_row(row))

    rows.extend(_grounding_rows(dismech_models, context_by_id, kg))
    rows.extend(
        _kg_model_rows(
            diseases,
            kg_by_id,
            context_by_id,
            curated_records_by_entry,
            pending_records_by_entry,
            candidates_by_model,
            dismech_models,
        )
    )

    rows.sort(
        key=lambda row: (
            KIND_ORDER.index(row["kind"]),
            STATUS_ORDER.get(row["status"], 3),
            TIER_ORDER.get(row.get("tier") or "", 5),
            len(row.get("conflicts") or []),
            row.get("candidates_for_this_model") or 99,
            str(row.get("dismech_entry") or ""),
            str(row.get("record_id") or ""),
        )
    )
    for position, row in enumerate(rows, start=1):
        row["rank"] = position
        row["id"] = f"work:{position:05d}"
        row["kind_label"] = KIND_LABELS[row["kind"]]
        row["status_label"] = STATUS_LABELS[row["status"]]

    pending_by_model = _pending_by_model(dismech_models, pending)
    metrics = measure_rules(
        dismech_models, candidates_by_model, curated_by_model, pending_by_model
    )
    metrics["no_candidate_counts"] = dict(sorted(no_candidate_counts.items()))
    metrics["no_candidate_labels"] = {
        reason: NO_CANDIDATE_REASONS[reason] for reason in sorted(no_candidate_counts)
    }
    return {"rows": rows, "metrics": metrics}


def _pending_by_model(dismech_models, pending) -> dict[str, set[str]]:
    """Resolve each open pull request's link to the DisMech model it is for.

    A pull request names the model by its `genotype` text or its `name`; both
    are matched, and a link that resolves to no single model in the entry is
    left out of the measurement rather than guessed at.
    """
    by_entry: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for model in dismech_models:
        by_entry[model["context_id"]].append(model)
    resolved: dict[str, set[str]] = defaultdict(set)
    for item in pending.get("mappings") or []:
        candidates = [
            model
            for model in by_entry.get(str(item["dismech_entry"]), [])
            if (item.get("model_genotype") and (model.get("genotype") or {}).get("label") == item["model_genotype"])
            or (item.get("model_name") and model.get("name") == item["model_name"])
        ]
        if len(candidates) == 1:
            resolved[candidates[0]["id"]].add(str(item["record_id"]))
    return dict(resolved)


def _no_candidate_row(model, context, reason) -> dict[str, Any]:
    return {
        "kind": "CONFIRM_MODEL_MAPPING",
        "status": "PROPOSED",
        "pull_requests": [],
        "tier": None,
        "tier_label": None,
        "dismech_entry": context.get("id"),
        "dismech_entry_name": context.get("name"),
        "dismech_entry_url": context.get("page_url"),
        "dismech_model": model["name"],
        "dismech_model_id": model["id"],
        "dismech_model_url": model["source_record_url"],
        "species": (model.get("species") or {}).get("label") or model.get("species_as_curated"),
        "genotype_text": (model.get("genotype") or {}).get("label"),
        "model_genes": [],
        "human_genes": [],
        "model_publications": model.get("publications") or [],
        "record_id": None,
        "record_url": None,
        "record_source": None,
        "record_label": None,
        "record_background": None,
        "record_alleles": [],
        "record_genes": [],
        "record_diseases": [],
        "record_disease_ids": [],
        "record_publications": [],
        "shared_publications": [],
        "rules": [],
        "rule_labels": [],
        "conflicts": [],
        "conflict_labels": [],
        "candidates_for_this_model": 0,
        "note": NO_CANDIDATE_REASONS[reason],
        "no_candidate_reason": reason,
    }


def _disagreement_row(row: dict[str, Any]) -> dict[str, Any]:
    """The same paper curated to two diseases with no MONDO path between them."""
    return {
        **row,
        "kind": "REVIEW_DISEASE_DISAGREEMENT",
        "note": (
            f"{row['record_source']} curates {', '.join(row['record_diseases']) or 'another disease'} "
            f"from the same publication; DisMech curates it under {row['dismech_entry_name']}."
        ),
    }


def _grounding_rows(dismech_models, context_by_id, kg) -> list[dict[str, Any]]:
    """Models in a MOD species whose gene is unbound or bound to the human gene."""
    rows: list[dict[str, Any]] = []
    for model in dismech_models:
        taxon = (model.get("species") or {}).get("id")
        if taxon not in MOD_BY_TAXON:
            continue
        components = model.get("genetic_components") or []
        curated_model_genes = [
            component
            for component in components
            if (component.get("model_gene") or {}).get("id")
            and component.get("model_gene_basis") == "CURATED"
        ]
        if curated_model_genes:
            continue
        suggestions = [
            {
                "id": (component.get("model_gene") or {}).get("id"),
                "symbol": (component.get("model_gene") or {}).get("symbol"),
                "human": (component.get("human_gene") or {}).get("symbol"),
            }
            for component in components
            if (component.get("model_gene") or {}).get("id")
        ]
        human_genes = [
            (component.get("human_gene") or {}).get("symbol")
            for component in components
            if (component.get("human_gene") or {}).get("symbol")
        ]
        context = context_by_id.get(model["context_id"]) or {}
        reason = (
            "Model gene is bound to the human gene only"
            if human_genes
            else "Model names no gene"
        )
        rows.append(
            {
                "kind": "GROUND_MODEL_GENE",
                "status": "PROPOSED",
                "pull_requests": [],
                "tier": None,
                "tier_label": None,
                "dismech_entry": context.get("id"),
                "dismech_entry_name": context.get("name"),
                "dismech_entry_url": context.get("page_url"),
                "dismech_model": model["name"],
                "dismech_model_id": model["id"],
                "dismech_model_url": model["source_record_url"],
                "species": (model.get("species") or {}).get("label"),
                "genotype_text": (model.get("genotype") or {}).get("label"),
                "model_genes": [s["symbol"] for s in suggestions if s["symbol"]],
                "human_genes": human_genes,
                "model_publications": model.get("publications") or [],
                "record_id": suggestions[0]["id"] if suggestions else None,
                "record_url": f"{MONARCH_ENTITY}/{suggestions[0]['id']}" if suggestions else None,
                "record_source": MOD_BY_TAXON[taxon],
                "record_label": suggestions[0]["symbol"] if suggestions else None,
                "record_background": None,
                "record_alleles": [],
                "record_genes": [s["symbol"] for s in suggestions if s["symbol"]],
                "record_diseases": [],
                "record_disease_ids": [],
                "record_publications": [],
                "shared_publications": [],
                "rules": ["ORTHOLOG_FROM_KG"] if suggestions else [],
                "rule_labels": (
                    [GROUNDING_RULE_LABELS["ORTHOLOG_FROM_KG"]] if suggestions else []
                ),
                "conflicts": [],
                "conflict_labels": [],
                "candidates_for_this_model": len(suggestions),
                "note": reason
                + (
                    "; the KG offers the ortholog above, which a curator must confirm"
                    if suggestions
                    else "; no ortholog is derivable, so the gene has to be read from the paper"
                ),
            }
        )
    return rows


def _kg_model_rows(
    diseases,
    kg_by_id,
    context_by_id,
    curated_records_by_entry,
    pending_records_by_entry,
    candidates_by_model,
    dismech_models,
) -> list[dict[str, Any]]:
    """MOD records of a DisMech entry's own disease that no DisMech model covers."""
    proposed_by_entry: dict[str, set[str]] = defaultdict(set)
    for model in dismech_models:
        for candidate in candidates_by_model[model["id"]]["rows"]:
            proposed_by_entry[model["context_id"]].add(candidate["record_id"])

    rows: list[dict[str, Any]] = []
    for row in diseases:
        entry = row.get("dismech_entry")
        if not entry or not row.get("kg_exact_model_ids"):
            continue
        context = context_by_id.get(entry) or {}
        known = (
            curated_records_by_entry.get(entry, set())
            | pending_records_by_entry.get(entry, set())
            | proposed_by_entry.get(entry, set())
        )
        for record_id in row["kg_exact_model_ids"]:
            if record_id in known:
                continue
            record = kg_by_id.get(record_id) or {}
            associations = record.get("disease_associations") or []
            rows.append(
                {
                    "kind": "CURATE_KG_MODEL",
                    "status": "PROPOSED",
                    "pull_requests": [],
                    "tier": None,
                    "tier_label": None,
                    "dismech_entry": entry,
                    "dismech_entry_name": row["name"],
                    "dismech_entry_url": row.get("dismech_page_url"),
                    "dismech_model": None,
                    "dismech_model_id": None,
                    "dismech_model_url": None,
                    "species": (record.get("species") or {}).get("label"),
                    "genotype_text": None,
                    "model_genes": [],
                    "human_genes": [],
                    "model_publications": [],
                    "record_id": record_id,
                    "record_url": record.get("source_record_url"),
                    "record_source": record.get("source"),
                    "record_label": record.get("name"),
                    "record_background": record.get("strain_background"),
                    "record_alleles": [
                        allele["label"]
                        for component in record.get("genetic_components") or []
                        for allele in component.get("alleles") or []
                    ],
                    "record_genes": [
                        (component.get("model_gene") or {}).get("symbol")
                        for component in record.get("genetic_components") or []
                        if (component.get("model_gene") or {}).get("symbol")
                    ],
                    "record_diseases": [a["disease"]["label"] for a in associations],
                    "record_disease_ids": [a["disease"]["id"] for a in associations],
                    "record_publications": record.get("publications") or [],
                    "shared_publications": [],
                    "rules": ["MODELS_SAME_DISEASE"],
                    "rule_labels": [RULE_LABELS["MODELS_SAME_DISEASE"]],
                    "conflicts": [],
                    "conflict_labels": [],
                    "candidates_for_this_model": len(row["kg_exact_model_ids"]),
                    "note": (
                        "No DisMech model of this entry corresponds to this record. The lead is to "
                        "curate the model from its publication; the KG row is not the evidence."
                    ),
                }
            )
    return rows


def measure_rules(dismech_models, candidates_by_model, curated_by_model, pending_by_model):
    """How the candidate rules score against the links DisMech has already curated.

    Recall is the share of curated links the rules offer for the right model.
    `offered_confirmed_share` is not precision in the usual sense: a candidate
    that is not a curated link is unverified, not wrong, because most of the
    models it is offered for have never been curated. The mis-filing count is
    the measure that matters next to it -- a record offered under a model of the
    entry that another model of the same entry actually maps.
    """
    by_id = {model["id"]: model for model in dismech_models}
    owner_by_entry_record: dict[tuple[str, str], str] = {}
    truth: dict[str, set[str]] = {
        model_id: set(records) for model_id, records in curated_by_model.items()
    }
    merged_only = {model_id: set(records) for model_id, records in truth.items()}
    for model_id, records in pending_by_model.items():
        truth.setdefault(model_id, set()).update(records)
    for model_id, records in truth.items():
        for record in records:
            owner_by_entry_record[(by_id[model_id]["context_id"], record)] = model_id

    hits = misses = offered = misfiled = flagged = 0
    tiers: dict[str, int] = defaultdict(int)
    missed_examples: list[dict[str, str]] = []
    for model_id, records in truth.items():
        result = candidates_by_model.get(model_id) or {"rows": []}
        offered_ids = {row["record_id"] for row in result["rows"]}
        offered += len(offered_ids)
        for record in records:
            matched = [row for row in result["rows"] if row["record_id"] == record]
            if matched:
                hits += 1
                tiers[matched[0]["tier"]] += 1
            else:
                misses += 1
                if len(missed_examples) < 25:
                    missed_examples.append(
                        {
                            "dismech_model_id": model_id,
                            "record_id": record,
                            "candidates_offered": len(offered_ids),
                        }
                    )
    for model_id, result in candidates_by_model.items():
        entry = by_id[model_id]["context_id"]
        for row in result["rows"]:
            owner = owner_by_entry_record.get((entry, row["record_id"]))
            if owner and owner != model_id:
                misfiled += 1
                if "BETTER_MATCH_IN_ENTRY" in row["conflicts"]:
                    flagged += 1
    merged_hits = merged_total = 0
    for model_id, records in merged_only.items():
        result = candidates_by_model.get(model_id) or {"rows": []}
        offered_ids = {row["record_id"] for row in result["rows"]}
        for record in records:
            merged_total += 1
            merged_hits += record in offered_ids
    total = hits + misses
    return {
        "curated_links": total,
        "curated_links_on_dismech_main": merged_total,
        "curated_links_in_open_pull_requests": total - merged_total,
        "recall_on_dismech_main": (
            round(merged_hits / merged_total, 4) if merged_total else None
        ),
        "curated_models": len(truth),
        "recall_hits": hits,
        "recall": round(hits / total, 4) if total else None,
        "recall_by_tier": dict(sorted(tiers.items())),
        "offered_rows_for_curated_models": offered,
        "offered_confirmed_share": round(hits / offered, 4) if offered else None,
        "misfiled_rows": misfiled,
        "misfiled_rows_flagged": flagged,
        "missed_examples": missed_examples,
    }
