
"""Foundation-4A: Project requirement tests."""

import sqlite3
import tempfile
import unittest

from contextlib import closing
from pathlib import Path

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.repository import (
    DocumentRepository,
)
from PapersWithYou.documents.settings import (
    get_library_root,
    set_library_root,
)
from PapersWithYou.projects.repository import (
    ProjectRepository,
)


class ProjectRequirementTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name) / "library"

        self.repo = DocumentRepository(self.root)
        self.addCleanup(self.repo.close)

        self.projects = ProjectRepository(self.repo)

        self.pid = self.projects.create_project(
            "운영체제 학습",
            description="운영체제의 핵심 개념을 학습합니다.",
        )

    def test_create_and_list_requirements(self):
        rid = self.projects.create_requirement(
            self.pid,
            "프로세스 관리",
            description="프로세스 생성과 종료를 학습합니다.",
            completion_criteria="fork와 wait를 구현할 수 있습니다.",
        )

        result = self.projects.get_requirement(
            self.pid,
            rid,
        )

        self.assertTrue(rid.startswith("req-"))
        self.assertEqual(
            result["title"], "프로세스 관리"
        )
        self.assertEqual(result["status"], "todo")
        self.assertEqual(result["project_id"], self.pid)

        self.assertEqual(
            len(self.projects.list_requirements(self.pid)),
            1,
        )

    def test_update_project_details(self):
        changed = self.projects.update_project_details(
            self.pid,
            name="리눅스 시스템 학습",
            description="시스템 호출과 동시성을 학습합니다.",
        )

        self.assertTrue(changed)

        project = self.projects.get_project(self.pid)

        self.assertEqual(
            project["name"],
            "리눅스 시스템 학습",
        )

        events = self.projects.list_events(self.pid)

        self.assertEqual(
            events[0]["action"],
            "project.details_updated",
        )

    def test_partial_update_and_audit(self):
        rid = self.projects.create_requirement(
            self.pid,
            "스레드 동기화",
            description="Mutex를 학습합니다.",
        )

        self.assertTrue(
            self.projects.update_requirement(
                self.pid,
                rid,
                status="in_progress",
            )
        )

        result = self.projects.get_requirement(
            self.pid,
            rid,
        )

        self.assertEqual(
            result["title"], "스레드 동기화"
        )
        self.assertEqual(
            result["description"], "Mutex를 학습합니다."
        )
        self.assertEqual(
            result["status"], "in_progress"
        )

        events = self.projects.list_events(self.pid)

        self.assertEqual(
            events[0]["action"],
            "requirement.updated",
        )

        self.assertEqual(
            events[0]["details"]["before"]["status"],
            "todo",
        )

        self.assertEqual(
            events[0]["details"]["after"]["status"],
            "in_progress",
        )

        # No change should produce no extra audit event.
        self.assertFalse(
            self.projects.update_requirement(
                self.pid,
                rid,
                status="in_progress",
            )
        )

        self.assertEqual(
            len(self.projects.list_events(self.pid)),
            len(events),
        )

    def test_archive_and_restore(self):
        rid = self.projects.create_requirement(
            self.pid,
            "IPC 학습",
        )

        self.projects.update_requirement(
            self.pid,
            rid,
            status="archived",
        )

        self.assertEqual(
            self.projects.list_requirements(self.pid),
            [],
        )

        archived = self.projects.list_requirements(
            self.pid,
            include_archived=True,
        )

        self.assertEqual(len(archived), 1)
        self.assertEqual(
            archived[0]["status"],
            "archived",
        )

        self.projects.update_requirement(
            self.pid,
            rid,
            status="todo",
        )

        self.assertEqual(
            len(self.projects.list_requirements(self.pid)),
            1,
        )

    def test_project_isolation(self):
        rid = self.projects.create_requirement(
            self.pid,
            "메모리 관리",
        )

        other_pid = self.projects.create_project(
            "다른 프로젝트"
        )

        self.assertEqual(
            self.projects.list_requirements(other_pid),
            [],
        )

        with self.assertRaises(KeyError):
            self.projects.get_requirement(
                other_pid,
                rid,
            )

        with self.assertRaises(KeyError):
            self.projects.update_requirement(
                other_pid,
                rid,
                status="done",
            )

        original = self.projects.get_requirement(
            self.pid,
            rid,
        )

        self.assertEqual(original["status"], "todo")

    def test_completed_project_is_read_only(self):
        rid = self.projects.create_requirement(
            self.pid,
            "파일 시스템",
        )

        self.projects.complete_project(self.pid)

        with self.assertRaises(ValueError):
            self.projects.create_requirement(
                self.pid,
                "새 요구사항",
            )

        with self.assertRaises(ValueError):
            self.projects.update_requirement(
                self.pid,
                rid,
                status="done",
            )

        with self.assertRaises(ValueError):
            self.projects.update_project_details(
                self.pid,
                name="변경된 프로젝트",
                description="",
            )

        self.assertEqual(
            len(self.projects.list_requirements(self.pid)),
            1,
        )

        self.projects.reopen_project(self.pid)

        self.assertTrue(
            self.projects.update_requirement(
                self.pid,
                rid,
                status="done",
            )
        )

    def test_invalid_requirement_rejected(self):
        with self.assertRaises(ValueError):
            self.projects.create_requirement(
                self.pid,
                "   ",
            )

        with self.assertRaises(ValueError):
            self.projects.create_requirement(
                self.pid,
                "a" * 201,
            )

        rid = self.projects.create_requirement(
            self.pid,
            "정상 요구사항",
        )

        with self.assertRaises(ValueError):
            self.projects.update_requirement(
                self.pid,
                rid,
                status="invalid",
            )

        result = self.projects.get_requirement(
            self.pid,
            rid,
        )

        self.assertEqual(result["status"], "todo")

    def test_application_api(self):
        app = PapersWithYouApp(
            library_root=self.root,
        )

        app.update_project_details(
            self.pid,
            name="리눅스 학습",
            description="학습 목표",
        )

        rid = app.create_requirement(
            self.pid,
            "시스템 호출",
            completion_criteria="시스템 호출을 설명할 수 있습니다.",
        )

        app.update_requirement(
            self.pid,
            rid,
            status="done",
        )

        result = app.get_requirement(
            self.pid,
            rid,
        )

        self.assertEqual(result["status"], "done")

        self.assertEqual(
            len(app.list_requirements(self.pid)),
            1,
        )

    def test_v4_to_v6_migration(self):
        legacy_root = (
            Path(self.temp.name) / "legacy"
        )

        with DocumentRepository(legacy_root) as repo:
            projects = ProjectRepository(repo)

            pid = projects.create_project(
                "기존 프로젝트"
            )

        db_path = legacy_root / "library.sqlite3"

        # Reconstruct the v4 schema in a temporary DB.
        with closing(
            sqlite3.connect(db_path)
        ) as db, db:
            db.execute(
                "DROP TABLE requirement_documents"
            )
            db.execute(
                "DROP TABLE project_requirements"
            )
            db.execute(
                "PRAGMA user_version = 4"
            )

        with DocumentRepository(legacy_root) as upgraded:
            version = upgraded.conn.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

            self.assertEqual(version, 6)

            projects = ProjectRepository(upgraded)

            self.assertEqual(
                projects.get_project(pid)["name"],
                "기존 프로젝트",
            )

            projects.create_requirement(
                pid,
                "새 요구사항",
            )

            self.assertEqual(
                len(projects.list_requirements(pid)),
                1,
            )

    def test_library_with_projects_is_not_empty(self):
        settings_path = (
            Path(self.temp.name)
            / "settings-test"
            / "settings.json"
        )

        library_root = get_library_root(
            settings_path=settings_path,
        )

        with DocumentRepository(library_root) as repo:
            projects = ProjectRepository(repo)

            projects.create_project(
                "문서 없는 학습 프로젝트"
            )

        with self.assertRaises(RuntimeError):
            set_library_root(
                Path(self.temp.name) / "new-library",
                settings_path=settings_path,
            )


if __name__ == "__main__":
    unittest.main()
