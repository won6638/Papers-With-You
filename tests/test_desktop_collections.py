
"""Foundation-1B Collection GUI tests."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.model import Document
from PapersWithYou.documents.repository import DocumentRepository
from desktop.collection_workspace import CollectionWorkspace


class CollectionGuiTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.qt_app = (
            QApplication.instance() or QApplication([])
        )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name) / "library"

        self.paper = Document.new(
            "paper.pdf",
            "a" * 64,
            100,
            document_type="research_paper",
        )

        self.note = Document.new(
            "notes.pdf",
            "b" * 64,
            100,
        )

        with DocumentRepository(self.root) as repo:
            repo.add(self.paper)
            repo.add(self.note)

        self.backend = PapersWithYouApp(
            library_root=self.root
        )

        self.workspace = CollectionWorkspace(
            self.backend
        )

        self.addCleanup(self._close_widget)

        self.workspace.set_documents(
            self.backend.list_documents(limit=1000)
        )

    def _close_widget(self):
        self.workspace.close()
        self.workspace.deleteLater()
        self.qt_app.processEvents()

    def test_all_documents(self):
        self.assertEqual(
            self.workspace.current_collection_id(),
            "all",
        )

        self.assertEqual(
            self.workspace.browser.tree.topLevelItemCount(),
            2,
        )

    def test_system_and_unknown(self):
        self.workspace._select_collection(
            "type:research_paper"
        )

        self.assertEqual(
            self.workspace.browser.tree.topLevelItemCount(),
            1,
        )

        self.assertFalse(
            self.workspace.delete_button.isEnabled()
        )

        self.workspace._select_collection("unknown")

        self.assertEqual(
            self.workspace.browser.tree.topLevelItemCount(),
            1,
        )

        self.assertEqual(
            self.workspace.browser.documents[0]["document_id"],
            self.note.document_id,
        )

    def test_create_collection(self):
        with patch(
            "desktop.collection_workspace.QInputDialog.getText",
            return_value=("연구 노트", True),
        ), patch(
            "desktop.collection_workspace.QInputDialog.getItem",
            return_value=("수동", True),
        ):
            self.workspace.new_button.click()

        cid = self.workspace.current_collection_id()

        self.assertTrue(cid.startswith("col-"))
        self.assertTrue(
            self.workspace.rename_button.isEnabled()
        )

    def test_add_and_remove_without_deleting_document(self):
        cid = self.backend.create_collection("테스트")

        self.workspace.set_documents(
            self.backend.list_documents()
        )

        doc_id = self.workspace._selected_document_id()

        with patch(
            "desktop.collection_workspace.QInputDialog.getItem",
            return_value=(f"테스트 [{cid}]", True),
        ):
            self.workspace.add_button.click()

        self.assertIn(
            cid,
            self.backend.collections_for_document(doc_id),
        )

        self.workspace._select_collection(cid)

        with patch(
            "desktop.collection_workspace.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            self.workspace.remove_button.click()

        self.assertEqual(
            self.workspace.browser.tree.topLevelItemCount(),
            0,
        )

        self.assertIsNotNone(
            self.backend.get_document(doc_id)
        )

    def test_exclude_then_reset(self):
        self.workspace._select_collection(
            "type:research_paper"
        )

        with patch(
            "desktop.collection_workspace.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            self.workspace.remove_button.click()

        self.assertEqual(
            self.backend.collections_for_document(
                self.paper.document_id
            ),
            ["unknown"],
        )

        self.workspace._select_collection("all")

        for i in range(
            self.workspace.browser.tree.topLevelItemCount()
        ):
            item = self.workspace.browser.tree.topLevelItem(i)

            if (
                item.data(0, Qt.ItemDataRole.UserRole)
                == self.paper.document_id
            ):
                self.workspace.browser.tree.setCurrentItem(item)
                break

        with patch(
            "desktop.collection_workspace.QInputDialog.getItem",
            return_value=(
                "연구 논문 [type:research_paper]",
                True,
            ),
        ):
            self.workspace.reset_button.click()

        self.assertIn(
            "type:research_paper",
            self.backend.collections_for_document(
                self.paper.document_id
            ),
        )

    def test_refresh_keeps_collection_selection(self):
        self.workspace._select_collection(
            "type:research_paper"
        )

        self.workspace.set_documents(
            self.backend.list_documents()
        )

        self.assertEqual(
            self.workspace.current_collection_id(),
            "type:research_paper",
        )

        self.assertEqual(
            self.workspace.browser.tree.topLevelItemCount(),
            1,
        )


if __name__ == "__main__":
    unittest.main()
