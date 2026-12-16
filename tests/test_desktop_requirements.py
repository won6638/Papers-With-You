
"""Foundation-4A-2: Requirement workspace GUI tests."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from PapersWithYou.application import PapersWithYouApp
from desktop.project_workspace import ProjectWorkspace


class RequirementGuiTests(unittest.TestCase):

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

        self.api = PapersWithYouApp(
            library_root=self.root
        )

        self.pid = self.api.create_project(
            "운영체제 학습",
            description="운영체제의 핵심 개념을 학습합니다.",
        )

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

    def _cleanup_widget(self):
        self.widget.close()
        self.widget.deleteLater()
        self.qt_app.processEvents()

    def _create_requirement(self, title="프로세스 관리"):
        rid = self.api.create_requirement(
            self.pid,
            title,
            description="프로세스 관리 기법을 학습합니다.",
            completion_criteria="fork를 구현할 수 있습니다.",
        )

        self.widget.refresh(
            select_id=self.pid
        )

        return rid

    def _select_requirement(self, rid):
        for index in range(
            self.panel.tree.topLevelItemCount()
        ):
            item = self.panel.tree.topLevelItem(index)

            if item.data(
                0, Qt.ItemDataRole.UserRole
            ) == rid:
                self.panel.tree.setCurrentItem(item)
                return

        self.fail("Requirement was not found in the tree")

    def test_workspace_tabs(self):
        tabs = self.widget.project_tabs

        self.assertEqual(tabs.count(), 2)
        self.assertEqual(tabs.tabText(0), "Documents")
        self.assertEqual(tabs.tabText(1), "Requirements")

        self.assertEqual(
            self.panel.tree.topLevelItemCount(),
            0,
        )

        self.assertTrue(
            self.panel.add_button.isEnabled()
        )

        self.assertFalse(
            self.panel.edit_button.isEnabled()
        )

    def test_create_requirement_and_refresh_audit(self):
        values = {
            "title": "스레드 동기화",
            "description": "Mutex를 학습합니다.",
            "completion_criteria": "경쟁 조건을 해결할 수 있습니다.",
        }

        with patch.object(
            self.panel,
            "_prompt_requirement",
            return_value=values,
        ):
            self.panel.add_button.click()

        requirements = self.api.list_requirements(
            self.pid
        )

        self.assertEqual(len(requirements), 1)

        self.assertEqual(
            requirements[0]["title"],
            "스레드 동기화",
        )

        self.assertEqual(
            self.panel.tree.topLevelItemCount(),
            1,
        )

        self.assertEqual(
            self.panel.selected_requirement()["status"],
            "todo",
        )

        self.assertIn(
            "경쟁 조건을 해결할 수 있습니다.",
            self.panel.detail_text.toPlainText(),
        )

        self.assertIn(
            "requirement.created",
            self.widget.events_text.toPlainText(),
        )

    def test_edit_requirement_and_preserve_selection(self):
        self._create_requirement("프로세스 관리")

        rid = self._create_requirement(
            "스레드 동기화"
        )

        self._select_requirement(rid)

        values = {
            "title": "스레드 동기화 실습",
            "description": "Mutex와 Semaphore를 학습합니다.",
            "completion_criteria": "동기화 코드를 구현할 수 있습니다.",
            "status": "in_progress",
        }

        with patch.object(
            self.panel,
            "_prompt_requirement",
            return_value=values,
        ):
            self.panel.edit_button.click()

        req = self.api.get_requirement(
            self.pid, rid
        )

        self.assertEqual(
            req["title"], "스레드 동기화 실습"
        )

        self.assertEqual(
            req["status"], "in_progress"
        )

        self.assertEqual(
            self.panel.selected_requirement()[
                "requirement_id"
            ],
            rid,
        )

        self.assertIn(
            "진행 중",
            self.panel.detail_text.toPlainText(),
        )

    def test_archive_and_restore(self):
        rid = self._create_requirement()

        with patch.object(
            self.widget,
            "_confirm",
            return_value=True,
        ):
            self.panel.archive_button.click()

        self.assertEqual(
            self.panel.tree.topLevelItemCount(),
            0,
        )

        self.assertEqual(
            self.api.get_requirement(
                self.pid, rid
            )["status"],
            "archived",
        )

        self.panel.show_archived.setChecked(True)

        self.assertEqual(
            self.panel.tree.topLevelItemCount(),
            1,
        )

        self.assertTrue(
            self.panel.restore_button.isEnabled()
        )

        self.assertFalse(
            self.panel.edit_button.isEnabled()
        )

        with patch.object(
            self.widget,
            "_confirm",
            return_value=True,
        ):
            self.panel.restore_button.click()

        self.assertEqual(
            self.api.get_requirement(
                self.pid, rid
            )["status"],
            "todo",
        )

        self.assertTrue(
            self.panel.edit_button.isEnabled()
        )

    def test_cancel_does_not_modify_data(self):
        rid = self._create_requirement()

        with patch.object(
            self.panel,
            "_prompt_requirement",
            return_value=None,
        ):
            self.panel.add_button.click()
            self.panel.edit_button.click()

        with patch.object(
            self.widget,
            "_confirm",
            return_value=False,
        ):
            self.panel.archive_button.click()

        self.assertEqual(
            len(self.api.list_requirements(self.pid)),
            1,
        )

        self.assertEqual(
            self.api.get_requirement(
                self.pid, rid
            )["status"],
            "todo",
        )

    def test_project_isolation(self):
        self._create_requirement("프로세스 관리")

        other_pid = self.api.create_project(
            "다른 프로젝트"
        )

        self.api.create_requirement(
            other_pid,
            "별도의 요구사항",
        )

        self.widget.refresh(
            select_id=other_pid
        )

        self.assertEqual(
            self.panel.tree.topLevelItemCount(),
            1,
        )

        self.assertEqual(
            self.panel.selected_requirement()["title"],
            "별도의 요구사항",
        )

        self.widget._select_project(self.pid)

        self.assertEqual(
            self.panel.selected_requirement()["title"],
            "프로세스 관리",
        )

    def test_completed_project_is_read_only(self):
        self._create_requirement()

        self.api.complete_project(self.pid)

        self.widget.refresh(
            select_id=self.pid
        )

        for button in (
            self.panel.add_button,
            self.panel.edit_button,
            self.panel.archive_button,
            self.panel.restore_button,
            self.widget.edit_project_button,
        ):
            self.assertFalse(button.isEnabled())

        self.assertEqual(
            self.panel.tree.topLevelItemCount(),
            1,
        )

        self.api.reopen_project(self.pid)

        self.widget.refresh(
            select_id=self.pid
        )

        self.assertTrue(
            self.panel.add_button.isEnabled()
        )

        self.assertTrue(
            self.panel.edit_button.isEnabled()
        )

    def test_edit_project_details(self):
        with patch.object(
            self.widget,
            "_prompt_edit_project",
            return_value=(
                "리눅스 시스템 프로그래밍",
                "리눅스 시스템 호출을 학습합니다.",
            ),
        ):
            self.widget.edit_project_button.click()

        project = self.api.get_project(self.pid)

        self.assertEqual(
            project["name"],
            "리눅스 시스템 프로그래밍",
        )

        self.assertEqual(
            self.widget.title_label.text(),
            project["name"],
        )

        self.assertEqual(
            self.widget.description_label.text(),
            project["description"],
        )

        self.assertIn(
            "project.details_updated",
            self.widget.events_text.toPlainText(),
        )


if __name__ == "__main__":
    unittest.main()
