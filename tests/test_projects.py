import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import resync


A = "11111111-1111-1111-1111-111111111111"
B = "22222222-2222-2222-2222-222222222222"
ORG = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
SPACE = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
WEB = "dddddddd-dddd-7ddd-8ddd-dddddddddddd"
WEB2 = "eeeeeeee-eeee-7eee-8eee-eeeeeeeeeeee"
CONFIG = "cccccccc-cccc-cccc-cccc-cccccccccccc"


def space(**extra):
    return {"id": SPACE, "name": "Synthetic", "folders": [], "projects": [],
            "createdAt": 1, "updatedAt": 2, **extra}


def moved(uuid):
    return {"stage": "complete", "projectUuid": uuid, "migratedAt": 5}


class Base(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, resync.lp(self.base))  # paths here can pass 260 characters
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(resync, "PASS_LOCK", self.base / "pass.lock").start()
        mock.patch.object(resync, "HOME", self.base / "home").start()
        self.running = mock.patch.object(resync, "claude_running", return_value=False).start()

    def write(self, path, data):
        path = Path(resync.lp(path))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def read(self, path):
        return json.loads(Path(resync.lp(path)).read_text(encoding="utf-8"))

    def snapshot(self, path):
        path = Path(resync.lp(path))
        return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}


class CloudLinkTests(Base):
    """`migration` says which project in *this* account a local Project was uploaded to."""

    def merge(self, a, b):
        folders = {}
        for who, item in ((A, a), (B, b)):
            folders[(who, ORG)] = self.base / who
            self.write(self.base / who / resync.SPACES, {"spaces": [item] if item else []})
        resync.mirror_set("projects", folders, set(), {}, resync.Writer(False))
        return [self.read(d / resync.SPACES)["spaces"] for d in folders.values()]

    def test_each_account_keeps_its_own_cloud_link(self):
        a, b = self.merge(space(migration=moved(WEB)), space(migration=moved(WEB2)))
        self.assertEqual(a[0]["migration"]["projectUuid"], WEB)
        self.assertEqual(b[0]["migration"]["projectUuid"], WEB2)

    def test_cloud_link_is_not_given_to_an_account_without_one(self):
        a, b = self.merge(space(migration=moved(WEB)), space())
        self.assertEqual(a[0]["migration"]["projectUuid"], WEB)
        self.assertNotIn("migration", b[0])

    def test_newer_edit_travels_without_erasing_the_link(self):
        a, b = self.merge(space(migration=moved(WEB)), space(name="Renamed", updatedAt=9))
        self.assertEqual((a[0]["name"], a[0]["migration"]["projectUuid"]), ("Renamed", WEB))
        self.assertNotIn("migration", b[0])

    def test_project_new_to_an_account_arrives_without_a_link(self):
        a = space(migration=moved(WEB))
        folders = {(A, ORG): self.base / A, (B, ORG): self.base / B}
        self.write(self.base / A / resync.SPACES, {"spaces": [a]})
        resync.mirror_set("projects", folders, set(), {}, resync.Writer(False))
        self.assertEqual(self.read(self.base / A / resync.SPACES)["spaces"], [a])
        self.assertEqual(self.read(self.base / B / resync.SPACES)["spaces"], [space()])

    def test_prepare_switch_does_not_copy_links(self):
        root = self.base / "Claude"
        self.write(root / resync.COWORK / A / ORG / resync.SPACES, {"spaces": [space(migration=moved(WEB))]})
        resync.prepare_switch(root, B, ORG)
        self.assertEqual(self.read(root / resync.COWORK / B / ORG / resync.SPACES)["spaces"], [space()])


