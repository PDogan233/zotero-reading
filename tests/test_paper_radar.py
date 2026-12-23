import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bootstrap
import paper_radar as radar
from test_knowledge_base import Library, row, PAPER, OTHER
from test_reading_workflow import temporary_workspace

class PaperRadarTests(unittest.TestCase):
    def setUp(self):
        temp = temporary_workspace()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = Library()
        self.client.papers = [
            row(PAPER, itemType="journalArticle", title="Compensation for Optical Fiber Transmission with Learned Backpropagation",
                DOI="https://doi.org/10.1109/example", publicationTitle="J. Lightwave Technol."),
            row(OTHER, itemType="preprint", title="A preprint study", url="https://arxiv.org/abs/2601.12345v1"),
            row("ABCJ2345", itemType="note", title="Not a paper", publicationTitle="J. Lightwave Technol."),
        ]
        self.candidates = self.root / "candidates.json"
        self.profile = self.root / "profile.json"
        self.history = self.root / "history.json"
        self.profile.write_text(json.dumps({"exclude_venues":["Excluded journal"],
            "venue_aliases":{"J. Lightwave Technol.":"Journal of Lightwave Technology"}}))
        self.candidates.write_text(json.dumps([
            {"title":"Retitled work", "doi":"DOI:10.1109/EXAMPLE"},
            {"title":"New preprint title", "arxiv":"2601.12345v2"},
            {"title":"Compensation for Optical Fiber Transmission with Learned Backpropagation: Extended Results"},
            {"title":"Another distinct study", "venue":"Journal of Lightwave Technology", "item_type":"journalArticle"},
            {"title":"Untrusted study", "venue":"Excluded Journal"},
            {"title":"Another distinct study", "venue":"Journal of Lightwave Technology"}
        ]))
    def run_command(self, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        out.reconfigure = lambda **kwargs: None
        with patch.object(radar, "Client", return_value=self.client), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = bootstrap.main(["--data-dir",str(self.root),"radar","--profile",str(self.profile),"--history",str(self.history),*map(str,args)])
        self.assertEqual(expected, result, err.getvalue())
        return json.loads(out.getvalue()) if result == 0 else err.getvalue()
    def test_live_dedup_counts_and_exclusions(self):
        result = self.run_command("check",self.candidates)
        self.assertEqual(result["status"],"live_checked")
        self.assertEqual(result["library_items"],2)
        self.assertEqual([c["status"] for c in result["candidates"]],
            ["duplicate","duplicate","review_version","not_found","excluded_venue","duplicate"])
        self.assertEqual(result["candidates"][3]["journal_article_count"],1)
        self.assertFalse(self.history.exists())
    def test_history_record_and_check(self):
        self.candidates.write_text(json.dumps([{"title":"Not in library", "doi":"10.1234/new"}]))
        self.assertEqual(self.run_command("record",self.candidates)["added"],1)
        self.assertEqual(self.run_command("record",self.candidates)["added"],0)
        self.assertEqual(self.run_command("check",self.candidates)["candidates"][0]["status"],"duplicate")
    def test_incomplete_live_library_is_failure(self):
        original = self.client.request
        def bad(method,path,**kwargs):
            data, headers = original(method,path,**kwargs)
            return data, dict(headers, **{"Total-Results":"100"})
        self.client.request=bad
        self.assertIn("failed",self.run_command("check",self.candidates,expected=2))
    def test_ordinary_doi_is_not_arxiv(self):
        self.assertEqual(radar.arxiv("10.1109/2026.12345"),"")
        self.assertEqual(radar.arxiv("10.48550/arXiv.2601.12345v2"),"2601.12345")
