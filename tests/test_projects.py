"""Foundation-3A: project settings, version references, pins, and audit."""

import tempfile
import unittest
from pathlib import Path

from PapersWithYou.documents.model import Document
from PapersWithYou.documents.repository import DocumentRepository
from PapersWithYou.projects.repository import ProjectRepository


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "library"
        self.repo = DocumentRepository(self.root)
        self.addCleanup(self.repo.close)
        self.projects = ProjectRepository(self.repo)
        self.v1 = self._new_document("a")
        self.repo.add(self.v1)
        self.family = self.repo.get_version_info(self.v1.document_id)["family_id"]

    @staticmethod
    def _new_document(char):
        return Document.new("design.pdf", char * 64, 100)

    def _new_version(self, char, parent):
        doc = self._new_document(char)
        self.repo.add(doc, parent_document_id=parent.document_id)
        return doc

    def test_project_default_and_lifecycle(self):
        pid = self.projects.create_project("MORULET")
        info = self.projects.get_project(pid)
        self.assertTrue(info["auto_latest"])
        self.assertEqual(info["status"], "active")
        self.projects.complete_project(pid)
        with self.assertRaises(ValueError):
            self.projects.add_document(pid, self.v1.document_id)
        self.projects.reopen_project(pid)
        self.assertEqual(self.projects.get_project(pid)["status"], "active")

    def test_auto_follows_latest_registered_version(self):
        pid = self.projects.create_project("A")
        self.projects.add_document(pid, self.v1.document_id)
        v2 = self._new_version("b", self.v1)
        current = self.projects.get_document_reference(pid, self.family)
        self.assertEqual(current["mode"], "auto")
        self.assertEqual(current["document_id"], v2.document_id)
        self.assertEqual(current["version_number"], 2)

    def test_manual_off_retains_chosen_version(self):
        pid = self.projects.create_project("A", auto_latest=False)
        v2 = self._new_version("b", self.v1)
        current = self.projects.add_document(pid, self.v1.document_id)
        self.assertEqual(current["mode"], "manual")
        self.assertEqual(current["document_id"], self.v1.document_id)
        self.assertNotEqual(current["document_id"], v2.document_id)

    def test_pin_freezes_and_unpin_returns_auto_even_if_off(self):
        pid = self.projects.create_project("A", auto_latest=False)
        self.projects.add_document(pid, self.v1.document_id)
        self.projects.pin_document(pid, self.family)
        v2 = self._new_version("b", self.v1)
        pinned = self.projects.get_document_reference(pid, self.family)
        self.assertEqual(pinned["mode"], "pinned")
        self.assertEqual(pinned["document_id"], self.v1.document_id)
        unpinned = self.projects.unpin_document(pid, self.family)
        self.assertEqual(unpinned["mode"], "auto")
        self.assertEqual(unpinned["document_id"], v2.document_id)
        self.assertFalse(self.projects.get_project(pid)["auto_latest"])

    def test_project_pins_are_independent(self):
        a = self.projects.create_project("A")
        b = self.projects.create_project("B")
        self.projects.add_document(a, self.v1.document_id)
        self.projects.add_document(b, self.v1.document_id)
        self.projects.pin_document(a, self.family)
        v2 = self._new_version("b", self.v1)
        self.assertEqual(self.projects.get_document_reference(a, self.family)["document_id"], self.v1.document_id)
        self.assertEqual(self.projects.get_document_reference(b, self.family)["document_id"], v2.document_id)

    def test_explicit_version_selection_is_manual(self):
        pid = self.projects.create_project("A")
        self.projects.add_document(pid, self.v1.document_id)
        v2 = self._new_version("b", self.v1)
        self.projects.select_version(pid, self.family, self.v1.document_id)
        current = self.projects.get_document_reference(pid, self.family)
        self.assertEqual(current["mode"], "manual")
        self.assertEqual(current["document_id"], self.v1.document_id)
        self.assertNotEqual(current["document_id"], v2.document_id)

    def test_soft_deleted_version_is_flagged_not_silently_rolled_back(self):
        pid = self.projects.create_project("A")
        self.projects.add_document(pid, self.v1.document_id)
        v2 = self._new_version("b", self.v1)
        self.repo.soft_delete(v2.document_id)
        current = self.projects.get_document_reference(pid, self.family)
        self.assertEqual(current["document_id"], v2.document_id)
        self.assertTrue(current["is_deleted"])
        self.assertFalse(current["available_in_library"])

    def test_switching_default_only_affects_new_links(self):
        pid = self.projects.create_project("A")
        self.projects.add_document(pid, self.v1.document_id)
        self.projects.set_auto_latest(pid, False)
        self.assertEqual(
            self.projects.get_document_reference(pid, self.family)["mode"],
            "auto",
        )
        other = self._new_document("c")
        self.repo.add(other)
        self.projects.add_document(pid, other.document_id)
        other_family = self.repo.get_version_info(other.document_id)["family_id"]
        self.assertEqual(
            self.projects.get_document_reference(pid, other_family)["mode"],
            "manual",
        )

    def test_application_api(self):
        from PapersWithYou.application import PapersWithYouApp

        app = PapersWithYouApp(library_root=self.root)
        pid = app.create_project("Integration")
        app.add_project_document(pid, self.v1.document_id)
        refs = app.list_project_document_references(pid)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["mode"], "auto")
        pinned = app.pin_project_document(pid, self.family)
        self.assertEqual(pinned["mode"], "pinned")
        app.unpin_project_document(pid, self.family)
        actions = [item["action"] for item in app.list_project_events(pid)]
        self.assertIn("project.document_unpinned", actions)

    def test_audit_records_actions_and_remove_only_unlinks(self):
        pid = self.projects.create_project("A")
        self.projects.add_document(pid, self.v1.document_id)
        self.projects.pin_document(pid, self.family)
        self.projects.unpin_document(pid, self.family)
        self.projects.remove_document(pid, self.family)
        actions = [e["action"] for e in self.projects.list_events(pid)]
        self.assertEqual(actions, [
            "project.document_removed", "project.document_unpinned",
            "project.document_pinned", "project.document_added",
            "project.created",
        ])
        self.assertIsNotNone(self.repo.get(self.v1.document_id))


if __name__ == "__main__":
    unittest.main()
