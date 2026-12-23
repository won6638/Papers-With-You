
"""Foundation-4A-2: Project requirement workspace."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)


STATUS_LABELS = {
    "todo": "미착수",
    "in_progress": "진행 중",
    "done": "완료",
    "archived": "보관",
}


class RequirementWorkspace(QWidget):

    changed = Signal()

    def __init__(self, backend, confirm, parent=None):
        super().__init__(parent)

        self.backend = backend
        self.confirm = confirm

        self.project = None
        self.requirements = []
        self._preferred_id = None
        self._load_failed = False
        self._reference_load_failed = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # Requirement list.
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(
            ["요구사항", "상태"]
        )
        self.tree.setRootIsDecorated(False)

        self.tree.header().setSectionResizeMode(
            0,
            QHeaderView.ResizeMode.Stretch,
        )

        self.tree.header().setSectionResizeMode(
            1,
            QHeaderView.ResizeMode.ResizeToContents,
        )

        root.addWidget(self.tree, 2)

        # Selected requirement details.
        self.detail_text = QPlainTextEdit()
        self.detail_text.setReadOnly(True)

        self.detail_text.setPlaceholderText(
            "요구사항을 선택해 주세요."
        )

        root.addWidget(self.detail_text, 1)

        # Action buttons.
        actions = QHBoxLayout()

        self.add_button = QPushButton("요구사항 추가")
        self.edit_button = QPushButton("수정")
        self.archive_button = QPushButton("보관")
        self.restore_button = QPushButton("복원")

        for button in (
            self.add_button,
            self.edit_button,
            self.archive_button,
            self.restore_button,
        ):
            actions.addWidget(button)

        root.addLayout(actions)

        self.show_archived = QCheckBox(
            "보관된 요구사항 표시"
        )

        root.addWidget(self.show_archived)
        root.addWidget(QLabel("연결된 참조 문서"))
        self.reference_tree = QTreeWidget()
        self.reference_tree.setHeaderLabels([
            "문서 제목",
            "버전",
            "참조 정책",
            "상태",
        ])

        self.reference_tree.setRootIsDecorated(False)

        self.reference_tree.header().setSectionResizeMode(
            0,
            QHeaderView.ResizeMode.Stretch,
        )

        for column in (1, 2, 3):
            self.reference_tree.header().setSectionResizeMode(
                column,
                QHeaderView.ResizeMode.ResizeToContents,
            )

        root.addWidget(self.reference_tree, 2)

        # Document reference actions.
        reference_actions = QHBoxLayout()

        self.reference_combo = QComboBox()

        self.reference_combo.setPlaceholderText(
            "연결할 프로젝트 문서를 선택해 주세요."
        )

        self.reference_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy
            .AdjustToMinimumContentsLengthWithIcon
        )

        self.reference_combo.setMinimumContentsLength(16)

        self.add_reference_button = QPushButton(
            "문서 연결"
        )

        self.remove_reference_button = QPushButton(
            "연결 해제"
        )

        reference_actions.addWidget(
            self.reference_combo, 1
        )

        reference_actions.addWidget(
            self.add_reference_button
        )

        reference_actions.addWidget(
            self.remove_reference_button
        )

        root.addLayout(reference_actions)

        self.reference_status = QLabel("")
        self.reference_status.setObjectName("Muted")
        self.reference_status.setWordWrap(True)

        self.reference_status.setTextFormat(
            Qt.TextFormat.PlainText
        )

        root.addWidget(self.reference_status)

        self.message_label = QLabel("")
        self.message_label.setObjectName("Muted")
        self.message_label.setWordWrap(True)
        self.message_label.setTextFormat(
            Qt.TextFormat.PlainText
        )

        root.addWidget(self.message_label)

        # Signals.
        self.tree.currentItemChanged.connect(
            self._show_requirement
        )

        self.show_archived.toggled.connect(
            self._reload
        )

        self.add_button.clicked.connect(
            self._create_requirement
        )

        self.edit_button.clicked.connect(
            self._edit_requirement
        )

        self.archive_button.clicked.connect(
            self._archive_requirement
        )

        self.restore_button.clicked.connect(
            self._restore_requirement
        )

        self.reference_tree.currentItemChanged.connect(
            self._update_buttons
        )

        self.reference_combo.currentIndexChanged.connect(
            self._update_buttons
        )

        self.add_reference_button.clicked.connect(
            self._add_reference
        )

        self.remove_reference_button.clicked.connect(
            self._remove_reference
        )

        self._update_buttons()

    def current_project_id(self):
        if self.project is None:
            return None

        return self.project["project_id"]

    def selected_requirement(self):
        item = self.tree.currentItem()

        if item is None:
            return None

        rid = item.data(
            0,
            Qt.ItemDataRole.UserRole,
        )

        return next(
            (
                req for req in self.requirements
                if req["requirement_id"] == rid
            ),
            None,
        )

    def set_project(self, project):
        """Receive the project selected in ProjectWorkspace."""

        previous_id = self.current_project_id()
        self.project = project

        if previous_id != self.current_project_id():
            self._preferred_id = None
            self.tree.clear()

        self._reload()

    def _reload(self, *_):
        selected = self.selected_requirement()

        wanted_id = (
            self._preferred_id
            or (
                selected["requirement_id"]
                if selected else None
            )
        )

        self._preferred_id = None
        self.requirements = []
        self._load_failed = False

        self.tree.blockSignals(True)
        self.tree.clear()

        try:
            pid = self.current_project_id()

            if pid is not None:
                self.requirements = (
                    self.backend.list_requirements(
                        pid,
                        include_archived=(
                            self.show_archived.isChecked()
                        ),
                    )
                )

            chosen = None

            for req in self.requirements:
                item = QTreeWidgetItem([
                    req["title"],
                    STATUS_LABELS[req["status"]],
                ])

                item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    req["requirement_id"],
                )

                self.tree.addTopLevelItem(item)

                if req["requirement_id"] == wanted_id:
                    chosen = item

            if self.requirements:
                self.tree.setCurrentItem(
                    chosen or self.tree.topLevelItem(0)
                )

            self.message_label.setText(
                f"요구사항 {len(self.requirements)}개"
                if pid is not None else ""
            )

        except Exception as error:
            self._load_failed = True
            self.requirements = []
            self.tree.clear()

            self.message_label.setText(
                f"요구사항을 불러오지 못했습니다: {error}"
            )

        finally:
            self.tree.blockSignals(False)

        self._show_requirement()

    def _show_requirement(self, *_):
        req = self.selected_requirement()

        if req is None:
            self.detail_text.clear()

        else:
            self.detail_text.setPlainText(
                "\n".join([
                    f"제목: {req['title']}",
                    f"상태: {STATUS_LABELS[req['status']]}",
                    "",
                    "상세 설명",
                    req["description"] or "등록된 설명이 없습니다.",
                    "",
                    "완료 기준",
                    req["completion_criteria"]
                    or "등록된 완료 기준이 없습니다.",
                ])
            )
        self._reload_reference_documents()
        self._update_buttons()

    def _reference_title(self, document_id):
        document = self.backend.get_document(
            document_id,
            include_deleted=True,
        )

        if document is None:
            return "문서 정보 없음"

        metadata = document.get("metadata") or {}

        return metadata.get("title") or "제목 없음"

    def _reload_reference_documents(self):
        req = self.selected_requirement()
        pid = self.current_project_id()

        self._reference_load_failed = False

        self.reference_tree.blockSignals(True)
        self.reference_combo.blockSignals(True)

        self.reference_tree.clear()
        self.reference_combo.clear()
        self.reference_status.clear()

        try:
            if req is None or pid is None:
                return

            rid = req["requirement_id"]

            references = (
                self.backend.list_requirement_documents(
                    pid,
                    rid,
                )
            )

            linked_families = {
                ref["family_id"]
                for ref in references
            }

            for ref in references:
                title = self._reference_title(
                    ref["document_id"]
                )

                state = (
                    "삭제됨"
                    if ref["is_deleted"]
                    else "사용 가능"
                )

                item = QTreeWidgetItem([
                    title,
                    f"v{ref['version_number']}",
                    ref["mode"].upper(),
                    state,
                ])

                item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    ref["family_id"],
                )

                self.reference_tree.addTopLevelItem(item)

            if references:
                self.reference_tree.setCurrentItem(
                    self.reference_tree.topLevelItem(0)
                )

            message = f"연결된 참조 문서 {len(references)}개"

            # Only active requirements may receive new links.
            if (
                self._is_active()
                and req["status"] != "archived"
            ):
                project_references = (
                    self.backend
                    .list_project_document_references(pid)
                )

                for ref in project_references:
                    family_id = ref["family_id"]

                    if family_id in linked_families:
                        continue

                    if ref["is_deleted"]:
                        continue

                    title = self._reference_title(
                        ref["document_id"]
                    )

                    label = (
                        f"{title} · "
                        f"v{ref['version_number']} · "
                        f"{ref['mode'].upper()}"
                    )

                    self.reference_combo.addItem(
                        label,
                        family_id,
                    )

                if self.reference_combo.count() == 0:
                    message += (
                        " / 연결할 수 있는 프로젝트 문서가 없습니다."
                    )
                else:
                    self.reference_combo.setCurrentIndex(0)

            self.reference_status.setText(message)

        except Exception as error:
            self._reference_load_failed = True

            self.reference_tree.clear()
            self.reference_combo.clear()

            self.reference_status.setText(
                f"참조 문서를 불러오지 못했습니다: {error}"
            )

        finally:
            self.reference_tree.blockSignals(False)
            self.reference_combo.blockSignals(False)

    def _is_active(self):
        return bool(
            self.project
            and self.project["status"] == "active"
            and not self._load_failed
        )

    def _can_edit_references(self):
        req = self.selected_requirement()

        return bool(
            self._is_active()
            and req is not None
            and req["status"] != "archived"
            and not self._reference_load_failed
        )

    def _update_buttons(self, *_):
        active = self._is_active()
        req = self.selected_requirement()

        archived = bool(
            req and req["status"] == "archived"
        )

        self.add_button.setEnabled(active)

        self.edit_button.setEnabled(
            active and req is not None and not archived
        )

        self.archive_button.setEnabled(
            active and req is not None and not archived
        )

        self.restore_button.setEnabled(
            active and archived
        )

        can_edit = self._can_edit_references()

        has_candidate = (
            self.reference_combo.currentData()
            is not None
        )

        has_reference = (
            self.reference_tree.currentItem()
            is not None
        )

        self.reference_combo.setEnabled(
            can_edit and self.reference_combo.count() > 0
        )

        self.add_reference_button.setEnabled(
            can_edit and has_candidate
        )

        self.remove_reference_button.setEnabled(
            can_edit and has_reference
        )

    def _error(self, title, error):
        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Critical)
        dialog.setWindowTitle(title)

        dialog.setTextFormat(
            Qt.TextFormat.PlainText
        )

        dialog.setText(
            f"{type(error).__name__}: {error}"
        )

        dialog.setStandardButtons(
            QMessageBox.StandardButton.Ok
        )

        dialog.button(
            QMessageBox.StandardButton.Ok
        ).setText("확인")

        dialog.exec()

    def _prompt_requirement(self, requirement=None):
        editing = requirement is not None

        dialog = QDialog(self)
        dialog.setWindowTitle(
            "요구사항 수정" if editing
            else "새 요구사항"
        )
        dialog.resize(520, 380)

        form = QFormLayout(dialog)

        name = QLineEdit()
        name.setMaxLength(200)

        description = QPlainTextEdit()
        criteria = QPlainTextEdit()

        form.addRow("제목", name)
        form.addRow("상세 설명", description)
        form.addRow("완료 기준", criteria)

        status = QComboBox()

        for key in (
            "todo",
            "in_progress",
            "done",
        ):
            status.addItem(
                STATUS_LABELS[key],
                key,
            )

        if editing:
            name.setText(requirement["title"])

            description.setPlainText(
                requirement["description"]
            )

            criteria.setPlainText(
                requirement["completion_criteria"]
            )

            status.setCurrentIndex(
                status.findData(
                    requirement["status"]
                )
            )

            form.addRow("진행 상태", status)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )

        ok_button = buttons.button(
            QDialogButtonBox.StandardButton.Ok
        )

        ok_button.setText(
            "저장" if editing else "생성"
        )

        buttons.button(
            QDialogButtonBox.StandardButton.Cancel
        ).setText("취소")

        ok_button.setEnabled(
            bool(name.text().strip())
        )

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

        values = {
            "title": name.text().strip(),
            "description": description.toPlainText(),
            "completion_criteria": criteria.toPlainText(),
        }

        if editing:
            values["status"] = status.currentData()

        return values

    def _create_requirement(self):
        if not self._is_active():
            return

        pid = self.current_project_id()

        values = self._prompt_requirement()

        if values is None:
            return

        try:
            rid = self.backend.create_requirement(
                pid,
                **values,
            )

            self._preferred_id = rid
            self.changed.emit()

        except Exception as error:
            self._error(
                "요구사항 생성 실패",
                error,
            )

    def _edit_requirement(self):
        req = self.selected_requirement()

        if (
            not self._is_active()
            or req is None
            or req["status"] == "archived"
        ):
            return

        pid = self.current_project_id()
        rid = req["requirement_id"]

        values = self._prompt_requirement(req)

        if values is None:
            return

        try:
            self.backend.update_requirement(
                pid,
                rid,
                **values,
            )

            self._preferred_id = rid
            self.changed.emit()

        except Exception as error:
            self._error(
                "요구사항 수정 실패",
                error,
            )

    def _archive_requirement(self):
        req = self.selected_requirement()

        if (
            not self._is_active()
            or req is None
            or req["status"] == "archived"
        ):
            return

        pid = self.current_project_id()
        rid = req["requirement_id"]

        if not self.confirm(
            "요구사항 보관",
            "선택한 요구사항을 보관하시겠습니까?\n"
            "기존 데이터와 변경 이력은 유지됩니다.",
        ):
            return

        try:
            self.backend.update_requirement(
                pid,
                rid,
                status="archived",
            )

            self._preferred_id = rid
            self.changed.emit()

        except Exception as error:
            self._error(
                "요구사항 보관 실패",
                error,
            )

    def _restore_requirement(self):
        req = self.selected_requirement()

        if (
            not self._is_active()
            or req is None
            or req["status"] != "archived"
        ):
            return

        pid = self.current_project_id()
        rid = req["requirement_id"]

        if not self.confirm(
            "요구사항 복원",
            "선택한 요구사항을 복원하시겠습니까?\n"
            "진행 상태는 미착수로 변경됩니다.",
        ):
            return

        try:
            self.backend.update_requirement(
                pid,
                rid,
                status="todo",
            )

            self._preferred_id = rid
            self.changed.emit()

        except Exception as error:
            self._error(
                "요구사항 복원 실패",
                error,
            )

    def _add_reference(self):
        if not self._can_edit_references():
            return

        req = self.selected_requirement()
        pid = self.current_project_id()

        family_id = self.reference_combo.currentData()

        if family_id is None:
            return

        rid = req["requirement_id"]

        try:
            self.backend.add_requirement_document(
                pid,
                rid,
                family_id,
            )

            self._preferred_id = rid
            self.changed.emit()

        except Exception as error:
            self._error(
                "참조 문서 연결 실패",
                error,
            )

    def _remove_reference(self):
        if not self._can_edit_references():
            return

        req = self.selected_requirement()
        pid = self.current_project_id()

        item = self.reference_tree.currentItem()

        if item is None:
            return

        family_id = item.data(
            0,
            Qt.ItemDataRole.UserRole,
        )

        if family_id is None:
            return

        rid = req["requirement_id"]

        if not self.confirm(
            "참조 문서 연결 해제",
            "선택한 문서와 요구사항의 연결을 해제하시겠습니까?\n"
            "원본 PDF와 프로젝트 문서 참조는 유지됩니다.",
        ):
            return

        try:
            self.backend.remove_requirement_document(
                pid,
                rid,
                family_id,
            )

            self._preferred_id = rid
            self.changed.emit()

        except Exception as error:
            self._error(
                "참조 문서 연결 해제 실패",
                error,
            )
