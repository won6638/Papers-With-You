"""Foundation-3B: Project GUI over the existing application API."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QFrame,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from desktop.requirement_workspace import RequirementWorkspace

MODE_LABELS = {"auto": "AUTO", "manual": "MANUAL", "pinned": "PINNED"}


class ProjectWorkspace(QWidget):
    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.documents = []
        self.projects = []
        self.references = []
        self.current_project = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        left = QFrame()
        left.setObjectName("Card")
        left.setFixedWidth(230)
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("프로젝트"))
        self.project_list = QListWidget()
        left_layout.addWidget(self.project_list, 1)
        self.create_button = QPushButton("+ 새 프로젝트")
        left_layout.addWidget(self.create_button)
        root.addWidget(left)

        right = QFrame()
        right.setObjectName("Card")
        body = QVBoxLayout(right)
        body.setSpacing(10)

        self.title_label = QLabel("프로젝트를 선택해 주세요.")
        self.title_label.setTextFormat(
            Qt.TextFormat.PlainText
        )
        self.title_label.setObjectName("Section")
        body.addWidget(self.title_label)

        self.description_label = QLabel("")
        self.description_label.setTextFormat(
            Qt.TextFormat.PlainText
        )
        self.description_label.setWordWrap(True)
        self.description_label.setObjectName("Muted")
        body.addWidget(self.description_label)

        settings = QHBoxLayout()
        self.auto_checkbox = QCheckBox("새 문서 참조는 최신 버전 자동 선택")
        self.lifecycle_button = QPushButton("프로젝트 완료")
        self.edit_project_button = QPushButton("프로젝트 정보 수정")
        settings.addWidget(self.auto_checkbox)
        settings.addStretch()
        settings.addWidget(self.edit_project_button)
        settings.addWidget(self.lifecycle_button)
        body.addLayout(settings)
                # Project workspace tabs.
        self.project_tabs = QTabWidget()
        documents_page = QWidget()
        documents_layout = QVBoxLayout(documents_page)
        documents_layout.setContentsMargins(0, 10, 0, 0)
        self.project_tabs.addTab(
            documents_page,
            "Documents",
        )
        self.document_tree = QTreeWidget()
        self.document_tree.setHeaderLabels(
            ["참조 문서", "버전", "모드", "상태"]
        )
        self.document_tree.setRootIsDecorated(False)
        self.document_tree.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        for column in (1, 2, 3):
            self.document_tree.header().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        documents_layout.addWidget(self.document_tree, 1)

        actions = QHBoxLayout()
        self.add_button = QPushButton("문서 연결")
        self.select_button = QPushButton("버전 선택")
        self.pin_button = QPushButton("Pin")
        self.unpin_button = QPushButton("Unpin")
        self.remove_button = QPushButton("연결 해제")
        for button in (
            self.add_button, self.select_button, self.pin_button,
            self.unpin_button, self.remove_button,
        ):
            actions.addWidget(button)
        documents_layout.addLayout(actions)
        # Requirement workspace.
        self.requirement_workspace = RequirementWorkspace(
            self.backend,
            confirm=lambda title, message: self._confirm(
                title,
                message,
            ),
        )
        self.project_tabs.addTab(
            self.requirement_workspace,
            "Requirements",
        )
        body.addWidget(self.project_tabs, 1)
        body.addWidget(QLabel("최근 프로젝트 변경 이력"))
        self.events_text = QPlainTextEdit()
        self.events_text.setReadOnly(True)
        self.events_text.setMaximumHeight(100)
        body.addWidget(self.events_text)

        self.message_label = QLabel("")
        self.message_label.setObjectName("Muted")
        self.message_label.setWordWrap(True)
        body.addWidget(self.message_label)
        root.addWidget(right, 1)

        self.project_list.currentItemChanged.connect(self._show_project)
        self.document_tree.currentItemChanged.connect(self._update_buttons)
        self.create_button.clicked.connect(self._create_project)
        self.auto_checkbox.toggled.connect(self._set_auto_latest)
        self.lifecycle_button.clicked.connect(self._change_lifecycle)
        self.add_button.clicked.connect(self._add_document)
        self.select_button.clicked.connect(self._select_version)
        self.pin_button.clicked.connect(self._pin_document)
        self.unpin_button.clicked.connect(self._unpin_document)
        self.remove_button.clicked.connect(
            self._remove_document
        )

        self.edit_project_button.clicked.connect(
            self._edit_project
        )

        self.requirement_workspace.changed.connect(
            self.refresh
        )
        self._update_buttons()

    def set_documents(self, documents, *, error=None):
        """Receive the main window's library snapshot and reload projects."""
        self.documents = list(documents)
        if error:
            self.message_label.setText(error)
            return
        self.refresh()

    def current_project_id(self):
        item = self.project_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def selected_reference(self):
        item = self.document_tree.currentItem()
        if item is None:
            return None
        fid = item.data(0, Qt.ItemDataRole.UserRole)
        return next(
            (ref for ref in self.references if ref["family_id"] == fid),
            None,
        )

    def refresh(self, *, select_id=None):
        wanted = select_id or self.current_project_id()
        try:
            self.projects = self.backend.list_projects()
            self.message_label.setText("")
        except Exception as error:
            self.projects = []
            self.message_label.setText(
                f"프로젝트 조회 실패: {type(error).__name__}: {error}"
            )

        self.project_list.blockSignals(True)
        self.project_list.clear()
        chosen = 0
        for i, project in enumerate(self.projects):
            status = "완료" if project["status"] == "completed" else "진행 중"
            item = QListWidgetItem(f"{project['name']} · {status}")
            item.setData(Qt.ItemDataRole.UserRole, project["project_id"])
            self.project_list.addItem(item)
            if project["project_id"] == wanted:
                chosen = i
        if self.projects:
            self.project_list.setCurrentRow(chosen)
        self.project_list.blockSignals(False)
        self._show_project()

    def _select_project(self, project_id):
        for i in range(self.project_list.count()):
            item = self.project_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == project_id:
                self.project_list.setCurrentRow(i)
                return

    def _document_title(self, document_id):
        doc = next(
            (d for d in self.documents if d["document_id"] == document_id),
            None,
        )
        if doc is None:
            doc = self.backend.get_document(document_id, include_deleted=True)
        if doc is None:
            return "문서 정보 없음"
        return (doc.get("metadata") or {}).get("title") or "제목 없음"

    def _show_project(self, *_):
        pid = self.current_project_id()
        self.current_project = next(
            (p for p in self.projects if p["project_id"] == pid), None
        )
        self.requirement_workspace.set_project(
            self.current_project
        )
        self.references = []
        self.document_tree.clear()
        self.events_text.clear()
        self.auto_checkbox.blockSignals(True)
        self.auto_checkbox.setChecked(
            bool(self.current_project and self.current_project["auto_latest"])
        )
        self.auto_checkbox.blockSignals(False)

        if self.current_project is None:
            self.title_label.setText("프로젝트를 선택해 주십시오.")
            self.description_label.setText("")
            self._update_buttons()
            return

        project = self.current_project
        self.title_label.setText(project["name"])
        self.description_label.setText(project["description"] or "설명 없음")
        try:
            self.references = self.backend.list_project_document_references(pid)
            for ref in self.references:
                title = self._document_title(ref["document_id"])
                state = "삭제됨" if ref["is_deleted"] else "사용 가능"
                row = QTreeWidgetItem([
                    title,
                    f"v{ref['version_number']}",
                    MODE_LABELS[ref["mode"]],
                    state,
                ])
                row.setData(0, Qt.ItemDataRole.UserRole, ref["family_id"])
                self.document_tree.addTopLevelItem(row)
            if self.references:
                self.document_tree.setCurrentItem(self.document_tree.topLevelItem(0))
            events = self.backend.list_project_events(pid, limit=10)
            self.events_text.setPlainText("\n".join(
                f"{event['created_at'][:19]}  {event['action']}"
                for event in events
            ))
            self.message_label.setText("")
        except Exception as error:
            self.message_label.setText(
                f"프로젝트 자료 조회 실패: {type(error).__name__}: {error}"
            )
        self._update_buttons()

    def _update_buttons(self, *_):
        project = self.current_project
        active = bool(project and project["status"] == "active")
        ref = self.selected_reference()
        self.auto_checkbox.setEnabled(active)
        self.edit_project_button.setEnabled(active)
        self.lifecycle_button.setEnabled(project is not None)
        self.lifecycle_button.setText(
            "프로젝트 다시 열기" if project and not active
            else "프로젝트 완료"
        )
        self.add_button.setEnabled(active and bool(self.documents))
        self.select_button.setEnabled(active and ref is not None)
        self.pin_button.setEnabled(
            active and ref is not None
            and ref["mode"] != "pinned" and not ref["is_deleted"]
        )
        self.unpin_button.setEnabled(
            active and ref is not None and ref["mode"] == "pinned"
        )
        self.remove_button.setEnabled(active and ref is not None)

    def _error(self, title, error):
        QMessageBox.critical(
            self, title, f"{type(error).__name__}: {error}"
        )


    def _confirm(self, title, message):
        """Show a Korean Yes/No confirmation dialog."""

        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Question)
        dialog.setWindowTitle(title)
        dialog.setText(message)

        dialog.setStandardButtons(
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
        )

        dialog.setDefaultButton(
            QMessageBox.StandardButton.No
        )

        dialog.button(
            QMessageBox.StandardButton.Yes
        ).setText("예")

        dialog.button(
            QMessageBox.StandardButton.No
        ).setText("아니오")

        return (
            dialog.exec()
            == QMessageBox.StandardButton.Yes
        )


    def _prompt_edit_project(self, project):
        dialog = QDialog(self)

        dialog.setWindowTitle("프로젝트 정보 수정")
        dialog.resize(520, 300)

        form = QFormLayout(dialog)

        name = QLineEdit(project["name"])
        name.setMaxLength(160)

        description = QPlainTextEdit()
        description.setPlainText(
            project["description"]
        )

        form.addRow("프로젝트 이름", name)
        form.addRow("목표 / 설명", description)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )

        ok_button = buttons.button(
            QDialogButtonBox.StandardButton.Ok
        )
        ok_button.setText("저장")

        buttons.button(
            QDialogButtonBox.StandardButton.Cancel
        ).setText("취소")

        name.textChanged.connect(
            lambda text: ok_button.setEnabled(
                bool(text.strip())
            )
        )

        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)

        form.addRow(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None

        return (
            name.text().strip(),
            description.toPlainText(),
        )

    def _edit_project(self):
        project = self.current_project

        if (
            project is None
            or project["status"] != "active"
        ):
            return

        pid = project["project_id"]

        values = self._prompt_edit_project(project)

        if values is None:
            return

        try:
            self.backend.update_project_details(
                pid,
                name=values[0],
                description=values[1],
            )

            self.refresh(select_id=pid)

        except Exception as error:
            self._error(
                "프로젝트 정보 수정 실패",
                error,
            )

    def _prompt_new_project(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("새 프로젝트")
        form = QFormLayout(dialog)
        name = QLineEdit()
        description = QPlainTextEdit()
        description.setMaximumHeight(90)
        auto = QCheckBox("새 연결은 최신 버전 자동 사용")
        auto.setChecked(True)
        form.addRow("프로젝트 이름", name)
        form.addRow("목표 / 설명", description)
        form.addRow("기본 참조 정책", auto)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(
            QDialogButtonBox.StandardButton.Ok
        ).setText("생성")

        buttons.button(
            QDialogButtonBox.StandardButton.Cancel
        ).setText("취소")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return name.text(), description.toPlainText(), auto.isChecked()

    def _create_project(self):
        values = self._prompt_new_project()
        if values is None:
            return
        try:
            pid = self.backend.create_project(
                values[0], description=values[1], auto_latest=values[2]
            )
            self.refresh(select_id=pid)
        except Exception as error:
            self._error("프로젝트 생성 실패", error)

    def _set_auto_latest(self, checked):
        if not self.current_project or self.current_project["status"] != "active":
            return
        try:
            self.backend.set_project_auto_latest(
                self.current_project_id(), checked
            )
            self.refresh()
        except Exception as error:
            self._error("기본 참조 정책 변경 실패", error)
            self.refresh()

    def _change_lifecycle(self):
        project = self.current_project
        if project is None:
            return
        pid = project["project_id"]
        try:
            if project["status"] == "active":
                if not self._confirm(
                    "프로젝트 완료",
                    "프로젝트를 완료하면 다시 열기 전까지 "
                    "수정할 수 없습니다. 완료하시겠습니까?",
                ):
                    return
                self.backend.complete_project(pid)
            else:
                self.backend.reopen_project(pid)
            self.refresh(select_id=pid)
        except Exception as error:
            self._error("프로젝트 상태 변경 실패", error)

    def _add_document(self):
        if not self.current_project or self.current_project["status"] != "active":
            return
        linked = {ref["family_id"] for ref in self.references}
        candidates = []
        try:
            for doc in self.documents:
                info = self.backend.get_document_version_info(doc["document_id"])
                if info and info["family_id"] not in linked:
                    title = (doc.get("metadata") or {}).get("title") or "제목 없음"
                    candidates.append((
                        f"{title} · v{info['version_number']} [{doc['document_id']}]",
                        doc["document_id"],
                    ))
            if not candidates:
                QMessageBox.information(
                    self, "문서 연결", "연결할 수 있는 새 문서 Family가 없습니다."
                )
                return
            choice, ok = QInputDialog.getItem(
                self, "프로젝트에 문서 연결", "문서 버전 선택",
                [x[0] for x in candidates], 0, False,
            )
            if not ok:
                return
            doc_id = next(x[1] for x in candidates if x[0] == choice)
            self.backend.add_project_document(self.current_project_id(), doc_id)
            self.refresh()
        except Exception as error:
            self._error("문서 연결 실패", error)

    def _select_version(self):
        ref = self.selected_reference()
        if ref is None or not self.current_project or self.current_project["status"] != "active":
            return
        try:
            versions = self.backend.list_document_versions(ref["document_id"])
            candidates = [v for v in versions if v["deleted_at"] is None]
            if not candidates:
                raise ValueError("사용 가능한 버전이 없습니다.")
            labels = [
                f"v{v['version_number']} · {self._document_title(v['document_id'])}"
                f" [{v['document_id']}]" for v in candidates
            ]
            choice, ok = QInputDialog.getItem(
                self, "참조 버전 선택", "선택하면 MANUAL로 전환됩니다.",
                labels, 0, False,
            )
            if not ok:
                return
            index = labels.index(choice)
            self.backend.select_project_document_version(
                self.current_project_id(), ref["family_id"],
                candidates[index]["document_id"],
            )
            self.refresh()
        except Exception as error:
            self._error("버전 선택 실패", error)

    def _pin_document(self):
        ref = self.selected_reference()
        if ref is None:
            return
        try:
            self.backend.pin_project_document(
                self.current_project_id(), ref["family_id"]
            )
            self.refresh()
        except Exception as error:
            self._error("Pin 실패", error)

    def _unpin_document(self):
        ref = self.selected_reference()
        if ref is None:
            return
        try:
            self.backend.unpin_project_document(
                self.current_project_id(), ref["family_id"]
            )
            self.refresh()
        except Exception as error:
            self._error("Unpin 실패", error)

    def _remove_document(self):
        ref = self.selected_reference()
        if ref is None:
            return
        if not self._confirm(
            "프로젝트 문서 연결 해제",
            "이 프로젝트의 참조만 해제하시겠습니까? "
            "원본 PDF는 유지됩니다.",
        ):
            return
        try:
            self.backend.remove_project_document(
                self.current_project_id(), ref["family_id"]
            )
            self.refresh()
        except Exception as error:
            self._error("문서 연결 해제 실패", error)
