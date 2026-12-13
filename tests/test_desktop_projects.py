"""Foundation-3B: GUI actions against temporary project databases."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QMessageBox

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.model import Document
from PapersWithYou.documents.repository import DocumentRepository
from desktop.project_workspace import ProjectWorkspace
from desktop.main import MainWindow


class ProjectGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "library"
        self.doc = Document.new("design.pdf", "a" * 64, 100)
        with DocumentRepository(self.root) as repo:
            repo.add(self.doc)
        self.api = PapersWithYouApp(library_root=self.root)
        self.widget = ProjectWorkspace(self.api)
        self.addCleanup(self._cleanup_widget)
        self.widget.set_documents(self.api.list_documents())

    def _cleanup_widget(self):
        self.widget.close()
        self.widget.deleteLater()
        self.qt_app.processEvents()

    def _project_with_document(self, *, auto_latest=True):
        pid = self.api.create_project("Test", auto_latest=auto_latest)
        self.api.add_project_document(pid, self.doc.document_id)
        self.widget.refresh(select_id=pid)
        return pid

    def test_main_window_has_projects_page(self):
        window = MainWindow(self.root)
        try:
            self.assertEqual(window.stack.count(), 4)
            self.assertEqual(window.nav_buttons[2].text(), "My Projects")
            window.nav_buttons[2].click()
            self.assertEqual(window.stack.currentIndex(), 2)
            self.assertIsNotNone(window.project_workspace)
        finally:
            window.close()
            window.deleteLater()
            self.qt_app.processEvents()

    def test_empty_view_and_create_project(self):
        self.assertEqual(self.widget.project_list.count(), 0)
        with patch.object(
            self.widget,
            "_prompt_new_project",
            return_value=("MORULET", "로봇 연구", False),
        ):
            self.widget.create_button.click()
        pid = self.widget.current_project_id()
        self.assertTrue(pid.startswith("prj-"))
        self.assertEqual(self.api.get_project(pid)["description"], "로봇 연구")
        self.assertFalse(self.widget.auto_checkbox.isChecked())

    def test_list_reference_and_pin_unpin(self):
        pid = self._project_with_document(auto_latest=False)
        self.assertEqual(self.widget.document_tree.topLevelItemCount(), 1)
        self.assertEqual(self.widget.selected_reference()["mode"], "manual")
        self.widget.pin_button.click()
        self.assertEqual(self.widget.selected_reference()["mode"], "pinned")
        self.widget.unpin_button.click()
        self.assertEqual(self.widget.selected_reference()["mode"], "auto")
        self.assertFalse(self.api.get_project(pid)["auto_latest"])

    def test_auto_checkbox_changes_only_new_link_default(self):
        pid = self._project_with_document()
        self.assertEqual(self.widget.selected_reference()["mode"], "auto")
        self.widget.auto_checkbox.setChecked(False)
        self.assertFalse(self.api.get_project(pid)["auto_latest"])
        self.assertEqual(self.widget.selected_reference()["mode"], "auto")

    def test_version_selector_sets_manual(self):
        pid = self._project_with_document()
        v2 = Document.new("design-v2.pdf", "b" * 64, 110)
        with DocumentRepository(self.root) as repo:
            repo.add(v2, parent_document_id=self.doc.document_id)
        self.widget.set_documents(self.api.list_documents())
        self.assertEqual(self.widget.selected_reference()["version_number"], 2)

        def choose_v1(_parent, _title, _label, options, *_):
            return next(x for x in options if x.startswith("v1 ")), True

        with patch(
            "desktop.project_workspace.QInputDialog.getItem",
            side_effect=choose_v1,
        ):
            self.widget.select_button.click()
        ref = self.api.list_project_document_references(pid)[0]
        self.assertEqual(ref["mode"], "manual")
        self.assertEqual(ref["document_id"], self.doc.document_id)

    def test_complete_and_reopen(self):
        pid = self._project_with_document()
        with patch.object(
            self.widget,
            "_confirm",
            return_value=True,
        ):
            self.widget.lifecycle_button.click()
        self.assertEqual(self.api.get_project(pid)["status"], "completed")
        self.assertFalse(self.widget.add_button.isEnabled())
        self.widget.lifecycle_button.click()
        self.assertEqual(self.api.get_project(pid)["status"], "active")
        self.assertTrue(self.widget.add_button.isEnabled())

    def test_unlink_only_removes_project_reference(self):
        pid = self._project_with_document()
        with patch.object(
            self.widget,
            "_confirm",
            return_value=True,
        ):
            self.widget.remove_button.click()
        self.assertEqual(self.api.list_project_document_references(pid), [])
        self.assertIsNotNone(self.api.get_document(self.doc.document_id))
        self.assertIn("project.document_removed", self.widget.events_text.toPlainText())


if __name__ == "__main__":
    unittest.main()