class ImportTests(Base):
    def setUp(self):
        super().setUp()
        self.files = self.base / "files"
        self.root = self.base / "Claude-3p"
        self.old = self.base / "Claude"
        self.cow = self.root / resync.COWORK / B / ORG
        self.cow.mkdir(parents=True)
        self.write(self.root / "config.json", {"lastKnownAccountUuid": B})
        self.write(self.root / "claude_desktop_config.json",
                   {"deploymentMode": "3p", "coworkUserFilesPath": str(self.files)})
        self.write(self.root / "configLibrary/_meta.json", {"appliedId": CONFIG})
        self.write(self.root / f"configLibrary/{CONFIG}.json",
                   {"inferenceProvider": "gateway", "deploymentOrganizationUuid": ORG})
        self.write(self.old / "config.json", {"lastKnownAccountUuid": A})
        (self.old / resync.COWORK / A / ORG).mkdir(parents=True)

    def zip(self, projects, name="export.zip", split=False, user=A):
        path = self.base / name
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("users.json", json.dumps([{"uuid": user}]))
            z.writestr("conversations.json", "[]")
            if split:
                for p in projects:
                    z.writestr(f"projects/{p['uuid']}.json", json.dumps(p))
            else:
                z.writestr("projects.json", json.dumps(projects))
        return path

    def project(self, **extra):
        return {"uuid": WEB, "name": "Thesis", "description": "About it", "prompt_template": "Be brief",
                "created_at": "2026-01-02T03:04:05.678901+00:00", "docs": [], **extra}

    def cache(self, uuid=WEB, name="Thesis", **meta):
        d = self.old / resync.COWORK / A / ORG / resync.CACHE / uuid
        self.write(d / "metadata.json", {"uuid": uuid, "name": name, "description": "About it",
                                         "prompt_template": "Be brief", **meta})
        self.write(d / "docs/notes.md", "typed notes")
        self.write(d / "files/0a1b2c3d-paper.pdf", "%PDF")
        self.write(d / "files/half.0a1b.download", "partial")
        self.write(d / "memory.md", "remembers")
        return d

    def run_import(self, *zips, dry=False):
        return resync.import_projects(zips, [self.old, self.root], dry)

    def spaces(self):
        return self.read(self.cow / resync.SPACES)["spaces"]

    def test_export_becomes_a_project_and_repeats_cleanly(self):
        z = self.zip([self.project(docs=[{"filename": "a.md", "content": "text"}])])
        result = self.run_import(z)
        self.assertEqual((result["added"], result["matched"]), (["Thesis"], []))
        (s,) = self.spaces()
        self.assertTrue(resync.valid_space(s))
        folder = self.files / "Projects" / "Thesis"
        self.assertEqual((s["id"], s["origin"], s["description"]), (WEB, "import", "About it"))
        self.assertEqual(s["folders"], [{"path": str(folder)}])
        self.assertEqual(s["createdAt"], 1767323045678)
        # The app asks before imported instructions take effect, as its own importer does.
        self.assertEqual(s["pendingImportedInstructions"], "Be brief")
        self.assertNotIn("instructions", s)
        self.assertEqual((folder / "knowledge/a.md").read_text(encoding="utf-8"), "text")
        before = self.snapshot(self.base)
        again = self.run_import(z)
        self.assertEqual((again["added"], again["matched"], again["changes"]), ([], ["Thesis"], {}))
        self.assertEqual(self.snapshot(self.base), before)

    def test_split_export_and_wrapped_list(self):
        self.run_import(self.zip([self.project(), self.project(uuid=WEB2, name="Other")], split=True))
        self.assertEqual({s["name"] for s in self.spaces()}, {"Thesis", "Other"})

    def test_cached_project_brings_files_and_memory(self):
        self.cache()
        self.run_import()
        folder = self.files / "Projects" / "Thesis"
        self.assertEqual(self.snapshot(folder), {
            os.path.join("knowledge", "notes.md"): b"typed notes",
            os.path.join("knowledge", "paper.pdf"): b"%PDF", "project-memory.md": b"remembers"})

    def test_cache_fills_in_files_the_export_left_out(self):
        z = self.zip([self.project(docs=[{"filename": "paper.pdf"}])])
        result = self.run_import(z)
        self.assertEqual(result["missing_files"], {"Thesis": 1})
        self.cache()
        result = self.run_import(z)
        self.assertEqual(result["missing_files"], {})
        self.assertEqual(len(self.spaces()), 1)
        self.assertTrue((self.files / "Projects/Thesis/knowledge/paper.pdf").is_file())

    def test_uses_the_project_the_app_wizard_already_made(self):
        folder = self.files / "Projects" / "Thesis"
        folder.mkdir(parents=True)
        mine = space(name="Thesis", folders=[{"path": str(folder)}], origin="import", instructions="Mine")
        self.write(self.cow / resync.SPACES, {"spaces": [mine]})
        self.write(self.cow / "import-manifest.json", {"projects": {WEB: {"spaceId": SPACE}}})
        self.cache()
        self.assertEqual(self.run_import()["matched"], ["Thesis"])
        self.assertEqual(self.spaces(), [mine])
        self.assertTrue((folder / "knowledge/paper.pdf").is_file())

    def test_uploaded_local_project_is_recognised(self):
        """The source account's cloud copy of a Project that the target already has."""
        self.write(self.old / resync.COWORK / A / ORG / resync.SPACES, {"spaces": [space(migration=moved(WEB))]})
        code = self.base / "Projects-elsewhere" / "repo"
        code.mkdir(parents=True)
        self.write(self.cow / resync.SPACES, {"spaces": [space(folders=[{"path": str(code)}])]})
        self.cache()
        self.run_import()
        (s,) = self.spaces()
        self.assertEqual(s["id"], SPACE)
        self.assertEqual(list(code.iterdir()), [])  # never writes into a folder of the user's own
        self.assertEqual(s["folders"], [{"path": str(code)}, {"path": str(self.files / "Projects/Synthetic")}])

    def test_changed_file_is_kept_beside_the_users_copy(self):
        self.cache()
        self.run_import()
        notes = self.files / "Projects/Thesis/knowledge/notes.md"
        notes.write_text("my edit", encoding="utf-8")
        self.run_import()
        self.run_import()
        self.assertEqual(notes.read_text(encoding="utf-8"), "my edit")
        self.assertEqual(sorted(p.name for p in notes.parent.iterdir()), ["notes (1).md", "notes.md", "paper.pdf"])

    def test_hostile_names_stay_inside_the_project_folder(self):
        names = ["../../evil.txt", "C:\\Windows\\x.txt", "CON", "a:b?.md", "...", "x" * 400 + ".md"]
        z = self.zip([self.project(name="..\\..\\up", docs=[{"filename": n, "content": n} for n in names])])
        self.run_import(z)
        (s,) = self.spaces()
        folder = Path(s["folders"][0]["path"])
        self.assertEqual(folder.parent, self.files / "Projects")
        inside = [p for p in Path(resync.lp(self.files)).rglob("*") if p.is_file()]
        self.assertEqual(len(inside), len(names))
        self.assertTrue(all(p.parent == Path(resync.lp(folder / "knowledge")) for p in inside))
        self.assertFalse((self.base / "evil.txt").exists())

    def test_two_projects_with_one_name_get_two_folders(self):
        self.run_import(self.zip([self.project(), self.project(uuid=WEB2)]))
        self.assertEqual([Path(s["folders"][0]["path"]).name for s in self.spaces()], ["Thesis", "Thesis (1)"])

    def test_skips_starter_and_the_target_accounts_own_projects(self):
        self.run_import(self.zip([self.project(is_starter_project=True)]))
        result = self.run_import(self.zip([self.project()], user=B))
        self.assertEqual(result["own"], 1)
        self.assertFalse((self.cow / resync.SPACES).exists())

    def test_dry_run_writes_nothing_even_while_claude_runs(self):
        self.cache()
        self.running.return_value = True
        before = self.snapshot(self.base)
        self.assertEqual(self.run_import(dry=True)["added"], ["Thesis"])
        before.pop("pass.lock", None)
        after = self.snapshot(self.base)
        after.pop("pass.lock", None)
        self.assertEqual(after, before)
        self.assertFalse(self.files.exists())

    def test_refuses_open_claude_bad_zip_and_unreadable_projects(self):
        z = self.zip([self.project()])
        self.running.return_value = True
        with self.assertRaisesRegex(RuntimeError, "Quit Claude"):
            self.run_import(z)
        self.running.return_value = False
        with self.assertRaisesRegex(RuntimeError, "not a claude.ai export"):
            self.run_import(self.files)
        bad = self.base / "other.zip"
        with zipfile.ZipFile(bad, "w") as f:
            f.writestr("hello.txt", "x")
        with self.assertRaisesRegex(RuntimeError, "not a claude.ai export"):
            self.run_import(bad)
        self.write(self.cow / resync.SPACES, "{broken")
        with self.assertRaisesRegex(RuntimeError, "manual recovery"):
            self.run_import(z)
        self.assertEqual((self.cow / resync.SPACES).read_text(encoding="utf-8"), "{broken")
        self.assertFalse(self.files.exists())

    def test_first_party_target_is_the_signed_in_account(self):
        self.write(self.root / "claude_desktop_config.json", {"deploymentMode": "1p"})
        with mock.patch.object(resync, "signed_in", return_value=(A, self.old)):
            self.assertEqual(resync.import_targets([self.old, self.root]), [(self.old, A, ORG)])

    def test_enable_import_keeps_other_settings_and_a_backup(self):
        path = self.root / f"configLibrary/{CONFIG}.json"
        old = self.read(path)
        self.assertTrue(resync.enable_import([self.old, self.root], True))
        self.assertEqual(self.read(path), old)
        self.assertTrue(resync.enable_import([self.old, self.root], False))
        self.assertEqual(self.read(path), {**old, "claudeAiImport": {"enabled": True}})
        (backup,) = (self.root / "session-switch-backups").rglob(f"{CONFIG}.json")
        self.assertEqual(self.read(backup), old)
        self.assertFalse(resync.enable_import([self.old, self.root], False))

    def test_enable_import_needs_gateway_mode(self):
        self.write(self.root / "claude_desktop_config.json", {"deploymentMode": "1p"})
        with self.assertRaisesRegex(RuntimeError, "gateway"):
            resync.enable_import([self.old, self.root], False)

    def test_command_line(self):
        z = self.zip([self.project(docs=[{"filename": "paper.pdf"}])])
        out = io.StringIO()
        with mock.patch.object(resync, "app_roots", return_value=[self.old]), \
             mock.patch.object(resync, "gateway_root", return_value=self.root), \
             mock.patch.object(sys, "argv", ["resync.py", "--enable-import", "--import-projects", str(z)]), \
             contextlib.redirect_stdout(out):
            self.assertEqual(resync.main(), 0)
        self.assertIn("1 file not in the export", out.getvalue())
        self.assertEqual(len(self.spaces()), 1)


if __name__ == "__main__":
    unittest.main()
