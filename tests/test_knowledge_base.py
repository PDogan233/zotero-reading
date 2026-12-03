import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import bootstrap
import knowledge_base as kb


PAPER, OTHER, NOTE, PDF, PARENT, CHILD = (
    "ABCD2345", "ABCE2345", "ABCF2345", "ABCG2345", "ABCH2345", "ABCJ2345"
)


def row(key, **data):
    return {"key": key, "library": {"type": "user", "id": 42}, "data": {"key": key, **data}}


class Library:
    def __init__(self):
        self.papers = [row(PAPER, itemType="journalArticle", title="水下调制试验",
                           abstractNote="测试多径条件。", tags=[{"tag": "推荐"}], collections=[CHILD]),
                       row(OTHER, itemType="report", title="星系光谱测量", collections=[PARENT])]
        self.collections = [row(PARENT, name="项目", parentCollection=False),
                            row(CHILD, name="声学", parentCollection=PARENT)]
        self.notes = []
        self.attachments = [row(PDF, itemType="attachment", contentType="application/pdf", parentItem=PAPER)]
        self.version = 10
        self.collection_version = None

    def request(self, method, path, **kwargs):
        if method != "GET":
            raise AssertionError("knowledge base must only read Zotero")
        resource = path.partition("?")[0]
        if resource == "users/0/items/top":
            data = self.papers
        elif resource == "users/0/collections":
            data = self.collections
        elif resource == "users/0/items":
            data = self.notes
        elif resource == f"users/0/items/{PAPER}/children":
            data = self.notes + self.attachments
        else:
            raise AssertionError(path)
        version = self.collection_version if resource.endswith("collections") and self.collection_version else self.version
        return data, {"Total-Results": str(len(data)), "Last-Modified-Version": str(version)}

    def item(self, key):
        return next(r for r in self.papers if r["key"] == key)


class KnowledgeBaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / "shared library"
        self.cache = self.root / "local cache"
        self.client = Library()
        self.using_client = patch.object(kb, "Client", return_value=self.client)
        self.mock_client = self.using_client.start()
        self.addCleanup(self.using_client.stop)

    def run_kb(self, *args, code=0):
        output, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            result = kb.main(["--kb-dir", str(self.directory), "--cache-dir", str(self.cache), *args], self.root)
        self.assertEqual(result, code, error.getvalue())
        return json.loads(output.getvalue()) if code == 0 else error.getvalue()

    def test_first_use_without_reports_is_searchable_offline(self):
        built = self.run_kb("build")
        self.assertEqual((built["entries"], built["with_report"]), (2, 0))
        self.assertEqual(list(self.directory.iterdir()), [self.directory / "catalog.json"])
        self.mock_client.side_effect = AssertionError("unexpected network use during search")
        hits = self.run_kb("search", "水下调制", "--tag", "推荐")
        self.assertEqual([r["key"] for r in hits["results"]], [PAPER])
        self.assertEqual(hits["results"][0]["url"], f"zotero://select/library/items/{PAPER}")
        self.assertFalse(self.cache.exists())
        self.assertEqual(self.run_kb("search", "zzunmatchedzz")["results"], [])

    def test_refresh_captures_updates_without_touching_portable_catalog(self):
        self.run_kb("build")
        catalog = self.directory / "catalog.json"
        previous = catalog.read_bytes()
        self.client.papers[0]["data"]["tags"] = [{"tag": "复盘"}]
        self.client.papers.pop()
        self.client.version += 1
        refreshed = self.run_kb("refresh")
        self.assertEqual(refreshed["entries"], 1)
        self.assertTrue((self.cache / "metadata.json").is_file())
        self.assertEqual(catalog.read_bytes(), previous)
        self.assertEqual(self.run_kb("search", "", "--tag", "复盘")["results"][0]["key"], PAPER)
        self.assertEqual(self.run_kb("search", "", "--tag", "推荐")["results"], [])

    def test_report_and_pdf_are_locatable_and_searchable(self):
        self.client.notes = [row(NOTE, itemType="note", parentItem=PAPER, tags=[{"tag": "AI阅读报告"}],
                                 note=f'<p>试验采用纠错反馈耦合</p><a href="zotero://open-pdf/library/items/{PDF}?page=2">第2页</a>')]
        self.assertEqual(self.run_kb("build")["with_report"], 1)
        ranked = self.run_kb("search", "反馈耦合")
        self.assertEqual(ranked["results"][0]["matched_fields"], ["report"])
        source = self.run_kb("show", PAPER, "--live")
        self.assertEqual(source["reports"][0]["key"], NOTE)
        self.assertEqual(source["reports"][0]["pdf_pages"][0]["page"], 2)
        self.assertEqual(source["pdf_attachments"][0]["key"], PDF)

    def test_collection_scope_and_legacy_offline(self):
        self.directory.mkdir()
        (self.directory / "报告总索引.md").write_text(
            f"- **水下调制试验** ｜推荐｜4页｜声学传输｜[打开](zotero://select/library/items/{PAPER})\n", encoding="utf-8")
        self.assertEqual(self.run_kb("search", "声学传输")["results"][0]["key"], PAPER)
        self.assertIn("先刷新", self.run_kb("search", "", "--tag", "推荐", code=2))
        self.run_kb("build")
        direct = self.run_kb("search", "", "--collection", "项目")
        recursive = self.run_kb("search", "", "--collection", "项目", "--include-children")
        self.assertEqual([r["key"] for r in direct["results"]], [OTHER])
        self.assertEqual({r["key"] for r in recursive["results"]}, {PAPER, OTHER})

    def test_failed_refresh_leaves_previous_cache(self):
        self.run_kb("refresh")
        path = self.cache / "metadata.json"
        previous = path.read_bytes()
        self.client.collection_version = self.client.version + 1
        self.assertIn("不同的文库版本", self.run_kb("refresh", code=2))
        self.assertEqual(path.read_bytes(), previous)

    def test_entry_forwards_data_dir_without_reading_setup(self):
        with patch.object(kb, "main", return_value=0) as entry, patch.object(bootstrap, "ensure_runtime") as setup:
            self.assertEqual(bootstrap.main(["--data-dir", str(self.root), "kb", "build"]), 0)
        entry.assert_called_once_with(["build"], data_root=self.root.resolve())
        setup.assert_not_called()
