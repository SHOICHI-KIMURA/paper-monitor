from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from scripts.line_messaging import notify_line
from scripts.rhinology import is_rhinology, publish_rhinology

BASE = "https://example.test/paper-monitor/"
GENERAL = BASE + "index.html"
WEEK = "2026-12-27"
PAGE = Path(f"digest_{WEEK}.html")
NOSE = BASE + "rhinology.html?week=" + WEEK


def record(title, rec="要約保存", **classification):
    return {
        "title": title, "journal": "Journal", "pub_date": WEEK,
        "url": "https://doi.org/10.1002/" + title.split()[0],
        "classification": {"recommendation": rec, **classification},
    }


class SelectionTests(unittest.TestCase):
    def test_includes_nasal_conditions_even_if_classified_elsewhere(self):
        for title in [
            "Biologics for Chronic Rhinosinusitis With Nasal Polyps.",
            "Do Local Steroid Delivery Devices Improve Outcomes After Endoscopic Sinus Surgery?",
            "CRSwNP", "CRSsNP", "Allergic rhinitis", "Nonallergic Rhinitis",
            "Postviral olfactory dysfunction", "Smell loss after COVID-19",
            "Sinonasal papilloma", "Septoplasty for obstruction", "Epistaxis",
            "Fungal sinusitis", "Maxillary Sinus Tumors", "Nasal microbiome",
        ]:
            with self.subTest(title=title):
                self.assertTrue(is_rhinology(record(title, category="other")))

    def test_excludes_incidental_mentions_and_ambiguous_terms(self):
        for title in [
            "COVID-19 and Sudden Sensorineural Hearing Loss.",
            "Decision Making in Adult Acute Supraglottitis.",
            "Preauricular Cysts and Sinuses", "Cerebral venous sinus thrombosis",
            "ESS scores in sleep apnea", "Intranasal naloxone for overdose",
            "Rhinovirus in asthma", "Nasopharyngeal carcinoma", "High-flow nasal cannula",
        ]:
            with self.subTest(title=title):
                self.assertFalse(is_rhinology(record(
                    title, category="airway", japanese_summary_3lines=["鼻炎も併存", "気道の研究"],
                    why_important_for_ent=["鼻副鼻腔疾患とも関連する"],
                )))

    def test_uses_existing_category_or_repeated_summary_evidence(self):
        self.assertTrue(is_rhinology(record("Outcomes", category="rhinology")))
        self.assertTrue(is_rhinology(record(
            "Outcomes", japanese_summary_3lines=["鼻中隔の研究", "術後の鼻閉を評価した"],
        )))


class PublishingTests(unittest.TestCase):
    @patch("scripts.rhinology.fetch_records", return_value=([], 0))
    def test_renders_only_selected_papers_and_keeps_general_index(self, _fetch):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp)
            (docs / "index.html").write_text("unchanged")
            papers = [
                record("Nasal polyps", japanese_summary_3lines=["A < B", "比較", "結果"]),
                record("Hearing loss", "必読"),
                record("Sinusitis & treatment", "必読", why_important_for_ent=["注目点"]),
            ]
            self.assertEqual(publish_rhinology(papers, PAGE, GENERAL, docs), (NOSE, 2, 0))
            self.assertEqual((docs / "index.html").read_text(), "unchanged")
            name = f"rhinology_{WEEK}.html"
            self.assertIn(name, (docs / "rhinology.html").read_text())
            page = (docs / name).read_text()
            self.assertNotIn("Hearing loss", page)
            self.assertLess(page.index("Sinusitis &amp; treatment"), page.index("Nasal polyps"))
            self.assertIn("A &lt; B", page)
            self.assertIn("注目点", page)
            self.assertIn(f'href="{PAGE.name}"', page)
            self.assertEqual(page.count("<article "), 2)

    @patch("scripts.rhinology.fetch_records", return_value=([], 0))
    def test_no_matches_replaces_last_week_without_losing_archive(self, _fetch):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp)
            publish_rhinology([record("Nasal surgery")], PAGE, GENERAL, docs)
            following = Path("digest_2027-01-03.html")
            _, count, _ = publish_rhinology([record("Hearing loss")], following, GENERAL, docs)
            self.assertEqual(count, 0)
            page = (docs / "rhinology_2027-01-03.html").read_text()
            self.assertIn("該当する論文はありません", page)
            self.assertNotIn("Nasal surgery", page)
            self.assertIn("rhinology_2026-12-27.html", page)
            self.assertIn("rhinology_2027-01-03.html", (docs / "rhinology.html").read_text())

    @patch.dict(os.environ, {"LINE_CHANNEL_TOKEN": "test"})
    @patch("scripts.line_messaging.requests.post")
    def test_single_message_with_two_links_and_general_top_three(self, post):
        papers = [record(t, "必読") for t in ("Hearing", "Sinusitis", "Airway", "Other")]
        notify_line(GENERAL, papers, rhinology=(NOSE, 1, 1))
        post.assert_called_once()
        messages = post.call_args.kwargs["json"]["messages"]
        self.assertEqual(len(messages), 1)
        text = messages[0]["text"]
        self.assertIn("今週のPaper Digest\n" + GENERAL, text)
        self.assertIn("鼻・副鼻腔だけ読む（1本・独自検索で1本追加）\n" + NOSE, text)
        self.assertIn("全領域の必読論文\n- Hearing\n- Sinusitis\n- Airway", text)
        self.assertNotIn("Other", text)

    def test_nose_failure_still_sends_general_digest(self):
        with (
            patch("main._load_yaml", return_value={}),
            patch("main.load_journals", return_value=[]),
            patch("main.fetch_pubmed", return_value=[]),
            patch("main.render_digest", return_value=PAGE),
            patch("main.publish_digest", return_value=GENERAL),
            patch("main.publish_rhinology", side_effect=OSError("test")),
            patch("main.notify_line") as notify,
            self.assertLogs("paper-monitor", level="ERROR"),
        ):
            main.main()
            notify.assert_called_once_with(GENERAL, [], rhinology=None)
