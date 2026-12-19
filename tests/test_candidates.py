import unittest
from collections import defaultdict

from animal_models_browser.candidates import (
    CandidateIndex,
    _tokens,
    _zygosity_from_label,
    entry_sweep_genes,
    model_candidates,
)
from animal_models_browser.worklist import build_worklist, worklist_tsv, TSV_COLUMNS


class FakeKG:
    """Two mouse genotypes of one gene, one annotated to a disease and one not.

    `MGI:1` is the homozygote MGI annotated; `MGI:2` is the heterozygous
    sibling with no disease annotation, reachable only through its allele's
    publication -- the case a genotype-level publication join cannot see.
    """

    disease_labels = {"MONDO:1": "Disease one", "MONDO:2": "Disease two"}
    disease_areas: dict[str, str] = {}

    def __init__(self):
        self.genotypes = {
            "MGI:1": {
                "id": "MGI:1",
                "name": "Coch<sup>tm1Mrtn</sup>/Coch<sup>tm1Mrtn</sup>  [background:] involves: 129S1",
                "in_taxon": "NCBITaxon:10090",
                "in_taxon_label": "Mus musculus",
            },
            "MGI:2": {
                "id": "MGI:2",
                "name": "Coch<sup>tm1Mrtn</sup>/Coch<sup>+</sup>",
                "in_taxon": "NCBITaxon:10090",
                "in_taxon_label": "Mus musculus",
            },
            "ZFIN:ZDB-FISH-1": {
                "id": "ZFIN:ZDB-FISH-1",
                "name": "coch<sup>x1</sup> (AB)",
                "in_taxon": "NCBITaxon:7955",
                "in_taxon_label": "Danio rerio",
            },
        }
        self.genes = {
            "MGI:gene": {"id": "MGI:gene", "symbol": "Coch", "in_taxon": "NCBITaxon:10090"},
            "HGNC:1": {"id": "HGNC:1", "symbol": "COCH", "in_taxon": "NCBITaxon:9606"},
        }
        self.model_of = [
            {
                "genotype": "MGI:1",
                "disease": "MONDO:1",
                "original_disease": "",
                "source": "infores:mgi",
                "publications": "PMID:1",
                "evidence_codes": "",
                "negated": "False",
            }
        ]
        self.variants_by_genotype = {
            "MGI:1": [{"variant": "MGI:allele", "variant_label": "Coch<sup>tm1Mrtn</sup>"}],
            "MGI:2": [{"variant": "MGI:allele", "variant_label": "Coch<sup>tm1Mrtn</sup>"}],
        }
        self.genes_by_variant = {"MGI:allele": ["MGI:gene"]}
        self.direct_genes_by_genotype: dict[str, list[str]] = {}
        self.publications_by_genotype = defaultdict(set, {"MGI:1": {"PMID:1"}})
        self.genotypes_by_publication = defaultdict(set, {"PMID:1": {"MGI:1"}})
        self.publications_by_allele = defaultdict(set, {"MGI:allele": {"PMID:1"}})
        self.alleles_by_publication = defaultdict(set, {"PMID:1": {"MGI:allele"}})
        self.genotypes_by_allele = defaultdict(set, {"MGI:allele": {"MGI:1", "MGI:2"}})
        self.genotypes_by_gene = defaultdict(set, {"MGI:gene": {"MGI:1", "MGI:2"}})
        self.ancestors = defaultdict(set)
        self.descendants = defaultdict(set)
        self.descendant_counts: dict[str, int] = {}

    def gene(self, identifier):
        node = self.genes.get(identifier) or {}
        taxon = node.get("in_taxon")
        return {
            "id": identifier,
            "symbol": node.get("symbol") or identifier,
            "taxon": {"id": taxon, "label": None} if taxon else None,
            "url": None,
        }

    def correspondences(self, *, model_gene=None, human_gene=None):
        if human_gene == "HGNC:1":
            return [
                {
                    "human_gene": "HGNC:1",
                    "model_gene": "MGI:gene",
                    "correspondence": {"relation": "ORTHOLOGOUS", "basis": "DERIVED", "support": []},
                }
            ]
        return []


