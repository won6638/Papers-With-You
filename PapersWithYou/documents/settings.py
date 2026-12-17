
"""Persist the root directory for the managed document library."""

from contextlib import closing
from pathlib import Path
from urllib.parse import quote
import json
import sqlite3

from ..model import atomic_json
from .repository import DocumentRepository


def _settings_path(settings_path=None) -> Path:
    if settings_path is None:
        return Path.home() / '.PapersWithYou' / 'settings.json'

    return Path(settings_path).expanduser().resolve()


def get_library_root(*, settings_path=None) -> Path:
    """Read the configured library location."""

    config = _settings_path(settings_path)

    if not config.exists():
        return (config.parent / 'library').resolve()

    data = json.loads(
        config.read_text(encoding='utf-8')
    )

    if (
        not isinstance(data, dict)
        or data.get('schema_version') != 1
    ):
        raise ValueError('Unsupported settings schema')

    raw = data.get('library_root')

    if not isinstance(raw, str) or not raw.strip():
        raise ValueError('Invalid library_root setting')

    path = Path(raw).expanduser()

    if not path.is_absolute():
        raise ValueError('library_root must be absolute')

    return path.resolve()



def _contains_library_data(root: Path) -> bool:
    """Return True if a library is populated or not safely recognizable."""

    if not root.exists():
        return False

    if not root.is_dir():
        return True

    allowed = {'library.sqlite3', 'documents'}

    # Unknown files must not be silently ignored.
    if any(p.name not in allowed for p in root.iterdir()):
        return True

    documents = root / 'documents'

    if documents.exists():
        if not documents.is_dir():
            return True

        if any(documents.iterdir()):
            return True

    db_path = root / 'library.sqlite3'

    if not db_path.exists():
        return False

    if not db_path.is_file():
        return True

    uri = (
        'file:'
        + quote(db_path.resolve().as_posix(), safe='/:')
        + '?mode=ro'
    )

    try:
        with closing(
            sqlite3.connect(uri, uri=True, timeout=2)
        ) as conn:

            version = conn.execute(
                'PRAGMA user_version'
            ).fetchone()[0]

            if version not in (1, 2, 3, 4, 5, 6):
                 return True

            columns = {
                row[1]
                for row in conn.execute(
                    'PRAGMA table_info(documents)'
                )
            }

            required = {
                'document_id',
                'sha256',
                'payload_json',
                'created_at',
                'updated_at',
                'deleted_at',
            }

            if not required.issubset(columns):
                return True


            row = conn.execute(
                'SELECT 1 FROM documents LIMIT 1'
            ).fetchone()

            if row is not None:
                return True

            # Projects may exist without any documents.
            if version >= 4:
                row = conn.execute(
                    'SELECT 1 FROM projects LIMIT 1'
                ).fetchone()

                if row is not None:
                    return True

            return False


    except (sqlite3.Error, OSError):
        return True



def set_library_root(
    new_root,
    *,
    settings_path=None,
) -> Path:
    """Select a new empty directory without migrating existing data."""

    candidate = Path(new_root).expanduser()

    if not candidate.is_absolute():
        raise ValueError(
            'Please provide an absolute library path'
        )

    candidate = candidate.resolve()

    config = _settings_path(settings_path)
    current = get_library_root(settings_path=config)

    if candidate == current:
        return current

    if _contains_library_data(current):
        raise RuntimeError(
            'Current library has data; '
            'a verified migration is required'
        )


    if candidate.exists():
        if (
            not candidate.is_dir()
            or _contains_library_data(candidate)
        ):
            raise ValueError(
                'Destination must be empty or a recognized '
                'empty Papers With You library'
            )
    else:
        candidate.mkdir(
            parents=True,
            exist_ok=False,
        )


    atomic_json(
        config,
        {
            'schema_version': 1,
            'library_root': str(candidate),
        },
    )

    return candidate


def open_document_repository(
    *,
    settings_path=None,
) -> DocumentRepository:
    """Open the Repository at the configured library location."""

    root = get_library_root(settings_path=settings_path)

    return DocumentRepository(root)
