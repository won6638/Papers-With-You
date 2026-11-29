
"""Local, read-only Papers With You dashboard (GUI-0)."""

from datetime import datetime, timedelta, timezone

from nicegui import ui

from PapersWithYou.application import PapersWithYouApp
from PapersWithYou.documents.settings import get_library_root
from pathlib import Path

GUI_LIBRARY_ROOT = None

STYLE = """
body, .q-page-container {
    background: #f5f7f5;
    color: #26342f;
}

.pwy-header {
    background: rgba(255, 255, 255, 0.96);
    color: #26342f;
    border-bottom: 1px solid #e8ede9;
    box-shadow: none;
    min-height: 70px;
}

.pwy-drawer {
    background: #f9faf9;
    color: #37453f;
    border-right: 1px solid #e9eeeb;
}

.pwy-content {
    width: 100%;
    max-width: 1120px;
    margin: 0 auto;
    padding: 28px 28px 54px;
    gap: 24px;
}

.pwy-card {
    background: white;
    border: 1px solid #e6ece8;
    border-radius: 24px;
    padding: 22px;
    box-shadow: 0 10px 35px rgba(31, 49, 38, 0.035);
    width: 100%;
}

.pwy-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 16px;
    width: 100%;
}

.pwy-two {
    display: grid;
    grid-template-columns: 1.6fr 1fr;
    gap: 16px;
    width: 100%;
    align-items: start;
}

.pwy-soft {
    background: #e7f2ec;
    border-radius: 18px;
    padding: 18px;
}

.pwy-nav {
    justify-content: flex-start;
    width: 100%;
    border-radius: 13px;
    color: #42564b;
}

.pwy-nav:hover {
    background: #e9f0eb;
}

.pwy-muted {
    color: #829089;
}

.pwy-doc {
    border-bottom: 1px solid #eff2f0;
    padding: 12px 0;
}

.pwy-doc:last-child {
    border-bottom: none;
}

.pwy-path {
    overflow-wrap: anywhere;
    color: #536d61;
    font-size: 13px;
}

@media (max-width: 900px) {
    .pwy-grid, .pwy-two {
        grid-template-columns: 1fr;
    }

    .pwy-content {
        padding: 20px 14px;
    }
}
"""


def recent_count(documents):
    """Count documents imported during the last seven days."""

    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    count = 0

    for document in documents:
        try:
            raw = document["source"]["imported_at"]
            imported = datetime.fromisoformat(
                raw.replace("Z", "+00:00")
            )

            if imported >= cutoff:
                count += 1

        except (KeyError, TypeError, ValueError):
            continue

    return count


def document_item(document):
    """Render one document row."""

    metadata = document.get("metadata", {})

    title = metadata.get("title") or "제목 없음"
    creators = (
        ", ".join(metadata.get("creators") or [])
        or "작성자 미등록"
    )

    kind = document.get("document_type", "unclassified")
    imported = (
        document.get("source", {}).get("imported_at") or ""
    )[:10]

    with ui.row().classes(
        "pwy-doc w-full items-center no-wrap"
    ):
        ui.icon("description").classes(
            "text-xl text-green-700"
        )

        with ui.column().classes("gap-1 min-w-0 grow"):
            ui.label(title).classes(
                "text-sm font-medium"
            ).style("overflow-wrap: anywhere")

            ui.label(
                f"{creators} · {kind} · {imported}"
            ).classes("text-xs pwy-muted")


def metric_card(name, value, icon, note):
    """Render one summary card."""

    with ui.card().classes("pwy-card"):
        with ui.row().classes(
            "w-full justify-between items-center"
        ):
            ui.label(name).classes("text-sm pwy-muted")
            ui.icon(icon).classes(
                "text-xl text-green-700"
            )

        ui.label(str(value)).classes(
            "text-3xl font-semibold mt-2"
        )

        ui.label(note).classes("text-xs pwy-muted")