def dismech_model(**overrides):
    record = {
        "id": "dismech:kb/disorders/Entry.yaml:Coch knock-in mouse",
        "name": "Coch knock-in mouse",
        "source": "DISMECH",
        "species": {"id": "NCBITaxon:10090", "label": "Mus musculus"},
        "species_as_curated": "Mouse",
        "genotype": {"id": None, "label": "Coch G88E/G88E and Coch G88E/+ (tm1Mrtn)"},
        "genetic_components": [],
        "publications": ["PMID:1"],
        "disease_associations": [{"disease": {"id": "MONDO:1", "label": "Disease one"}}],
        "modeled_mechanisms": [],
        "model_mappings": [],
        "context_id": "disorder:Entry",
        "source_record_url": "https://dismech.monarchinitiative.org/pages/disorders/Entry.html",
    }
    record.update(overrides)
    return record


class TokenTests(unittest.TestCase):
    def test_tokens_from_both_genotype_conventions(self):
        self.assertIn("tm1Mrtn", _tokens("Coch<tm1Mrtn>/Coch<+>"))
        self.assertIn("pwe", _tokens("Npr2(pwe/pwe) 4-bp deletion"))
        self.assertIn("Tg(Nes-cre)1Kln", _tokens("Tg(Nes-cre)1Kln driver"))
        self.assertIn("em1Goz", _tokens("Adnp em1Goz heterozygote"))

    def test_zygosity_read_from_a_label(self):
        self.assertEqual(_zygosity_from_label("Coch<tm1Mrtn>/Coch<tm1Mrtn>"), "HOMOZYGOUS")
        self.assertEqual(_zygosity_from_label("Coch<tm1Mrtn>/Coch<+>"), "HETEROZYGOUS")
        self.assertEqual(_zygosity_from_label("Arx<tm1Gldn>/Y"), "HEMIZYGOUS")
        self.assertIsNone(_zygosity_from_label("Tg(SOD1*G93A)1Gur/0"))


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.kg = FakeKG()
        self.index = CandidateIndex(self.kg)

    def test_allele_publication_route_reaches_an_unannotated_sibling(self):
        model = dismech_model(
            genetic_components=[
                {
                    "model_gene": {"id": "MGI:gene", "symbol": "Coch"},
                    "model_gene_basis": "CURATED",
                    "human_gene": None,
                    "human_gene_basis": "NOT_REPORTED",
                    "alleles": [],
                }
            ]
        )
        result = model_candidates(model, self.index, mapped_records=set())
        offered = {row["record_id"]: row for row in result["rows"]}
        self.assertEqual(set(offered), {"MGI:1", "MGI:2"})
        self.assertIn("SAME_PAPER", offered["MGI:1"]["rules"])
        # The sibling has no annotation of its own, so only its allele's paper reaches it.
        self.assertIn("SAME_PAPER_VIA_ALLELE", offered["MGI:2"]["rules"])
        self.assertIn("NO_DISEASE_ASSERTION", offered["MGI:2"]["conflicts"])
        self.assertEqual(offered["MGI:1"]["tier"], "A")

    def test_a_record_of_another_species_is_never_offered(self):
        model = dismech_model(publications=["PMID:1"])
        result = model_candidates(model, self.index, mapped_records=set())
        self.assertNotIn("ZFIN:ZDB-FISH-1", {row["record_id"] for row in result["rows"]})

    def test_species_without_a_member_database_gets_a_reason_not_a_guess(self):
        model = dismech_model(species={"id": "NCBITaxon:9615", "label": "Canis lupus familiaris"})
        result = model_candidates(model, self.index, mapped_records=set())
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["reason"], "SPECIES_HAS_NO_MOD")

    def test_entry_causal_genes_seed_the_sweep_for_a_model_with_no_gene(self):
        context = {"id": "disorder:Entry", "causal_genes": ["HGNC:1"]}
        genes = entry_sweep_genes(context, "NCBITaxon:10090", self.kg)
        self.assertEqual(genes, {"MGI:gene"})
        model = dismech_model(publications=[])
        result = model_candidates(model, self.index, mapped_records=set(), entry_genes=genes)
        offered = {row["record_id"]: row for row in result["rows"]}
        self.assertIn("MGI:1", offered)
        self.assertIn("ENTRY_GENE", offered["MGI:1"]["rules"])
        self.assertIn("NO_SHARED_PUBLICATION", offered["MGI:1"]["conflicts"])

    def test_zygosity_disagreement_is_reported_not_dropped(self):
        model = dismech_model(
            genotype={"id": None, "label": "Coch tm1Mrtn homozygous knock-in"},
            genetic_components=[
                {
                    "model_gene": {"id": "MGI:gene", "symbol": "Coch"},
                    "model_gene_basis": "CURATED",
                    "human_gene": None,
                    "human_gene_basis": "NOT_REPORTED",
                    "alleles": [],
                }
            ],
        )
        result = model_candidates(model, self.index, mapped_records=set())
        heterozygote = next(row for row in result["rows"] if row["record_id"] == "MGI:2")
        self.assertIn("ZYGOSITY_DISAGREES", heterozygote["conflicts"])


