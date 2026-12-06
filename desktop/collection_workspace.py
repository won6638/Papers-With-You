
"""Foundation-1B: Collection management GUI."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QInputDialog, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from desktop.document_browser import DocumentBrowser, TYPE_LABELS


ALL_ID = "all"


class CollectionWorkspace(QWidget):

    def __init__(self, backend, parent=None):
        super().__init__(parent)

        self.backend = backend
        self.all_documents = []
        self.collections = []
        self.truncated = False
        self._active_id = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        sidebar = QFrame()
        sidebar.setObjectName("Card")
        sidebar.setFixedWidth(220)

        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 14, 12, 14)
        side.setSpacing(8)

        side.addWidget(QLabel("Collections"))

        self.collection_list = QListWidget()
        side.addWidget(self.collection_list, 1)

        self.new_button = QPushButton("+ 새 Collection")
        self.rename_button = QPushButton("이름 변경")
        self.rule_button = QPushButton("분류 규칙 변경")
        self.delete_button = QPushButton("Collection 삭제")

        for button in (
            self.new_button,
            self.rename_button,
            self.rule_button,
            self.delete_button,
        ):
            side.addWidget(button)

        note = QLabel(
            "Unknown은 다른 Collection에 속하지 "
            "않는 문서를 자동으로 보여줘."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        side.addWidget(note)

        root.addWidget(sidebar)

        right = QWidget()
        body = QVBoxLayout(right)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)

        self.browser = DocumentBrowser(backend)
        body.addWidget(self.browser, 1)

        controls = QHBoxLayout()

        self.add_button = QPushButton("문서 추가")
        self.remove_button = QPushButton("선택 문서 제외")
        self.reset_button = QPushButton("자동 분류 복원")

        for button in (
            self.add_button,
            self.remove_button,
            self.reset_button,
        ):
            controls.addWidget(button)

        body.addLayout(controls)
        root.addWidget(right, 1)

        self.collection_list.currentItemChanged.connect(
            self._on_collection_changed
        )
        self.browser.tree.currentItemChanged.connect(
            self._update_buttons
        )

        self.new_button.clicked.connect(self._create_collection)
        self.rename_button.clicked.connect(self._rename_collection)
        self.rule_button.clicked.connect(self._change_rule)
        self.delete_button.clicked.connect(self._delete_collection)

        self.add_button.clicked.connect(self._add_document)
        self.remove_button.clicked.connect(self._remove_document)
        self.reset_button.clicked.connect(self._reset_membership)

        self._update_buttons()

    def current_collection_id(self):
        item = self.collection_list.currentItem()

        if item is None:
            return ALL_ID

        return item.data(Qt.ItemDataRole.UserRole)

    def _selected_document_id(self):
        item = self.browser.tree.currentItem()

        if item is None:
            return None

        return item.data(0, Qt.ItemDataRole.UserRole)

    def set_documents(
        self,
        documents,
        *,
        truncated=False,
        error=None,
    ):
        selected_id = self.current_collection_id()
        self.all_documents = list(documents)
        self.truncated = truncated

        if error is not None:
            self.browser.set_documents([], error=error)
            self._update_buttons()
            return

        try:
            self.collections = self.backend.list_collections()
        except Exception as exc:
            self.browser.set_documents(
                [],
                error=(
                    "Collection 조회 실패: "
                    f"{type(exc).__name__}: {exc}"
                ),
            )
            self._update_buttons()
            return

        self.collection_list.blockSignals(True)
        self.collection_list.clear()

        count = len(self.all_documents)
        suffix = "+" if self.truncated else ""
        self._add_list_item(
            f"모든 문서 ({count}{suffix})",
            ALL_ID,
        )

        for collection in self.collections:
            self._add_list_item(
                collection["name"],
                collection["collection_id"],
            )

        selected_row = 0

        for index in range(self.collection_list.count()):
            item = self.collection_list.item(index)

            if (
                item.data(Qt.ItemDataRole.UserRole)
                == selected_id
            ):
                selected_row = index
                break

        self.collection_list.setCurrentRow(selected_row)
        self.collection_list.blockSignals(False)

        self._load_selected_collection()

    def _add_list_item(self, title, collection_id):
        item = QListWidgetItem(title)
        item.setData(
            Qt.ItemDataRole.UserRole,
            collection_id,
        )
        self.collection_list.addItem(item)

    def _select_collection(self, collection_id):
        for i in range(self.collection_list.count()):
            item = self.collection_list.item(i)

            if (
                item.data(Qt.ItemDataRole.UserRole)
                == collection_id
            ):
                self.collection_list.setCurrentRow(i)
                return

    def _on_collection_changed(self, *_):
        self._load_selected_collection()

    def _load_selected_collection(self):
        collection_id = self.current_collection_id()

        if collection_id != self._active_id:
            self.browser.type_filter.blockSignals(True)
            self.browser.type_filter.setCurrentIndex(0)
            self.browser.type_filter.blockSignals(False)

        self._active_id = collection_id

        try:
            if collection_id == ALL_ID:
                docs = self.all_documents
                truncated = self.truncated
            else:
                docs = self.backend.list_collection_documents(
                    collection_id,
                    limit=1000,
                )
                truncated = len(docs) == 1000

            self.browser.set_documents(
                docs,
                truncated=truncated,
            )

        except Exception as exc:
            self.browser.set_documents(
                [],
                error=(
                    "Collection 읽기 실패: "
                    f"{type(exc).__name__}: {exc}"
                ),
            )

        self._update_buttons()

    def _current_collection(self):
        cid = self.current_collection_id()

        return next(
            (
                c for c in self.collections
                if c["collection_id"] == cid
            ),
            None,
        )

    def _update_buttons(self, *_):
        cid = self.current_collection_id()
        collection = self._current_collection()

        user_collection = bool(
            collection and not collection["is_system"]
        )

        real_collection = (
            cid not in (ALL_ID, "unknown")
            and collection is not None
        )

        has_document = self._selected_document_id() is not None

        self.rename_button.setEnabled(user_collection)
        self.rule_button.setEnabled(user_collection)
        self.delete_button.setEnabled(user_collection)

        self.add_button.setEnabled(
            bool(self.all_documents)
            and (
                real_collection
                or (cid == ALL_ID and has_document)
            )
        )

        self.remove_button.setEnabled(
            real_collection and has_document
        )

        self.reset_button.setEnabled(
            has_document
            and (real_collection or cid == ALL_ID)
        )

    def _report_error(self, title, error):
        QMessageBox.critical(
            self,
            title,
            f"{type(error).__name__}: {error}",
        )

    def _choose_rule(self):
        choice, ok = QInputDialog.getItem(
            self,
            "분류 규칙",
            "자동 분류 방식",
            ["수동", "문서 유형", "태그"],
            0,
            False,
        )

        if not ok:
            return None

        if choice == "수동":
            return {
                "document_type": None,
                "tag": None,
            }

        if choice == "문서 유형":
            types = list(TYPE_LABELS.items())
            labels = [
                f"{title} ({key})"
                for key, title in types
            ]

            selected, ok = QInputDialog.getItem(
                self,
                "문서 유형",
                "유형 선택",
                labels,
                0,
                False,
            )

            if not ok:
                return None

            return {
                "document_type": types[
                    labels.index(selected)
                ][0],
                "tag": None,
            }

        tag, ok = QInputDialog.getText(
            self,
            "태그 규칙",
            "일치시킬 태그",
        )

        if not ok:
            return None

        return {
            "document_type": None,
            "tag": tag.strip(),
        }

    def _create_collection(self):
        name, ok = QInputDialog.getText(
            self,
            "새 Collection",
            "Collection 이름",
        )

        if not ok:
            return

        rule = self._choose_rule()

        if rule is None:
            return

        try:
            cid = self.backend.create_collection(
                name,
                **rule,
            )

            self.set_documents(
                self.all_documents,
                truncated=self.truncated,
            )
            self._select_collection(cid)

        except Exception as error:
            self._report_error(
                "Collection 생성 실패",
                error,
            )

    def _rename_collection(self):
        cid = self.current_collection_id()
        collection = self._current_collection()

        if collection is None or collection["is_system"]:
            return

        name, ok = QInputDialog.getText(
            self,
            "Collection 이름 변경",
            "새 이름",
            text=collection["name"],
        )

        if not ok:
            return

        try:
            self.backend.rename_collection(cid, name)
            self.set_documents(
                self.all_documents,
                truncated=self.truncated,
            )
        except Exception as error:
            self._report_error(
                "이름 변경 실패",
                error,
            )

    def _change_rule(self):
        cid = self.current_collection_id()
        collection = self._current_collection()

        if collection is None or collection["is_system"]:
            return

        rule = self._choose_rule()

        if rule is None:
            return

        try:
            self.backend.set_collection_rule(
                cid,
                **rule,
            )
            self._load_selected_collection()

        except Exception as error:
            self._report_error(
                "분류 규칙 변경 실패",
                error,
            )

    def _delete_collection(self):
        cid = self.current_collection_id()
        collection = self._current_collection()

        if collection is None or collection["is_system"]:
            return

        answer = QMessageBox.question(
            self,
            "Collection 삭제",
            f"'{collection['name']}' Collection만 삭제할까?\n"
            "원본 PDF와 문서 메타데이터는 유지돼.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            self.backend.delete_collection(cid)
            self.set_documents(
                self.all_documents,
                truncated=self.truncated,
            )

        except Exception as error:
            self._report_error(
                "Collection 삭제 실패",
                error,
            )

    def _choose_target_collection(self, title):
        targets = [
            c for c in self.collections
            if c["collection_id"] != "unknown"
        ]

        if not targets:
            return None

        labels = [
            f"{c['name']} [{c['collection_id']}]"
            for c in targets
        ]

        choice, ok = QInputDialog.getItem(
            self,
            title,
            "대상 Collection",
            labels,
            0,
            False,
        )

        if not ok:
            return None

        return targets[
            labels.index(choice)
        ]["collection_id"]

    def _add_document(self):
        cid = self.current_collection_id()

        if cid == "unknown":
            return

        try:
            if cid == ALL_ID:
                doc_id = self._selected_document_id()

                if doc_id is None:
                    return

                cid = self._choose_target_collection(
                    "Collection에 문서 추가"
                )

                if cid is None:
                    return

            else:
                visible_ids = {
                    d["document_id"]
                    for d in self.browser.documents
                }

                candidates = [
                    doc for doc in self.all_documents
                    if doc["document_id"] not in visible_ids
                ]

                if not candidates:
                    QMessageBox.information(
                        self,
                        "문서 추가",
                        "추가할 문서가 없어.",
                    )
                    return

                labels = [
                    (
                        (doc.get("metadata") or {}).get("title")
                        or "제목 없음"
                    ) + f" [{doc['document_id']}]"
                    for doc in candidates
                ]

                choice, ok = QInputDialog.getItem(
                    self,
                    "Collection에 문서 추가",
                    "문서 선택",
                    labels,
                    0,
                    False,
                )

                if not ok:
                    return

                doc_id = candidates[
                    labels.index(choice)
                ]["document_id"]

            self.backend.add_document_to_collection(
                cid,
                doc_id,
            )
            self._load_selected_collection()

        except Exception as error:
            self._report_error(
                "문서 추가 실패",
                error,
            )

    def _remove_document(self):
        cid = self.current_collection_id()
        doc_id = self._selected_document_id()

        if cid in (ALL_ID, "unknown") or not doc_id:
            return

        answer = QMessageBox.question(
            self,
            "Collection에서 제외",
            "선택한 문서를 이 Collection에서만 제외할까?\n"
            "PDF 원본은 삭제되지 않아.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            self.backend.remove_document_from_collection(
                cid,
                doc_id,
            )
            self._load_selected_collection()

        except Exception as error:
            self._report_error(
                "문서 제외 실패",
                error,
            )

    def _reset_membership(self):
        cid = self.current_collection_id()
        doc_id = self._selected_document_id()

        if cid == "unknown" or not doc_id:
            return

        if cid == ALL_ID:
            cid = self._choose_target_collection(
                "자동 분류 규칙 복원"
            )

            if cid is None:
                return

        try:
            self.backend.reset_collection_membership(
                cid,
                doc_id,
            )
            self._load_selected_collection()

        except Exception as error:
            self._report_error(
                "자동 분류 복원 실패",
                error,
            )
