"""Foundation-4B-2: Requirement document reference GUI tests."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.model import Document
from PapersWithYou.documents.repository import DocumentRepository
from desktop.project_workspace import ProjectWorkspace


class RequirementDocumentGuiTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.qt_app = (
            QApplication.instance()
            or QApplication([])
        )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name) / "library"

        self.doc = Document.new(
            "operating-system.pdf",
            "a" * 64,
            100,
        )

        self.other_doc = Document.new(
            "network.pdf",
            "b" * 64,
            100,
        )

        with DocumentRepository(self.root) as repo:
            repo.add(self.doc)
            repo.add(self.other_doc)

        self.api = PapersWithYouApp(
            library_root=self.root
        )

        self.pid = self.api.create_project(
            "운영체제 학습"
        )

        reference = self.api.add_project_document(
            self.pid,
            self.doc.document_id,
        )

        self.fid = reference["family_id"]

        self.widget = ProjectWorkspace(self.api)

        self.addCleanup(self._cleanup_widget)

        self.widget.set_documents(
            self.api.list_documents()
        )

        self.widget.refresh(
            select_id=self.pid
        )

        self.panel = self.widget.requirement_workspace

        self.widget.project_tabs.setCurrentWidget(
            self.panel
        )

        # Unexpected error dialogs must not block tests.
        error_patch = patch.object(
            self.panel,
            "_error",
            side_effect=self._unexpected_error,
        )

        error_patch.start()
        self.addCleanup(error_patch.stop)

    def _unexpected_error(self, title, error):
        self.fail(f"{title}: {error}")

    def _cleanup_widget(self):
        self.widget.close()
        self.widget.deleteLater()
        self.qt_app.processEvents()

    def _create_requirement(
        self,
        title="프로세스 관리",
    ):
        rid = self.api.create_requirement(
            self.pid,
            title,
        )

        self.widget.refresh(
            select_id=self.pid
        )

        self._select_requirement(rid)

        return rid

    def _select_requirement(self, rid):
        for index in range(
            self.panel.tree.topLevelItemCount()
        ):
            item = self.panel.tree.topLevelItem(index)

            if item.data(
                0,
                Qt.ItemDataRole.UserRole,
            ) == rid:
                self.panel.tree.setCurrentItem(item)
                return

        self.fail("Requirement was not found.")

    def _link(self, rid):
        self.api.add_requirement_document(
            self.pid,
            rid,
            self.fid,
        )

        self.widget.refresh(
            select_id=self.pid
        )

        self._select_requirement(rid)

    def test_no_requirement_disables_actions(self):
        self.assertEqual(
            self.panel.reference_tree.topLevelItemCount(),
            0,
        )

        self.assertEqual(
            self.panel.reference_combo.count(),
            0,
        )

        self.assertFalse(
            self.panel.add_reference_button.isEnabled()
        )

        self.assertFalse(
            self.panel.remove_reference_button.isEnabled()
        )

    def test_add_reference_and_refresh(self):
        rid = self._create_requirement()

        before_events = (
            self.widget.events_text.toPlainText()
        )

        self.assertEqual(
            self.panel.reference_combo.count(),
            1,
        )

        self.assertEqual(
            self.panel.reference_combo.currentData(),
            self.fid,
        )

        self.assertTrue(
            self.panel.add_reference_button.isEnabled()
        )

        self.panel.add_reference_button.click()

        references = (
            self.api.list_requirement_documents(
                self.pid,
                rid,
            )
        )

        self.assertEqual(len(references), 1)

        self.assertEqual(
            references[0]["family_id"],
            self.fid,
        )

        self.assertEqual(
            self.panel.reference_tree.topLevelItemCount(),
            1,
        )

        self.assertEqual(
            self.panel.reference_combo.count(),
            0,
        )

        self.assertFalse(
            self.panel.add_reference_button.isEnabled()
        )

        self.assertTrue(
            self.panel.remove_reference_button.isEnabled()
        )

        self.assertNotEqual(
            before_events,
            self.widget.events_text.toPlainText(),
        )

        self.assertEqual(
            self.panel.selected_requirement()[
                "requirement_id"
            ],
            rid,
        )

    def test_cancel_and_remove_preserves_other_links(self):
        first = self._create_requirement(
            "프로세스 관리"
        )

        second = self._create_requirement(
            "스레드 동기화"
        )

        self._link(first)
        self._link(second)

        self._select_requirement(first)

        with patch.object(
            self.widget,
            "_confirm",
            return_value=False,
        ):
            self.panel.remove_reference_button.click()

        self.assertEqual(
            len(
                self.api.list_requirement_documents(
                    self.pid,
                    first,
                )
            ),
            1,
        )

        with patch.object(
            self.widget,
            "_confirm",
            return_value=True,
        ):
            self.panel.remove_reference_button.click()

        self.assertEqual(
            self.api.list_requirement_documents(
                self.pid,
                first,
            ),
            [],
        )

        self.assertEqual(
            len(
                self.api.list_requirement_documents(
                    self.pid,
                    second,
                )
            ),
            1,
        )

        self.assertEqual(
            len(
                self.api.list_project_document_references(
                    self.pid
                )
            ),
            1,
        )

        self.assertIsNotNone(
            self.api.get_document(
                self.doc.document_id
            )
        )

        self.assertEqual(
            self.panel.reference_tree.topLevelItemCount(),
            0,
        )

        self.assertEqual(
            self.panel.reference_combo.count(),
            1,
        )

    def test_requirement_and_project_isolation(self):
        first = self._create_requirement(
            "프로세스 관리"
        )

        second = self._create_requirement(
            "스레드 동기화"
        )

        self._link(first)

        self._select_requirement(second)

        self.assertEqual(
            self.panel.reference_tree.topLevelItemCount(),
            0,
        )

        self.assertEqual(
            self.panel.reference_combo.currentData(),
            self.fid,
        )

        other_pid = self.api.create_project(
            "네트워크 학습"
        )

        self.api.create_requirement(
            other_pid,
            "TCP/IP 이해",
        )

        other_ref = self.api.add_project_document(
            other_pid,
            self.other_doc.document_id,
        )

        self.widget.refresh(
            select_id=other_pid
        )

        self.assertEqual(
            self.panel.reference_tree.topLevelItemCount(),
            0,
        )

        self.assertEqual(
            self.panel.reference_combo.count(),
            1,
        )

        self.assertEqual(
            self.panel.reference_combo.currentData(),
            other_ref["family_id"],
        )

        self.widget._select_project(self.pid)
        self._select_requirement(first)

        self.assertEqual(
            self.panel.reference_tree.topLevelItemCount(),
            1,
        )

    def test_reference_follows_project_version_policy(self):
        rid = self._create_requirement()
        self._link(rid)

        item = self.panel.reference_tree.topLevelItem(0)

        self.assertEqual(item.text(1), "v1")
        self.assertEqual(item.text(2), "AUTO")

        v2 = Document.new(
            "operating-system-v2.pdf",
            "c" * 64,
            200,
        )

        with DocumentRepository(self.root) as repo:
            repo.add(
                v2,
                parent_document_id=self.doc.document_id,
            )

        self.widget.set_documents(
            self.api.list_documents()
        )

        item = self.panel.reference_tree.topLevelItem(0)

        self.assertEqual(item.text(1), "v2")
        self.assertEqual(item.text(2), "AUTO")

        self.api.select_project_document_version(
            self.pid,
            self.fid,
            self.doc.document_id,
        )

        self.widget.refresh(
            select_id=self.pid
        )

        item = self.panel.reference_tree.topLevelItem(0)

        self.assertEqual(item.text(1), "v1")
        self.assertEqual(item.text(2), "MANUAL")

        self.api.pin_project_document(
            self.pid,
            self.fid,
        )

        self.widget.refresh(
            select_id=self.pid
        )

        item = self.panel.reference_tree.topLevelItem(0)

        self.assertEqual(item.text(1), "v1")
        self.assertEqual(item.text(2), "PINNED")

    def test_archived_requirement_is_read_only(self):
        rid = self._create_requirement()
        self._link(rid)

        self.api.update_requirement(
            self.pid,
            rid,
            status="archived",
        )

        self.panel.show_archived.setChecked(True)

        self.widget.refresh(
            select_id=self.pid
        )

        self.assertEqual(
            self.panel.reference_tree.topLevelItemCount(),
            1,
        )

        self.assertFalse(
            self.panel.add_reference_button.isEnabled()
        )

        self.assertFalse(
            self.panel.remove_reference_button.isEnabled()
        )

        self.api.update_requirement(
            self.pid,
            rid,
            status="todo",
        )

        self.widget.refresh(
            select_id=self.pid
        )

        self.assertTrue(
            self.panel.remove_reference_button.isEnabled()
        )

    def test_completed_project_is_read_only(self):
        rid = self._create_requirement()
        self._link(rid)

        self.api.complete_project(self.pid)

        self.widget.refresh(
            select_id=self.pid
        )

        self.assertEqual(
            self.panel.reference_tree.topLevelItemCount(),
            1,
        )

        self.assertFalse(
            self.panel.add_reference_button.isEnabled()
        )

        self.assertFalse(
            self.panel.remove_reference_button.isEnabled()
        )

        self.api.reopen_project(self.pid)

        self.widget.refresh(
            select_id=self.pid
        )

        self.assertTrue(
            self.panel.remove_reference_button.isEnabled()
        )

    def test_deleted_reference_remains_visible(self):
        rid = self._create_requirement()
        self._link(rid)

        self.api.delete_document(
            self.doc.document_id
        )

        self.widget.refresh(
            select_id=self.pid
        )

        self.assertEqual(
            self.panel.reference_tree.topLevelItemCount(),
            1,
        )

        item = self.panel.reference_tree.topLevelItem(0)

        self.assertEqual(
            item.text(3),
            "삭제됨",
        )

        self.assertTrue(
            self.panel.remove_reference_button.isEnabled()
        )

        self.assertFalse(
            self.panel.add_reference_button.isEnabled()
        )

    def test_reference_load_failure_disables_actions(self):
        self._create_requirement()

        with patch.object(
            self.api,
            "list_requirement_documents",
            side_effect=RuntimeError("Test database error"),
        ):
            self.panel._show_requirement()

        self.assertTrue(
            self.panel._reference_load_failed
        )

        self.assertIn(
            "참조 문서를 불러오지 못했습니다",
            self.panel.reference_status.text(),
        )

        self.assertFalse(
            self.panel.add_reference_button.isEnabled()
        )

        self.assertFalse(
            self.panel.remove_reference_button.isEnabled()
        )

        self.panel._show_requirement()

        self.assertFalse(
            self.panel._reference_load_failed
        )

        self.assertTrue(
            self.panel.add_reference_button.isEnabled()
        )


if __name__ == "__main__":
    unittest.main()