class WorklistTests(unittest.TestCase):
    def setUp(self):
        self.kg = FakeKG()
        self.component = {
            "model_gene": {"id": "MGI:gene", "symbol": "Coch"},
            "model_gene_basis": "CURATED",
            "human_gene": None,
            "human_gene_basis": "NOT_REPORTED",
            "alleles": [],
        }
        self.context = {
            "id": "disorder:Entry",
            "name": "Entry",
            "kind": "Disorder",
            "page_url": "https://dismech.monarchinitiative.org/pages/disorders/Entry.html",
            "mondo": "MONDO:1",
            "causal_genes": ["HGNC:1"],
        }

    def _build(self, models, pending=None, diseases=None):
        return build_worklist(
            models,
            [],
            [self.context],
            diseases or [],
            self.kg,
            pending or {"mappings": []},
        )

    def test_a_curated_link_is_confirmed_and_a_pull_request_link_is_pending(self):
        curated = dismech_model(
            genetic_components=[self.component],
            model_mappings=[{"record_id": "MGI:1", "record_label": "Coch<tm1Mrtn>/Coch<tm1Mrtn>"}],
        )
        pending = {
            "mappings": [
                {
                    "dismech_entry": "disorder:Entry",
                    "record_id": "MGI:2",
                    "pull_request": 21961,
                    "model_genotype": curated["genotype"]["label"],
                }
            ],
            "pull_requests": [{"number": 21961}],
        }
        result = self._build([curated], pending)
        statuses = {
            row["record_id"]: (row["status"], row["pull_requests"])
            for row in result["rows"]
            if row["kind"] == "CONFIRM_MODEL_MAPPING"
        }
        self.assertEqual(statuses["MGI:1"][0], "CONFIRMED")
        self.assertEqual(statuses["MGI:2"], ("PENDING_PR", ["#21961"]))

    def test_an_unbound_model_gene_asks_for_grounding(self):
        unbound = dismech_model(
            genetic_components=[
                {
                    "model_gene": {"id": "MGI:gene", "symbol": "Coch"},
                    "model_gene_basis": "DERIVED",
                    "human_gene": {"id": "HGNC:1", "symbol": "COCH"},
                    "human_gene_basis": "CURATED",
                    "alleles": [],
                }
            ]
        )
        result = self._build([unbound])
        grounding = [row for row in result["rows"] if row["kind"] == "GROUND_MODEL_GENE"]
        self.assertEqual(len(grounding), 1)
        self.assertEqual(grounding[0]["record_id"], "MGI:gene")
        self.assertIn("bound to the human gene", grounding[0]["note"])

    def test_measurement_counts_the_links_dismech_already_carries(self):
        curated = dismech_model(
            genetic_components=[self.component],
            model_mappings=[{"record_id": "MGI:1", "record_label": "Coch<tm1Mrtn>/Coch<tm1Mrtn>"}],
        )
        metrics = self._build([curated])["metrics"]
        self.assertEqual(metrics["curated_links"], 1)
        self.assertEqual(metrics["recall"], 1.0)

    def test_tsv_header_and_row_count_match_the_rows(self):
        result = self._build([dismech_model(genetic_components=[self.component])])
        text = worklist_tsv(result["rows"])
        # Only the final newline is dropped: a row whose last column is empty
        # ends in a tab, which `strip()` would eat along with it.
        lines = text.rstrip("\n").split("\n")
        self.assertEqual(lines[0].split("\t"), list(TSV_COLUMNS))
        self.assertEqual(len(lines) - 1, len(result["rows"]))
        self.assertTrue(all(len(line.split("\t")) == len(TSV_COLUMNS) for line in lines))


if __name__ == "__main__":
    unittest.main()
