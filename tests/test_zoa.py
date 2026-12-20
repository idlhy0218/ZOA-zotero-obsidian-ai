"""No live accounts, user vaults, or external services."""

import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import zoa


def response(data):
    result = MagicMock()
    result.__enter__.return_value = result
    result.read.return_value = json.dumps(data).encode()
    result.headers = {}
    return result


class Safety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        app_dir = patch.object(zoa, "get_app_dir", return_value=self.root)
        app_dir.start()
        self.addCleanup(app_dir.stop)

    def test_zotero_navigation_and_membership(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE libraries(libraryID, type);
            CREATE TABLE groups(groupID, libraryID, name);
            CREATE TABLE collections(collectionID, key, collectionName, parentCollectionID, libraryID);
            CREATE TABLE deletedCollections(collectionID);
            CREATE TABLE itemTypes(itemTypeID, typeName);
            CREATE TABLE items(itemID, key, dateAdded, libraryID, itemTypeID);
            CREATE TABLE deletedItems(itemID);
            CREATE TABLE collectionItems(collectionID, itemID);
            INSERT INTO libraries VALUES(1,'user'),(2,'group'),(3,'feed');
            INSERT INTO groups VALUES(42,2,'Working Group');
            INSERT INTO collections VALUES(1,'A','KAI',NULL,1),(2,'B','Papers',1,1),
                (3,'C','Papers',NULL,2),(4,'D','Trash',NULL,1);
            INSERT INTO deletedCollections VALUES(4);
            INSERT INTO itemTypes VALUES(1,'journalArticle'),(2,'attachment');
            INSERT INTO items VALUES(10,'a',1,1,1),(11,'b',2,1,1),(12,'c',3,2,1),
                (13,'d',4,1,1),(14,'e',5,2,2),(15,'f',6,3,1);
            INSERT INTO deletedItems VALUES(13);
            INSERT INTO collectionItems VALUES(1,10),(2,10),(3,12),(4,13);
        """)
        nodes = zoa.sqlite_get_navigation(db)
        self.assertEqual([node['name'] for node in nodes[:2]], ['My Library', 'Working Group'])
        self.assertEqual(len(nodes), 5)
        folders = zoa.sqlite_get_collection_tree_ids(db, 1)
        self.assertEqual(folders, [1, 2])
        self.assertEqual(zoa.sqlite_get_collection_tree_ids(db, 4), [])

        def ids(*args, **kwargs):
            return [row["itemID"] for row in zoa.sqlite_get_items(db, *args, **kwargs)]

        self.assertEqual(ids(folders), [10])
        self.assertEqual(ids(library_ids=[1]), [11, 10])
        self.assertEqual(ids([3], library_ids=[1], limit=2), [12, 11])
        self.assertEqual(ids(folders, library_ids=[1]), [11, 10])
        self.assertEqual(ids(library_ids=[2]), [12])
        self.assertEqual(ids([]), [])
        self.assertEqual(ids(library_ids=[]), [])
        self.assertEqual(ids(), [12, 11, 10])

    def test_current_text_models(self):
        for provider, models in zoa.PROVIDER_MODELS.items():
            self.assertIn(zoa.PROVIDER_DEFAULT_MODELS[provider], models)
            self.assertFalse(set(models).intersection(zoa.DEPRECATED_MODEL_MIGRATION))
            self.assertEqual(len(models), len(set(models)))
        self.assertIn("gemini-helium", zoa.PROVIDER_MODELS["Google Gemini"])
        self.assertIn("gpt-6.3-astra", zoa.PROVIDER_MODELS["OpenAI"])
        for old in ("gemini-4-argon", "gemini-2.5-pro"):
            self.assertEqual(zoa.resolve_model_name(old)[0], "gemini-4-carbon")

    def test_collection_autoload(self):
        app = MagicMock()
        with patch.object(zoa, "ZOTERO_DB", str(self.root)):
            zoa.ZOAApp._try_autoload_collections(app)
        app._load_collections.assert_called_once_with(silent=True)

    def test_config_write_failure(self):
        with (
            patch.object(zoa, "get_app_dir", return_value=self.root),
            patch.object(zoa.messagebox, "showerror"),
        ):
            self.assertTrue(zoa.save_config({"MODEL_NAME": "sample"}))
            self.assertEqual(zoa.load_config()["DUP_MODE"], "skip")
            with patch.object(zoa.os, "replace", side_effect=PermissionError()):
                self.assertFalse(zoa.save_config({"MODEL_NAME": "changed"}))
            self.assertEqual(zoa.load_config()["MODEL_NAME"], "sample")

    def test_key_provider_isolation(self):
        cfg = {"API_PROVIDER": "claude", "GEMINI_KEY": "g", "CLAUDE_KEY": "c"}
        snap = cfg.copy()
        cfg["API_PROVIDER"] = "openai"
        self.assertEqual(zoa.provider_credentials(snap), ("claude", "Anthropic Claude", "c"))
        self.assertEqual(zoa.provider_credentials(cfg)[2], "")
        with self.assertRaises(ValueError):
            zoa.provider_credentials({"API_PROVIDER": "unknown"})

    def test_conflicts_and_backups(self):
        path = self.root / "note.md"
        zoa.atomic_write(path, b"one", protect=True)
        with self.assertRaises(FileExistsError):
            zoa.atomic_write(path, b"two", protect=True)
        zoa.atomic_write(path, b"two", expected=b"one", protect=True)
        self.assertEqual(next((self.root / ".zoa-backups").iterdir()).read_bytes(), b"one")
        path.write_bytes(b"new edits")
        with self.assertRaises(FileExistsError):
            zoa.atomic_write(path, b"three", expected=b"two", protect=True)
        self.assertEqual(path.read_bytes(), b"new edits")

    def test_note_suffix_remains_stable_when_title_freed(self):
        link = "zotero://select/items/0_KEY"
        suffix = self.root / "Title [KEY].md"
        data = f"---\nzotero_link: {link}\n---\nuser annotation".encode()
        suffix.write_bytes(data)
        self.assertEqual(zoa.note_destination(self.root, "Title.md", link, "KEY"), (suffix, data))

    def test_registered_pdf_priority_and_ambiguity(self):
        from contextlib import closing

        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""
                CREATE TABLE items(itemID,key);
                CREATE TABLE itemAttachments(itemID,parentItemID,path,contentType,linkMode);
                CREATE TABLE deletedItems(itemID);
                INSERT INTO items VALUES(1,'KEY'),(2,'KEY2');
                INSERT INTO itemAttachments VALUES(1,5,'storage:study.pdf','application/pdf',0);
            """)
            original = self.root / "storage" / "KEY" / "study.pdf"
            other = self.root / "extra" / "KEY" / "study.pdf"
            for path in (original, other):
                path.parent.mkdir(parents=True)
                path.write_bytes(b"test")
            args = (db, 5, str(self.root / "extra"), str(self.root / "zotero.sqlite"))
            self.assertEqual(zoa.sqlite_get_attachment_pdf(*args), str(original))
            db.execute(
                "INSERT INTO itemAttachments VALUES(2,5,'storage:study.pdf','application/pdf',0)"
            )
            self.assertIsNone(zoa.sqlite_get_attachment_pdf(*args))

    def test_pdf_requires_unique_title(self):
        pdf = self.root / "Kim 2024 wrong.pdf"
        pdf.touch()
        args = {"date": "2024", "title": "Deep sea research"}, [{"lastName": "Kim"}]
        self.assertIsNone(zoa.find_best_pdf_match(*args, zoa.index_pdf_files(self.root)))
        good = self.root / "Kim 2024 Deep sea research.pdf"
        good.touch()
        self.assertEqual(zoa.find_best_pdf_match(*args, zoa.index_pdf_files(self.root)), str(good))
        (self.root / "Kim 2024 Deep sea research copy.pdf").touch()
        self.assertIsNone(zoa.find_best_pdf_match(*args, zoa.index_pdf_files(self.root)))

    @patch("urllib.request.urlopen")
    def test_duplicate_child(self, send):
        send.return_value = response(
            [{"data": {"tags": [{"tag": "ai-summary"}], "note": "<h2>AI Summary (abstract)</h2>"}}]
        )
        ok, msg = zoa.call_zotero_add_note("key", "1", "ABC", "test")
        self.assertTrue(ok)
        self.assertIn("kept", msg)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[0].get_method(), "GET")

    @patch("urllib.request.urlopen")
    def test_child_lookup_failure_blocks_post(self, send):
        send.side_effect = TimeoutError()
        self.assertFalse(zoa.call_zotero_add_note("key", "1", "ABC", "test")[0])
        self.assertEqual(send.call_count, 1)

    @patch("urllib.request.urlopen")
    def test_child_confirmed(self, send):
        send.side_effect = [response([]), response({"successful": {"0": {"key": "NEW"}}})]
        self.assertTrue(zoa.call_zotero_add_note("key", "1", "ABC", "test")[0])
        self.assertEqual([c.args[0].get_method() for c in send.call_args_list], ["GET", "POST"])

    @patch("urllib.request.urlopen")
    def test_error_does_not_echo_body(self, send):
        for status, retry in [(403, False), (429, True)]:
            send.side_effect = HTTPError("url", status, "bad", {}, io.BytesIO(b"private"))
            with self.assertRaises(zoa.ModelRequestError) as err:
                zoa.call_gemini_api("dummy", "test", "sample")
            self.assertEqual(err.exception.retryable, retry)
            self.assertNotIn("private", str(err.exception))

    @patch("zoa.time.sleep")
    @patch("urllib.request.urlopen")
    def test_pipeline_personal_group_and_manual_notes(self, send, sleep):
        db = self.root / "test.sqlite"
        con = sqlite3.connect(db)
        con.executescript("""
        CREATE TABLE groups(libraryID, groupID);
        INSERT INTO groups VALUES (2, 45);
        CREATE TABLE items(itemID,libraryID,key);
        INSERT INTO items VALUES (1,1,'ONE'),(2,2,'TWO');
        """)
        con.close()
        cfg = {
            "ZOTERO_DB": str(db),
            "API_PROVIDER": "gemini",
            "GEMINI_KEY": "test",
            "ADD_ZOTERO_NOTE": "True",
            "ZOTERO_API_KEY": "test",
            "ZOTERO_USER_ID": "1",
        }
        app = MagicMock()
        app.running = True
        rows = [{"itemID": 1, "key": "ONE"}, {"itemID": 2, "key": "TWO"}]
        fields = {"title": "Same", "abstractNote": "Test"}
        summary = {
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": "OK"}]}]
        }
        send.side_effect = [
            response(summary),
            response([]),
            response({"successful": {"0": {"key": "ABC"}}}),
            response(summary),
        ]
        folder = self.root / "notes"
        folder.mkdir()
        (folder / "Same.md").write_text("Keep me", encoding="utf8")
        cfg["FILENAME_FMT"] = "title"
        with (
            patch.object(zoa, "sqlite_get_items", return_value=rows),
            patch.object(zoa, "sqlite_get_item_data", return_value=fields),
            patch.object(zoa, "sqlite_get_creators", return_value=[]),
            patch.object(zoa, "sqlite_get_tags", return_value=[]),
        ):
            for _ in range(2):
                zoa.ZOAApp._run_pipeline(
                    app, [], "", str(folder), False, 20, cfg, "skip", False, False, None
                )
        self.assertEqual(send.call_count, 4, app._log.call_args_list)
        self.assertEqual((folder / "Same.md").read_text(), "Keep me")
        self.assertIn("items/0_ONE", (folder / "Same [ONE].md").read_text(encoding="utf8"))
        self.assertIn("groups/45/items/TWO", (folder / "Same [TWO].md").read_text(encoding="utf8"))
        self.assertEqual(app._finish.call_count, 2)

    def test_quoted_ownership_and_yaml(self):
        text = 'Test "quotes" and \\ notation'
        self.assertEqual(json.loads('"' + zoa.sanitize_yaml(text) + '"'), text)
        link = "zotero://select/items/0_KEY"
        original = f'---\nzotero_link: "{link}"\n---\nnotes'.encode()
        (self.root / "Title.md").write_bytes(original)
        self.assertEqual(zoa.note_destination(self.root, "Title.md", link, "KEY")[1], original)
        self.assertEqual(zoa.clean_filename("CON.md"), "_CON.md")

    def test_no_nested_links(self):
        value = "Fixed-Effects Effects [[Effects]] \x60Effects\x60 https://example.test/Effects\n### 4. Keywords\n#Effects #Fixed-Effects"
        output = zoa.apply_wikilinks_to_summary(value, zoa.extract_keywords_from_summary(value))
        self.assertTrue(
            output.startswith(
                "[[Fixed-Effects]] [[Effects]] [[Effects]] \x60Effects\x60 https://example.test/Effects"
            )
        )

    def test_pdf_underscore_and_commentary(self):
        args = ({"title": "Deep sea research", "date": "2025"}, [{"lastName": "Li"}])
        (self.root / "Li_2025_Reply_to_Deep_sea_research.pdf").touch()
        self.assertIsNone(zoa.find_best_pdf_match(*args, zoa.index_pdf_files(self.root)))
        good = self.root / "Li_2025_Deep_sea_research.pdf"
        good.touch()
        self.assertEqual(zoa.find_best_pdf_match(*args, zoa.index_pdf_files(self.root)), str(good))


if __name__ == "__main__":
    unittest.main()
