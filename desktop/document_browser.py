
"""GUI-3: read-only metadata search and document details."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPlainTextEdit, QSplitter, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

TYPE_LABELS = {
    "unclassified": "미분류",
    "research_paper": "연구 논문",
    "ebook": "전자책",
    "technical_document": "기술문서",
    "official_document": "공식 문서",
    "personal_document": "개인 문서",
    "other": "기타",
}


def filter_documents(documents, query="", document_type="all"):
    """Filter loaded document metadata (not PDF full text)."""
    words = query.casefold().split()
    filtered = []

    for document in documents:
        kind = document.get("document_type", "unclassified")
        if document_type != "all" and kind != document_type:
            continue

        meta = document.get("metadata") or {}
        identifiers = meta.get("identifiers") or {}

        searchable = " ".join([
            str(meta.get("title") or ""),
            " ".join(meta.get("creators") or []),
            " ".join(meta.get("tags") or []),
            " ".join(
                f"{key} {value}"
                for key, value in identifiers.items()
            ),
        ]).casefold()

        if all(word in searchable for word in words):
            filtered.append(document)

    return filtered


def format_details(document):
    """Use plain text to display untrusted document metadata."""
    meta = document.get("metadata") or {}
    file = document.get("file") or {}
    source = document.get("source") or {}
    processing = document.get("processing") or {}
    identifiers = meta.get("identifiers") or {}

    size = file.get("size_bytes")
    size_text = (
        f"{size:,} bytes" if isinstance(size, int) else "—"
    )

    creators = ", ".join(meta.get("creators") or []) or "—"
    tags = ", ".join(meta.get("tags") or []) or "—"
    ids = ", ".join(
        f"{key}: {value}"
        for key, value in identifiers.items()
    ) or "—"

    return "\n".join([
        f"저자: {creators}",
        f"문서 유형: {TYPE_LABELS.get(document.get('document_type'), '기타')}",
        f"등록일: {source.get('imported_at') or '—'}",
        f"발행일: {meta.get('issued_at') or '—'}",
        f"태그: {tags}",
        f"식별자: {ids}",
        "",
        "설명",
        str(meta.get("description") or "등록된 설명 없음"),
        "",
        "파일 정보",
        f"원본 파일명: {file.get('original_name') or '—'}",
        f"파일 크기: {size_text}",
        f"형식: {file.get('format') or '—'}",
        f"SHA-256: {file.get('sha256') or '—'}",
        f"라이브러리 경로: {file.get('stored_path') or '—'}",
        "",
        "출처 및 처리 상태",
        f"출처: {source.get('kind') or '—'}",
        f"출처 참조: {source.get('reference') or '—'}",
        f"메타데이터: {processing.get('metadata') or '—'}",
        f"텍스트 추출: {processing.get('text') or '—'}",
        f"색인: {processing.get('index') or '—'}",
        f"Document ID: {document.get('document_id') or '—'}",
    ])


class DocumentBrowser(QWidget):
    def __init__(self, backend, parent=None):
        super().__init__(parent)

        self.backend = backend
        self.documents = []
        self.truncated = False
        self.error = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        filters = QHBoxLayout()

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(
            "제목, 저자, 태그, 식별자 검색"
        )
        self.search_input.setClearButtonEnabled(True)
        filters.addWidget(self.search_input, 3)

        self.type_filter = QComboBox()
        self.type_filter.addItem("전체 유형", "all")
        filters.addWidget(self.type_filter, 1)

        root.addLayout(filters)

        self.result_label = QLabel("문서 0개")
        self.result_label.setObjectName("Muted")
        root.addWidget(self.result_label)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: document list
        list_panel = QFrame()
        list_panel.setObjectName("Card")

        list_layout = QVBoxLayout(list_panel)
        list_layout.setContentsMargins(14, 14, 14, 14)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(
            ["제목", "문서 유형", "등록일"]
        )
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSortingEnabled(False)

        self.tree.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.tree.header().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.tree.header().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )

        list_layout.addWidget(self.tree)
        splitter.addWidget(list_panel)

        # Right: selected document details
        detail_panel = QFrame()
        detail_panel.setObjectName("Card")

        detail_layout = QVBoxLayout(detail_panel)
        detail_layout.setContentsMargins(18, 18, 18, 18)
        detail_layout.setSpacing(12)

        self.detail_title = QLabel("문서를 선택해 주세요.")
        self.detail_title.setObjectName("Section")
        self.detail_title.setWordWrap(True)
        detail_layout.addWidget(self.detail_title)

        self.detail_text = QPlainTextEdit()
        self.detail_text.setReadOnly(True)
        self.detail_text.setFrameShape(
            QFrame.Shape.NoFrame
        )
        self.detail_text.setPlainText(
            "왼쪽 목록에서 문서를 선택하면 정보가 표시됩니다."
        )
        detail_layout.addWidget(self.detail_text, 1)

        splitter.addWidget(detail_panel)
        splitter.setSizes([650, 420])
        root.addWidget(splitter, 1)

        # Signals
        self.search_input.textChanged.connect(
            self.apply_filters
        )
        self.type_filter.currentIndexChanged.connect(
            self.apply_filters
        )
        self.tree.currentItemChanged.connect(
            self._on_selection_changed
        )

    def set_documents(
        self, documents, *, truncated=False, error=None
    ):
        self.documents = list(documents)
        self.truncated = truncated
        self.error = error

        selected = self.type_filter.currentData()

        self.type_filter.blockSignals(True)
        self.type_filter.clear()
        self.type_filter.addItem("전체 유형", "all")

        kinds = sorted({
            item.get("document_type", "unclassified")
            for item in self.documents
        })

        for kind in kinds:
            self.type_filter.addItem(
                TYPE_LABELS.get(kind, kind), kind
            )

        index = self.type_filter.findData(selected)
        self.type_filter.setCurrentIndex(
            index if index >= 0 else 0
        )
        self.type_filter.blockSignals(False)

        self.apply_filters()

    def apply_filters(self, *_):
        previous = self.tree.currentItem()
        previous_id = (
            previous.data(0, Qt.ItemDataRole.UserRole)
            if previous else None
        )

        results = [] if self.error else filter_documents(
            self.documents,
            self.search_input.text(),
            self.type_filter.currentData() or "all",
        )

        self.tree.blockSignals(True)
        self.tree.clear()

        preserved = None

        for document in results:
            doc_id = document.get("document_id")

            item = QTreeWidgetItem([
                (document.get("metadata") or {}).get("title")
                or "제목 없음",
                TYPE_LABELS.get(
                    document.get("document_type"), "기타"
                ),
                (
                    (document.get("source") or {})
                    .get("imported_at") or ""
                )[:10],
            ])

            item.setData(
                0, Qt.ItemDataRole.UserRole, doc_id
            )

            self.tree.addTopLevelItem(item)

            if doc_id == previous_id:
                preserved = item

        self.tree.blockSignals(False)

        if self.error:
            self.result_label.setText(
                "라이브러리를 읽지 못했습니다"
            )
            self._show_message(
                "라이브러리 읽기 실패", self.error
            )

        else:
            suffix = (
                " · 최대 1,000개 조회 범위"
                if self.truncated else ""
            )

            self.result_label.setText(
                f"검색 결과 {len(results)}개 / "
                f"조회 문서 {len(self.documents)}개{suffix}"
            )

            if results:
                self.tree.setCurrentItem(
                    preserved or self.tree.topLevelItem(0)
                )
            else:
                self._show_message(
                    "검색 결과 없음",
                    "다른 검색어나 문서 유형을 선택해 주십시오.",
                )

    def _show_message(self, title, description):
        self.detail_title.setText(title)
        self.detail_text.setPlainText(description)

    def _on_selection_changed(self, current, _previous):
        if current is None:
            return

        document_id = current.data(
            0, Qt.ItemDataRole.UserRole
        )

        try:
            document = self.backend.get_document(
                document_id
            )
        except Exception as error:
            self._show_message(
                "문서 조회 실패",
                f"{type(error).__name__}: {error}",
            )
            return

        if document is None:
            self._show_message(
                "문서를 찾을 수 없습니다.",
                "목록을 새로고침해 주세요.",
            )
            return

        self.detail_title.setText(
            (document.get("metadata") or {}).get("title")
            or "제목 없음"
        )
        self.detail_text.setPlainText(
            format_details(document)
        )
