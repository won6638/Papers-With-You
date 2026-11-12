
"""Versioned, JSON-serializable metadata for a local document."""

from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from uuid import uuid4
import json
import re

from ..model import atomic_json


DOCUMENT_TYPES = {
    'unclassified',
    'research_paper',
    'ebook',
    'technical_document',
    'official_document',
    'personal_document',
    'other',
}

METADATA_METHODS = {
    'filename',
    'embedded',
    'provider',
    'local_ai',
    'user',
}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


@dataclass
class FileRecord:
    original_name: str
    stored_path: str
    format: str
    sha256: str
    size_bytes: int


@dataclass
class SourceRecord:
    kind: str
    reference: str | None = None
    imported_at: str = field(default_factory=utc_now)


@dataclass
class DocumentMetadata:
    title: str
    creators: list[str] = field(default_factory=list)
    publisher: str | None = None
    issued_at: str | None = None
    language: str | None = None
    identifiers: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    description: str | None = None


@dataclass
class Document:
    document_id: str
    document_type: str
    file: FileRecord
    source: SourceRecord
    metadata: DocumentMetadata

    provenance: dict[str, dict] = field(default_factory=dict)

    processing: dict[str, str] = field(default_factory=lambda: {
        'metadata': 'pending',
        'text': 'pending',
        'index': 'not_indexed',
    })

    schema_version: int = 1
    schema: str = 'paperswithyou.document'

    @classmethod
    def new(
        cls,
        original_name,
        sha256,
        size_bytes,
        *,
        document_type='unclassified',
        title=None,
        source_kind='local_import',
        source_ref=None,
    ):
        """Create a record only; do not copy the actual file."""

        document_id = 'doc-' + uuid4().hex

        extension = (
            Path(original_name).suffix.lower().lstrip('.') or 'bin'
        )

        record = cls(
            document_id=document_id,
            document_type=document_type,

            file=FileRecord(
                original_name,
                f'documents/{document_id}/original.{extension}',
                extension,
                sha256,
                size_bytes,
            ),

            source=SourceRecord(source_kind, source_ref),

            metadata=DocumentMetadata(
                title=title or Path(original_name).stem
            ),

            provenance={
                'title': {
                    'method': (
                        'provider'
                        if title and source_kind == 'arxiv'
                        else 'embedded'
                        if title
                        else 'filename'
                    ),
                    'evidence': None,
                }
            },
        )

        return record.validate()

    def validate(self):
        if (
            self.schema != 'paperswithyou.document'
            or type(self.schema_version) is not int
            or self.schema_version != 1
        ):
            raise ValueError('Unsupported document schema')

        if not re.fullmatch(
            r'doc-[0-9a-f]{32}',
            self.document_id,
        ):
            raise ValueError('Invalid document ID')

        if self.document_type not in DOCUMENT_TYPES:
            raise ValueError('Invalid document type')

        if (
            not isinstance(self.file.original_name, str)
            or not self.file.original_name
            or any(
                c in self.file.original_name
                for c in ('/', '\\', '\x00')
            )
        ):
            raise ValueError('Invalid original filename')

        path = self.file.stored_path
        parts = path.split('/') if isinstance(path, str) else []

        if (
            len(parts) != 3
            or parts[:2] != ['documents', self.document_id]
            or any(p in ('', '.', '..') for p in parts)
            or any(c in path for c in ('\\', ':', '\x00'))
            or PurePosixPath(path).is_absolute()
        ):
            raise ValueError('Unsafe document storage path')

        if (
            not isinstance(self.file.format, str)
            or not re.fullmatch(
                r'[a-z0-9]{1,16}',
                self.file.format,
            )
        ):
            raise ValueError('Invalid file format')

        if (
            not isinstance(self.file.sha256, str)
            or not re.fullmatch(
                r'[0-9a-f]{64}',
                self.file.sha256,
            )
        ):
            raise ValueError('Invalid SHA-256')

        if (
            type(self.file.size_bytes) is not int
            or self.file.size_bytes < 0
        ):
            raise ValueError('Invalid file size')

        if self.source.kind not in {'local_import', 'arxiv'}:
            raise ValueError('Invalid source kind')

        if (
            self.source.reference is not None
            and not isinstance(self.source.reference, str)
        ):
            raise ValueError('Invalid source reference')

        try:
            imported = datetime.fromisoformat(
                self.source.imported_at.replace('Z', '+00:00')
            )
            if imported.tzinfo is None:
                raise ValueError
        except (AttributeError, ValueError, TypeError) as error:
            raise ValueError('Invalid import timestamp') from error

        meta = self.metadata

        if (
            not isinstance(meta.title, str)
            or not meta.title.strip()
            or len(meta.title) > 500
        ):
            raise ValueError('Invalid title')

        for name in ('creators', 'tags'):
            value = getattr(meta, name)

            if (
                not isinstance(value, list)
                or not all(
                    isinstance(x, str) and x.strip()
                    for x in value
                )
            ):
                raise ValueError(f'Invalid {name}')

        if (
            not isinstance(meta.identifiers, dict)
            or not all(
                isinstance(k, str) and isinstance(v, str)
                for k, v in meta.identifiers.items()
            )
        ):
            raise ValueError('Invalid identifiers')

        for name in (
            'publisher',
            'issued_at',
            'language',
            'description',
        ):
            value = getattr(meta, name)

            if value is not None and not isinstance(value, str):
                raise ValueError(f'Invalid {name}')

        permitted = {
            f.name for f in fields(DocumentMetadata)
        }

        if not isinstance(self.provenance, dict):
            raise ValueError('Invalid provenance')

        for name, info in self.provenance.items():
            if (
                name not in permitted
                or not isinstance(info, dict)
                or info.get('method') not in METADATA_METHODS
                or (
                    info.get('evidence') is not None
                    and not isinstance(info.get('evidence'), str)
                )
            ):
                raise ValueError('Invalid metadata provenance')

        if (
            not isinstance(self.processing, dict)
            or not all(
                isinstance(k, str) and isinstance(v, str)
                for k, v in self.processing.items()
            )
        ):
            raise ValueError('Invalid processing state')

        return self

    def update_metadata(
        self,
        name,
        value,
        *,
        method,
        evidence=None,
    ):
        """A prior user override cannot be overwritten by automation."""

        allowed = {
            f.name for f in fields(DocumentMetadata)
        }

        if name not in allowed or method not in METADATA_METHODS:
            raise ValueError('Invalid metadata update')

        if (
            self.provenance.get(name, {}).get('method') == 'user'
            and method != 'user'
        ):
            return False

        previous = getattr(self.metadata, name)

        setattr(self.metadata, name, value)

        try:
            self.validate()

            if (
                evidence is not None
                and not isinstance(evidence, str)
            ):
                raise ValueError('Invalid evidence')

        except (ValueError, TypeError):
            setattr(self.metadata, name, previous)
            raise

        self.provenance[name] = {
            'method': method,
            'evidence': evidence,
        }

        return True

    def to_dict(self):
        return asdict(self.validate())

    @classmethod
    def from_dict(cls, data):
        obj = cls(
            document_id=data['document_id'],
            document_type=data['document_type'],
            file=FileRecord(**data['file']),
            source=SourceRecord(**data['source']),
            metadata=DocumentMetadata(**data['metadata']),

            provenance=data.get('provenance', {}),

            processing=data.get('processing', {
                'metadata': 'pending',
                'text': 'pending',
                'index': 'not_indexed',
            }),

            schema_version=data.get('schema_version', 0),
            schema=data.get('schema', ''),
        )

        return obj.validate()

    def save(self, path):
        atomic_json(path, self.to_dict())

    @classmethod
    def load(cls, path):
        return cls.from_dict(
            json.loads(
                Path(path).read_text(encoding='utf-8')
            )
        )