@ui.page("/")
def home():
    """Create the local workspace for one browser session."""

    ui.add_css(STYLE)

    ui.colors(
        primary="#65917e",
        secondary="#527866",
        accent="#91baa7",
    )

    application = PapersWithYouApp(
    library_root=GUI_LIBRARY_ROOT
    )
    current = {"page": "dashboard"}

    @ui.refreshable
    def content():
        error = None

        try:
            library_root = (
                GUI_LIBRARY_ROOT
                if GUI_LIBRARY_ROOT is not None
                else get_library_root()
            )
            documents = application.list_documents(limit=1000)
        except Exception as exc:
            library_root = "경로를 읽지 못했습니다."
            documents = []
            error = f"{type(exc).__name__}: {exc}"

        with ui.column().classes("pwy-content"):
            with ui.row().classes(
                "w-full justify-between items-center"
            ):
                with ui.column().classes("gap-1"):
                    heading = {
                        "dashboard": "Overview",
                        "library": "My Library",
                        "settings": "Settings",
                    }[current["page"]]

                    ui.label(heading).classes(
                        "text-3xl font-semibold"
                    )

                    ui.label(
                        "Your local knowledge workspace"
                    ).classes("text-sm pwy-muted")

                ui.button(
                    "새로고침",
                    icon="refresh",
                    on_click=content.refresh,
                ).props("outline no-caps").classes(
                    "rounded-xl"
                )

            if error:
                with ui.card().classes("pwy-card"):
                    ui.label(
                        "라이브러리를 읽지 못했습니다."
                    ).classes("text-red-700 font-medium")
                    ui.label(error).classes(
                        "text-sm"
                    ).style("overflow-wrap: anywhere")
                return

            if current["page"] == "dashboard":
                with ui.element("div").classes("pwy-grid"):
                    count = (
                        f"{len(documents)}+"
                        if len(documents) == 1000
                        else len(documents)
                    )

                    metric_card(
                        "등록된 문서",
                        count,
                        "folder_open",
                        "최대 1,000개 조회 기준",
                    )

                    metric_card(
                        "최근 7일 추가",
                        recent_count(documents),
                        "schedule",
                        "최근 등록일 기준",
                    )

                    metric_card(
                        "문서 유형",
                        len({
                            doc["document_type"]
                            for doc in documents
                        }),
                        "category",
                        "등록된 문서 기준",
                    )

                with ui.element("div").classes("pwy-two"):
                    with ui.card().classes("pwy-card"):
                        ui.label(
                            "Recent Documents"
                        ).classes("text-lg font-semibold")

                        if not documents:
                            ui.label(
                                "아직 등록된 문서가 없습니다.."
                            ).classes(
                                "text-sm pwy-muted mt-3"
                            )

                        for document in documents[:5]:
                            document_item(document)

                        ui.button(
                            "전체 문서 보기",
                            icon="arrow_forward",
                            on_click=lambda: navigate("library"),
                        ).props("flat no-caps").classes(
                            "mt-3"
                        )

                    with ui.card().classes("pwy-card"):
                        ui.label(
                            "Quick Access"
                        ).classes("text-lg font-semibold")

                        with ui.column().classes(
                            "w-full gap-2 mt-2"
                        ):
                            ui.button(
                                "문서 목록 열기",
                                icon="library_books",
                                on_click=lambda: navigate("library"),
                            ).props("outline no-caps").classes(
                                "w-full rounded-xl"
                            )

                            ui.button(
                                "저장 경로 확인",
                                icon="settings",
                                on_click=lambda: navigate("settings"),
                            ).props("outline no-caps").classes(
                                "w-full rounded-xl"
                            )

                        with ui.element("div").classes(
                            "pwy-soft mt-3"
                        ):
                            ui.label(
                                "Local-first"
                            ).classes("font-medium")

                            ui.label(
                                "문서 메타데이터는 로컬 SQLite에서 읽어옵니다.."
                            ).classes("text-sm")

            elif current["page"] == "library":
                with ui.card().classes("pwy-card"):
                    ui.label("Documents").classes(
                        "text-lg font-semibold"
                    )

                    if not documents:
                        ui.label(
                            "아직 등록된 문서가 없습니다.. "
                            "파일 추가 기능은 다음 단계에서 연결할것 입니다."
                        ).classes("text-sm pwy-muted mt-3")

                    for document in documents:
                        document_item(document)

                    if len(documents) == 1000:
                        ui.label(
                            "목록은 최대 1,000개까지만 표시해."
                        ).classes("text-xs pwy-muted")

            else:
                with ui.card().classes("pwy-card"):
                    ui.label(
                        "Library Location"
                    ).classes("text-lg font-semibold")

                    ui.label(
                        str(library_root)
                    ).classes("pwy-path mt-3")

                    ui.label(
                        "GUI에서 저장 경로를 변경하는 기능은 "
                        "아직 없어. 현재 설정만 보여주고 있어."
                    ).classes("text-sm pwy-muted mt-2")

    def navigate(page):
        current["page"] = page
        content.refresh()

    with ui.header().classes(
        "pwy-header items-center px-6"
    ):
        ui.icon("auto_stories").classes(
            "text-2xl text-green-700"
        )

        ui.label("Papers With You").classes(
            "text-lg font-semibold ml-2"
        )

        ui.space()

        ui.label("PRIVATE · LOCAL").classes(
            "text-xs pwy-muted"
        )

    with ui.left_drawer(value=True).classes(
        "pwy-drawer"
    ).style("width: 236px"):
        with ui.column().classes(
            "w-full gap-2 pt-6 px-3"
        ):
            ui.label("WORKSPACE").classes(
                "text-xs pwy-muted tracking-widest mb-3"
            )

            pages = (
                ("dashboard", "Overview", "space_dashboard"),
                ("library", "My Library", "folder_open"),
                ("settings", "Settings", "settings"),
            )

            for key, label, icon in pages:
                ui.button(
                    label,
                    icon=icon,
                    on_click=lambda k=key: navigate(k),
                ).props("flat no-caps").classes(
                    "pwy-nav"
                )

    content()



if __name__ == "__main__":
    import argparse
    from multiprocessing import freeze_support

    freeze_support()

    parser = argparse.ArgumentParser(
        description="Launch Papers With You"
    )

    parser.add_argument(
        "--browser",
        action="store_true",
        help="Use a browser instead of the native window",
    )

    parser.add_argument(
        "--library-root",
        type=Path,
        default=None,
        help="Override the library path for this launch",
    )

    args = parser.parse_args()

    if args.library_root is not None:
        candidate = args.library_root.expanduser()

        if not candidate.is_absolute():
            parser.error(
                "--library-root requires an absolute path"
            )

        GUI_LIBRARY_ROOT = candidate.resolve()

    ui.run(
        native=not args.browser,
        window_size=(1400, 900),
        fullscreen=False,
        host="127.0.0.1",
        port=8080,
        reload=False,
        show=args.browser,
        title="Papers With You",
        favicon="📚",
    )


