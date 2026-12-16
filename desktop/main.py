
"""Papers With You — native desktop dashboard (GUI-1)."""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel,
    QMainWindow, QPushButton, QScrollArea, QStackedWidget,
    QVBoxLayout, QWidget,QFileDialog, QMessageBox,
)
from fastapi import background

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.settings import get_library_root
from desktop.document_browser import DocumentBrowser
from desktop.collection_workspace import CollectionWorkspace
from desktop.project_workspace import ProjectWorkspace

def label(text, *, role=None, wrap=False):
    widget = QLabel(str(text))
    widget.setWordWrap(wrap)

    if role:
        widget.setObjectName(role)

    return widget


def card():
    panel = QFrame()
    panel.setObjectName("Card")

    layout = QVBoxLayout(panel)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(12)

    return panel, layout


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)

        if item.widget():
            item.widget().deleteLater()

        elif item.layout():
            clear_layout(item.layout())


def count_recent(documents):
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    total = 0

    for document in documents:
        raw = document.get("source", {}).get(
            "imported_at", ""
        )

        try:
            value = datetime.fromisoformat(
                raw.replace("Z", "+00:00")
            )

            if value.tzinfo and value >= cutoff:
                total += 1

        except (ValueError, AttributeError, TypeError):
            continue

    return total


