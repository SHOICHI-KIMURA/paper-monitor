from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from scripts import rhinology as rh
from scripts import rhinology_notes as notes


def paper(number, abstract="Abstract"):
    return dict(pmid=str(number), title=f"Rhinitis study {number}", abstract=abstract,
                journal="Journal", pub_date="2026-12-25")


ONE = "鼻炎の小児で鼻閉と睡眠の質の関係を調べた。"
TWO = "鼻炎と嗅覚の関係を取り上げた。"


@patch.dict("os.environ", {"GEMINI_API_KEY": "mock-key"})
class BriefNoteTests(unittest.TestCase):
    @patch("scripts.rhinology_notes.requests.post")
    def test_uses_pmid_not_order_and_skips_featured(self, post):
        records = [paper(10), paper(20, ""), paper(30)]
        records[2]["classification"] = {"japanese_summary_3lines": ["Already featured"]}
        body = {"items": [{"pmid": "20", "note": TWO}, {"pmid": "10", "note": ONE}]}
        post.return_value.json.return_value = {"candidates": [
            {"content": {"parts": [{"text": json.dumps(body)}]}}
        ]}
        notes.add_notes(records)
        post.assert_called_once()
        payload = post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
        self.assertEqual([p["pmid"] for p in json.loads(payload)], ["10", "20"])
        self.assertEqual(records[0]["brief_ja"], ONE)
        self.assertFalse(records[0]["title_only"])
        self.assertEqual(records[1]["brief_ja"], TWO)
        self.assertTrue(records[1]["title_only"])
        self.assertNotIn("brief_ja", records[2])

    def test_rejects_unmatched_duplicated_and_invalid_notes(self):
        rows = [{"pmid": str(i), "note": t} for i, t in
                [(1, ONE), (1, TWO), (2, "english text"), (3, TWO),
                 (4, "<script>" + ONE), (5, ONE), (6, None)]]
        result = notes._validated({"items": rows}, {"1", "2", "3", "4", "6"})
        self.assertEqual(result, {"3": TWO})

    @patch("scripts.rhinology_notes._generate")
    def test_retries_missing_id_only_and_leaves_existing_intact(self, generate):
        records = [paper(1), paper(2), paper(3)]
        records[2]["brief_ja"] = "existing"
        generate.side_effect = [{"1": ONE}, {"2": TWO}]
        notes.add_notes(records)
        self.assertEqual([p["pmid"] for p in generate.call_args.args[0]], ["2"])
        self.assertEqual([p["brief_ja"] for p in records], [ONE, TWO, "existing"])

    @patch("scripts.rhinology_notes._generate")
    def test_sixty_two_papers_in_six_requests(self, generate):
        records = [paper(i) for i in range(62)]
        generate.side_effect = lambda group, *_: {p["pmid"]: ONE for p in group}
        notes.add_notes(records)
        self.assertEqual(generate.call_count, 6)
        self.assertTrue(all(p["brief_ja"] == ONE for p in records))

    @patch("scripts.rhinology_notes.time.sleep")
    @patch("scripts.rhinology_notes._generate", side_effect=requests.Timeout())
    def test_failure_does_not_remove_links(self, _generate, _sleep):
        with tempfile.TemporaryDirectory() as root, patch(
            "scripts.rhinology.fetch_records", return_value=([paper(3, "")], 1)
        ):
            result = rh.publish_rhinology([], Path("digest_2026-12-27.html"), "https://example.test/index.html", root)
            rendered = (Path(root) / "rhinology_2026-12-27.html").read_text()
            self.assertEqual(result[1:], (1, 1))
            self.assertIn("pubmed.ncbi.nlm.nih.gov/3/", rendered)
            self.assertIn("日本語解説を取得できませんでした", rendered)

    @patch("scripts.rhinology_notes._generate", return_value={"5": TWO})
    def test_grouped_paper_displays_brief_title_only_annotation_and_link(self, _generate):
        with tempfile.TemporaryDirectory() as root, patch(
            "scripts.rhinology.fetch_records", return_value=([paper(5, "")], 1)
        ):
            rh.publish_rhinology([], Path("digest_2026-12-27.html"), "https://example.test/index.html", root)
            rendered = (Path(root) / "rhinology_2026-12-27.html").read_text()
            self.assertIn("表題から", rendered)
            self.assertIn(TWO, rendered)
            self.assertIn("pubmed.ncbi.nlm.nih.gov/5/", rendered)
            self.assertNotIn("日本語解説を取得できませんでした", rendered)
