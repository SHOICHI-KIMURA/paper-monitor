from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from scripts import rhinology as rh
from scripts import rhinology_search as search

PAGE = Path("digest_2026-12-27.html")
GENERAL = "https://example.test/digest/index.html"


def paper(pmid, title="Chronic rhinosinusitis", **extra):
    return dict(pmid=str(pmid), title=title, journal="Outside the ENT list",
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", **extra)


@patch.dict("os.environ", {"GEMINI_API_KEY": ""})
class SearchTests(unittest.TestCase):
    def test_dedicated_query_separate_from_journal_limits_and_publication_dates(self):
        query = search.build_query(search.load_config(), date(2027, 1, 3))
        self.assertIn("2026/12/25[crdt] : 2027/01/03[crdt]", query)
        self.assertNotIn("Date - Publication", query)
        self.assertIn('"parosmia"[tiab]', query)
        self.assertIn('OR "Am J Rhinol Allergy"[jour]', query)
        self.assertNotIn("JAMA", query)

    @patch("scripts.rhinology_search._request")
    def test_fetch_reads_actual_xml_fields_and_electronic_date(self, request):
        request.side_effect = [
            b'{"esearchresult":{"count":"1","idlist":["42"]}}',
            b"""<PubmedArticleSet><PubmedArticle><MedlineCitation>
            <PMID>42</PMID><Article><ArticleTitle>Outcomes in <i>sinusitis</i></ArticleTitle>
            <Journal><Title>Outside the ENT list</Title></Journal>
            <Abstract><AbstractText>Study.</AbstractText></Abstract>
            <PublicationTypeList><PublicationType>Clinical Trial</PublicationType></PublicationTypeList>
            <ArticleDate DateType="Electronic"><Year>2026</Year><Month>12</Month><Day>22</Day></ArticleDate>
            </Article></MedlineCitation></PubmedArticle></PubmedArticleSet>""",
        ]
        rows, total = search.fetch_records("test", 500)
        self.assertEqual((total, rows[0]["title"], rows[0]["pub_date"]), (1, "Outcomes in sinusitis", "2026-12-22"))
        self.assertEqual(rows[0]["publication_types"], ["Clinical Trial"])

    def test_supplement_even_on_empty_general_week(self):
        with tempfile.TemporaryDirectory() as tmp, patch(
            "scripts.rhinology.fetch_records", return_value=([paper(3, "Epistaxis")], 1)
        ) as fetch:
            result = rh.publish_rhinology([], PAGE, GENERAL, tmp)
            fetch.assert_called_once()
            self.assertEqual(result[1:], (1, 1))
            page = (Path(tmp) / "rhinology_2026-12-27.html").read_text()
            self.assertIn("独自検索で 1本追加", page)
            self.assertIn("pubmed.ncbi.nlm.nih.gov/3/", page)
            self.assertNotIn("該当する論文はありません", page)

    def test_merge_de_duplicates_before_summarizing(self):
        old = paper(1, doi="10.1/ABC")
        records = [paper(1), paper(9, doi="10.1/abc"), paper(2), paper(2), paper(3)]
        shared, extra = rh.combine([old], records, {"pmid:3"})
        self.assertEqual([p["pmid"] for p in shared], ["1"])
        self.assertEqual([p["pmid"] for p in extra], ["2"])
        self.assertNotIn("origin", old)

    def test_dismisses_nonclinical_olfaction_and_sampling_only(self):
        for title in ["Olfactory dysfunction in common carp", "MRSA nasal swab in sepsis",
                      "High-flow nasal cannula", "Letter about asthma", "Olfaction-inspired sensors"]:
            self.assertFalse(rh.relevant(paper(1, title, abstract="Rhinitis was a comorbidity.")))
        self.assertTrue(rh.relevant(paper(2, "Quality of life", abstract="Rhinitis. Rhinitis. Rhinitis.")))

    @patch("scripts.rhinology.classify_paper")
    def test_rank_and_summary_cap(self, classify):
        _, additions = rh.combine([], [
            paper(1, "Epistaxis", abstract="trial"),
            paper(2, "Septoplasty", abstract="trial", publication_types=["Randomized Controlled Trial"]),
        ], set())
        classify.return_value = {"japanese_summary_3lines": ["result"]}
        rh.summarize_new(additions, 1)
        self.assertEqual(classify.call_count, 1)
        self.assertEqual(classify.call_args.args[0]["pmid"], "2")
        self.assertNotIn("classification", additions[1])

    @patch("scripts.rhinology.classify_paper", side_effect=TimeoutError())
    def test_model_failure_retains_links_and_prevents_resurfacing(self, classify):
        rows = [paper(77, "Rhinitis", abstract="clinical trial")]
        with tempfile.TemporaryDirectory() as tmp, patch(
            "scripts.rhinology.fetch_records", return_value=(rows, 1)
        ):
            first = rh.publish_rhinology([], PAGE, GENERAL, tmp)
            self.assertEqual(first[1:], (1, 1))
            next_week = rh.publish_rhinology([], Path("digest_2027-01-03.html"), GENERAL, tmp)
            self.assertEqual(next_week[1:], (0, 0))
            classify.assert_called_once()

    @patch("scripts.rhinology.fetch_records", side_effect=TimeoutError())
    def test_query_failure_uses_full_edition_match_and_discloses_failure(self, _fetch):
        with tempfile.TemporaryDirectory() as tmp, self.assertLogs("scripts.rhinology", level="ERROR"):
            result = rh.publish_rhinology([paper(1)], PAGE, GENERAL, tmp)
            self.assertEqual(result[1:], (1, None))
            page = (Path(tmp) / "rhinology_2026-12-27.html").read_text()
            self.assertIn("独自検索を完了できず", page)
            self.assertIn("Chronic rhinosinusitis", page)