class MainWindow(QMainWindow):

    def __init__(self, library_root):
        super().__init__()

        self.library_root = Path(library_root).resolve()

        self.backend = PapersWithYouApp(
            library_root=self.library_root
        )

        # Save desktop preferences per user.
        self.preferences = QSettings(
            "PapersWithYou",
            "Desktop",
        )

        # First launch defaults to Light Mode.
        stored_theme = self.preferences.value(
            "theme",
            "light",
            type=str,
        )

        # Migrate the previous "system" setting to light.
        self.theme_mode = (
            stored_theme
            if stored_theme in ("light", "dark")
            else "light"
        )

        self.setWindowTitle("Papers With You")
        self.resize(1320, 840)
        self.setMinimumSize(940, 610)
        self._build_ui()
        self.apply_theme()
        self.refresh_documents()

    def _page(self, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        container.setObjectName("Page")

        layout = QVBoxLayout(container)
        layout.setContentsMargins(30, 28, 30, 35)
        layout.setSpacing(22)

        layout.addWidget(
            label(title, role="Heading")
        )

        layout.addWidget(
            label(
                "Your local knowledge workspace",
                role="Muted",
            )
        )

        scroll.setWidget(container)
        self.stack.addWidget(scroll)

        return layout

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)

        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # Left navigation
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(238)

        side = QVBoxLayout(sidebar)
        side.setContentsMargins(20, 25, 20, 24)
        side.setSpacing(12)

        side.addWidget(
            label("Papers With You", role="Brand")
        )

        side.addSpacing(36)

        side.addWidget(
            label("WORKSPACE", role="Muted")
        )

        self.nav_buttons = []

        for index, name in enumerate(
            ("Overview", "My Library", "My Projects", "Settings")
        ):
            button = QPushButton(name)
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setMinimumHeight(44)

            button.clicked.connect(
                lambda checked=False, i=index:
                    self.stack.setCurrentIndex(i)
            )

            side.addWidget(button)
            self.nav_buttons.append(button)

        self.nav_buttons[0].setChecked(True)

        side.addStretch()

        side.addWidget(
            label("PRIVATE · LOCAL", role="Muted")
        )

        shell.addWidget(sidebar)

        # Main area
        main = QWidget()
        main.setObjectName("Main")

        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        header = QFrame()
        header.setObjectName("Header")

        top = QHBoxLayout(header)
        top.setContentsMargins(30, 15, 30, 15)

        top.addWidget(
            label(
                "Local knowledge workspace",
                role="Muted",
            )
        )

        top.addStretch()

        refresh = QPushButton("새로고침")
        refresh.setObjectName("ActionButton")
        refresh.clicked.connect(
            self.refresh_documents
        )

        top.addWidget(refresh)

        self.import_button = QPushButton("PDF 가져오기")
        self.import_button.setObjectName("ActionButton")
        self.import_button.clicked.connect(
            self.choose_local_pdf
        )

        top.addWidget(self.import_button)

        main_layout.addWidget(header)

        self.stack = QStackedWidget()
        main_layout.addWidget(self.stack, 1)

        shell.addWidget(main, 1)

        # Overview
        overview = self._page("Overview")

        metrics = QHBoxLayout()
        metrics.setSpacing(14)

        self.metric_values = []

        for heading, note in (
            ("등록된 문서", "라이브러리 문서 수"),
            ("최근 7일 추가", "최근 등록된 문서"),
            ("문서 유형", "등록된 유형 수"),
        ):
            panel, layout = card()

            layout.addWidget(
                label(heading, role="Muted")
            )

            value = label("—", role="Metric")
            layout.addWidget(value)

            layout.addWidget(
                label(note, role="Muted")
            )

            self.metric_values.append(value)
            metrics.addWidget(panel, 1)

        overview.addLayout(metrics)

        recent_card, recent_body = card()

        recent_body.addWidget(
            label("Recent Documents", role="Section")
        )

        self.recent_rows = QVBoxLayout()
        self.recent_rows.setSpacing(9)

        recent_body.addLayout(self.recent_rows)

        overview.addWidget(recent_card)
        overview.addStretch()

        # My Library
        library_page = self._page("My Library")

        self.library_workspace = CollectionWorkspace(
            self.backend
        )

        self.library_browser = (
            self.library_workspace.browser
        )

        library_page.addWidget(
            self.library_workspace, 1
        )

                # My Projects
        projects_page = self._page("My Projects")

        self.project_workspace = ProjectWorkspace(
            self.backend
        )

        projects_page.addWidget(
            self.project_workspace, 1
        )

        # Settings
        settings_page = self._page("Settings")

        settings_card, settings_body = card()

        settings_body.addWidget(
            label("Appearance", role="Section")
        )

        settings_body.addWidget(
            label("화면 테마", role="Muted")
        )

        self.theme_selector = QComboBox()

        self.theme_selector.addItem(
            "라이트 모드", "light"
        )

        self.theme_selector.addItem(
            "다크 모드", "dark"
        )

        # Restore the previously saved theme.
        self.theme_selector.setCurrentIndex(
            1 if self.theme_mode == "dark" else 0
        )

        self.theme_selector.currentIndexChanged.connect(
            self.change_theme
        )

        settings_body.addWidget(
            self.theme_selector
        )

        settings_body.addSpacing(15)

        settings_body.addWidget(
            label("Library Location", role="Section")
        )

        settings_body.addWidget(
            label(
                str(self.library_root),
                role="Path",
                wrap=True,
            )
        )

        settings_body.addWidget(
            label(
                "문서 및 Collection 관리가 가능합니다. "
                "라이브러리 저장 경로 변경은 아직 지원하지 않습니다.",
                role="Muted",
                wrap=True,
            )
        )

        settings_page.addWidget(settings_card)
        settings_page.addStretch()


    def change_theme(self, _index=None):
        """Apply and persist the selected theme."""

        self.theme_mode = self.theme_selector.currentData()

        if self.theme_mode not in ("light", "dark"):
            self.theme_mode = "light"

        # Persist the choice across application restarts.
        self.preferences.setValue(
            "theme",
            self.theme_mode,
        )

        self.preferences.sync()

        self.apply_theme()

    def apply_theme(self):
        """Apply the selected theme independently of Windows."""

        dark = self.theme_mode == "dark"

        if dark:
            bg, sidebar, panel, text, muted, border, accent, hover = (
                "#151c19", "#1b2420", "#222d27", "#edf5ef",
                "#a3b5aa", "#35473c", "#91c5a8", "#30483a"
            )

        else:
            bg, sidebar, panel, text, muted, border, accent, hover = (
                "#f5f7f5", "#f9faf9", "#ffffff", "#27372e",
                "#74877b", "#e3ebe5", "#386d52", "#e7f2eb"
            )

        # Keep the existing self.setStyleSheet(...) code below.

        dark = (
            self.theme_mode == "dark"
            or (
                self.theme_mode == "system"
                and system_dark
            )
        )

        self.setStyleSheet(f"""
            QWidget#Root, QWidget#Main, QWidget#Page,
            QScrollArea, QStackedWidget {{
                background: {bg};
                color: {text};
            }}

            QFrame#Sidebar {{
                background: {sidebar};
                border-right: 1px solid {border};
            }}

            QFrame#Header {{
                background: {panel};
                border-bottom: 1px solid {border};
            }}

            QFrame#Card {{
                background: {panel};
                border: 1px solid {border};
                border-radius: 18px;
            }}

            QTabWidget::pane {{
                background: {panel};
                border: 1px solid {border};
                border-radius: 8px;
            }}

            QTabBar::tab {{
                background: {sidebar};
                color: {muted};
                border: 1px solid {border};
                padding: 10px 18px;
            }}

            QTabBar::tab:selected {{
                background: {panel};
                color: {accent};
                font-weight: 700;
            }}

            QTabBar::tab:hover {{
                background: {hover};
                color: {text};
            }}

            QDialog, QMessageBox, QInputDialog {{
                background: {panel};
                color: {text};
            }}

            QCheckBox {{
                color: {text};
                background: transparent;
            }}

            QLabel {{
                color: {text};
                border: none;
                background: transparent;
            }}

            QLabel#Brand {{
                font-size: 19px;
                font-weight: 700;
                color: {accent};
            }}

            QLabel#Heading {{
                font-size: 30px;
                font-weight: 700;
            }}

            QLabel#Section {{
                font-size: 17px;
                font-weight: 650;
            }}

            QLabel#Metric {{
                font-size: 32px;
                font-weight: 700;
            }}

            QLabel#Muted, QLabel#Path {{
                color: {muted};
                font-size: 12px;
            }}

                        QPushButton {{
                background: {panel};
                color: {text};
                border: 1px solid {border};
                border-radius: 10px;
                padding: 10px;
            }}

            QPushButton:hover {{
                background: {hover};
            }}

            QPushButton#NavButton {{
                text-align: left;
                border: none;
                padding-left: 15px;
            }}

            QPushButton#NavButton:hover,
            QPushButton#ActionButton:hover {{
                background: {hover};
            }}

            QPushButton#NavButton:checked {{
                background: {hover};
                color: {accent};
                font-weight: 700;
            }}

            QComboBox {{
                background: {panel};
                color: {text};
                border: 1px solid {border};
                border-radius: 9px;
                padding: 9px;
            }}

            QComboBox QAbstractItemView {{
                background: {panel};
                color: {text};
                selection-background-color: {hover};
            }}

            QLineEdit, QListWidget, QTreeWidget, QPlainTextEdit {{
                background: {panel};
                color: {text};
                border: 1px solid {border};
                border-radius: 9px;
                padding: 7px;
            }}

            QListWidget::item:selected,
            QTreeWidget::item:selected {{
                background: {hover};
                color: {text};
            }}

            QHeaderView::section {{
                background: {sidebar};
                color: {muted};
                border: none;
                border-bottom: 1px solid {border};
                padding: 8px;
            }}

            QSplitter::handle {{
                background: {border};
            }}
        """)

    @staticmethod
    def _render_rows(target, documents):
        clear_layout(target)

        if not documents:
            target.addWidget(
                label(
                    "아직 등록된 문서가 없어.",
                    role="Muted",
                )
            )
            return

        for document in documents:
            metadata = document.get(
                "metadata", {}
            )

            title = (
                metadata.get("title")
                or "제목 없음"
            )

            authors = (
                ", ".join(
                    metadata.get("creators") or []
                )
                or "작성자 미등록"
            )

            kind = document.get(
                "document_type",
                "unclassified",
            )

            date = (
                document.get("source", {})
                .get("imported_at") or ""
            )[:10]

            row = QFrame()
            layout = QVBoxLayout(row)

            layout.setContentsMargins(6, 10, 6, 10)
            layout.setSpacing(5)

            layout.addWidget(
                label(title, wrap=True)
            )

            layout.addWidget(
                label(
                    f"{authors} · {kind} · {date}",
                    role="Muted",
                    wrap=True,
                )
            )

            target.addWidget(row)

    def refresh_documents(self):
        try:
            documents = (
                self.backend.list_documents(limit=1000)
            )

        except Exception as error:
            for value in self.metric_values:
                value.setText("—")

            message = (
                "라이브러리를 읽을 수 없어: "
                f"{type(error).__name__}: {error}"
            )

            self.library_workspace.set_documents(
                [],
                error=message,
            )

            self.project_workspace.set_documents(
                [],
                error=message,
            )

            self._render_rows(
                self.recent_rows, []
            )

            self.statusBar().showMessage(message)
            return

        self.metric_values[0].setText(
            f"{len(documents)}+"
            if len(documents) == 1000
            else str(len(documents))
        )

        self.metric_values[1].setText(
            str(count_recent(documents))
        )

        self.metric_values[2].setText(
            str(
                len({
                    d.get("document_type")
                    for d in documents
                })
            )
        )

        self._render_rows(
            self.recent_rows,
            documents[:5],
        )

        self.library_workspace.set_documents(
            documents,
            truncated=(len(documents) == 1000),
        )

        self.project_workspace.set_documents(
            documents
        )

        self.statusBar().showMessage(
            f"문서 {len(documents)}개 조회 완료"
        )


    def choose_local_pdf(self):
        """Select and import one local PDF."""

        filename, _filter = QFileDialog.getOpenFileName(
            self,
            "가져올 PDF 선택",
            str(Path.home()),
            "PDF 문서 (*.pdf *.PDF)",
        )

        if not filename:
            return

        try:
            result = self.backend.import_local_pdf(
                filename
            )

        except Exception as error:
            QMessageBox.critical(
                self,
                "PDF 가져오기 실패",
                f"{type(error).__name__}: {error}",
            )
            return

        # Reload the library from SQLite.
        self.refresh_documents()

        messages = {
            "imported": "새 PDF가 등록됐어.",
            "duplicate": "이미 등록된 PDF야.",
            "restored": "삭제 상태였던 문서를 복원했어.",
        }

        message = messages.get(
            result["status"],
            "가져오기 작업이 완료됐어.",
        )

        QMessageBox.information(
            self,
            "PDF 가져오기",
            message,
        )

        # Navigate to My Library.
        self.stack.setCurrentIndex(1)
        self.nav_buttons[1].setChecked(True)



def main():
    parser = argparse.ArgumentParser(
        description="Papers With You PySide6 desktop"
    )

    parser.add_argument(
        "--library-root",
        type=Path,
        default=None,
    )

    args = parser.parse_args()

    if args.library_root is not None:
        root = args.library_root.expanduser()

        if not root.is_absolute():
            parser.error(
                "--library-root requires an absolute path"
            )

        library_root = root.resolve()

    else:
        library_root = get_library_root()

    app = QApplication(sys.argv[:1])
    app.setFont(QFont("Segoe UI", 10))

    window = MainWindow(library_root)
    window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
