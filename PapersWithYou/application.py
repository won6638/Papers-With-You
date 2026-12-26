"""UI-independent synchronous application API for Papers With You.

Use in a NiceGUI worker via run.io_bound. No GUI or CLI dependencies.
"""
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from collections.abc import Mapping, Sequence
import json

from .arxiv import search as arxiv_search
from .model import Profile, atomic_json, digest
from .net import Client, file_lock
from .service import collect
from .store import Run, Store
from .documents.repository import DocumentRepository
from .documents.pdf_text import extract_pdf_content
from .projects.repository import ProjectRepository
from .documents.settings import get_library_root

from .documents.auto_register import register_arxiv_run
from .documents.local_import import (
    import_local_pdf as import_local_pdf_into_repository,
)
from .documents.collection_repository import (
    CollectionRepository,
)
from .documents.revised_import import (
    import_revised_pdf as import_revised_pdf_into_repository,
)



class _ObservedRun(Run):
    def __init__(self, store, kind, callback, profile_hash='', existing=None):
        self._callback = callback
        super().__init__(store, kind, profile_hash, existing)

    def emit(self, event, **values):
        super().emit(event, **values)
        if self._callback is not None:
            try:
                self._callback({'event': event, 'run_id': self.id,
                                'session_id': self.session, **values})
            except Exception:
                # Observation must never make a persisted job fail.
                pass


@contextmanager
def _store(root):
    with file_lock(root / '.store.lock'):
        db = Store(root)
        try:
            yield db
        finally:
            db.close()


class PapersWithYouApp:
    """One instance may be used by a GUI, but calls are synchronous.

    Optional on_event callback runs on the calling worker thread; it must
    marshal updates to the GUI event loop. Do not run concurrent jobs against
    the same output directory: the engine serializes them with a file lock.
    """


    def __init__(
        self,
        app_dir=None,
        output_dir=None,
        on_event=None,
        *,
        library_root=None,
        settings_path=None,
    ):
        self.app_dir = Path(
            app_dir or Path(__file__).resolve().parent.parent
        ).resolve()

        self.output_dir = (
            Path(output_dir).expanduser().resolve()
            if output_dir is not None
            else None
        )

        self.on_event = on_event

        # An explicit library root overrides the saved user setting.
        if library_root is not None:
            candidate = Path(library_root).expanduser()

            if not candidate.is_absolute():
                raise ValueError(
                    'library_root must be an absolute path'
                )

            self.library_root = candidate.resolve()
        else:
            self.library_root = None

        self.settings_path = (
            Path(settings_path).expanduser().resolve()
            if settings_path is not None
            else None
        )


    def _profile_path(self, path=None):
        return (Path(path).expanduser().resolve() if path is not None
                else self.app_dir / 'profiles' / 'default.json')

    def _read_profile(self, value):
        if isinstance(value, Profile):
            return value.validate(), None
        if isinstance(value, Mapping):
            return Profile(**dict(value)).validate(), None
        if isinstance(value, (str, Path)):
            source = self._profile_path(value)
            return Profile.load(source), source
        raise TypeError('profile must be a Profile, dict, or JSON path')

    def _root(self, profile=None, profile_path=None, output_dir=None):
        if output_dir is not None:
            return Path(output_dir).expanduser().resolve()
        if self.output_dir is not None:
            return self.output_dir
        if profile is not None and profile.output_dir:
            root = Path(profile.output_dir).expanduser()
            if not root.is_absolute():
                root = (profile_path.parent if profile_path else self.app_dir) / root
            return root.resolve()
        return (self.app_dir / 'downloads').resolve()

    @staticmethod
    def _require_run(db, run_id):
        if not isinstance(run_id, str) or not run_id:
            raise ValueError('run_id must be a nonempty string')
        row = db.db.execute('SELECT id, kind, status, started, finished '
                            'FROM runs WHERE id=?', (run_id,)).fetchone()
        if row is None:
            raise ValueError('Unknown run ID')
        return row

    @staticmethod
    def _handle_failure(run, error):
        if run is not None:
            try:
                run.emit('operation_failed', reason=type(error).__name__)
                run.finish('interrupted' if isinstance(error, KeyboardInterrupt) else 'failed')
            except Exception:
                pass

    def save_profile(self, profile, path=None):
        """Profile/dict -> {'path': str, 'profile': dict}; atomic JSON write."""
        data, _ = self._read_profile(profile)
        target = self._profile_path(path)
        data.save(target)
        return {'path': str(target), 'profile': asdict(data)}

    def load_profile(self, path=None):
        """JSON profile path -> validated dict."""
        return asdict(Profile.load(self._profile_path(path)))

    def search(self, profile, *, output_dir=None):
        """Profile/dict/path -> preview dict. No PDF downloads, no prompts."""
        p, source = self._read_profile(profile)
        root = self._root(p, source, output_dir)
        with _store(root) as db:
            job = None
            try:
                job = _ObservedRun(db, 'search', self.on_event, digest(asdict(p)))
                p.save(job.directory / 'profile.json')
                client = Client(job.emit, p.contact)
                with job.stage('search'):
                    papers, total = arxiv_search(p, client, job.directory, job.emit)
                db.add(job.id, papers)
                atomic_json(job.directory / 'candidates.json', {
                    'schema_version': 1, 'provider': 'arxiv',
                    'reported_total': total, 'bounded_rescan': True,
                    'potentially_truncated': total > len(papers),
                    'papers': [paper.data() for paper in papers],
                })
                job.finish('preview')
                return {
                    'run_id': job.id, 'output_dir': str(root), 'status': 'preview',
                    'reported_total': total, 'potentially_truncated': total > len(papers),
                    'candidates': [{'position': i, **paper.data()}
                                   for i, paper in enumerate(papers, 1)],
                }
            except BaseException as exc:
                self._handle_failure(job, exc)
                raise


    def download(self, run_id, positions, *, output_dir=None):
        """Download approved papers and register valid PDFs."""

        if (
            isinstance(positions, (str, bytes))
            or not isinstance(positions, Sequence)
        ):
            raise TypeError(
                'positions must be a sequence of 1-based integers'
            )

        if not positions or any(
            type(n) is not int for n in positions
        ):
            raise ValueError(
                'positions must contain 1-based integers'
            )

        root = self._root(output_dir=output_dir)

        with _store(root) as db:
            self._require_run(db, run_id)

            jobs = db.jobs(run_id)
            allowed = {row['position'] for row in jobs}

            if any(n not in allowed for n in positions):
                raise ValueError('Selection out of range')

            p = Profile.load(
                root / 'runs' / run_id / 'profile.json'
            )

            job = None

            try:
                job = _ObservedRun(
                    db,
                    'download',
                    self.on_event,
                    digest(asdict(p)),
                    existing=run_id,
                )

                db.select(
                    run_id,
                    sorted(set(positions)),
                )

                client = Client(job.emit, p.contact)

                with job.stage('collection'):
                    failures = collect(db, job, client, p)

                result = self._complete(root, job, failures)

            except BaseException as exc:
                self._handle_failure(job, exc)
                raise

        # The arXiv store lock has now been released.
        result["library_registration"] = (
            self._register_completed_run(root, run_id)
        )

        return result



    def resume(self, run_id, *, output_dir=None):
        """Resume collection and register validated PDFs."""

        root = self._root(output_dir=output_dir)

        with _store(root) as db:
            self._require_run(db, run_id)

            if not any(
                row['selected'] for row in db.jobs(run_id)
            ):
                raise ValueError(
                    'No approved papers in run'
                )

            p = Profile.load(
                root / 'runs' / run_id / 'profile.json'
            )

            job = None

            try:
                job = _ObservedRun(
                    db,
                    'resume',
                    self.on_event,
                    digest(asdict(p)),
                    existing=run_id,
                )

                client = Client(job.emit, p.contact)

                with job.stage('collection'):
                    failures = collect(db, job, client, p)

                result = self._complete(root, job, failures)

            except BaseException as exc:
                self._handle_failure(job, exc)
                raise

        result["library_registration"] = (
            self._register_completed_run(root, run_id)
        )

        return result


    @staticmethod
    def _complete(root, job, failures):
        summary = job.finish('partial' if failures else 'complete')
        return {'run_id': job.id, 'session_id': job.session,
                'output_dir': str(root), 'status': summary['status'],
                'summary': summary}

    def list_runs(self, limit=20, *, output_dir=None):
        """Return recent run objects. No database -> empty list."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('limit must be an integer from 1 to 100')
        root = self._root(output_dir=output_dir)
        if not (root / 'state.sqlite3').is_file():
            return []
        with _store(root) as db:
            rows = db.db.execute(
                'SELECT id, kind, status, started, finished FROM runs '
                'ORDER BY started DESC LIMIT ?', (limit,)).fetchall()
            return [dict(row) for row in rows]

    def get_run(self, run_id, *, output_dir=None):
        """Return run with paper metadata, selection/state and existing PDFs."""
        root = self._root(output_dir=output_dir)
        if not (root / 'state.sqlite3').is_file():
            raise ValueError('Unknown run ID')
        with _store(root) as db:
            row = self._require_run(db, run_id)
            jobs = []
            for item in db.jobs(run_id):
                paper = json.loads(item['metadata'])
                artifact = db.artifact(item['key'])
                path = None
                if artifact is not None:
                    candidate = root / artifact['path']
                    if candidate.is_file():
                        path = str(candidate)
                jobs.append({
                    'position': item['position'], 'selected': bool(item['selected']),
                    'status': item['status'], 'reason': item['reason'],
                    'paper': paper, 'pdf_path': path,
                })
            return {'run_id': run_id, 'output_dir': str(root),
                    **dict(row), 'jobs': jobs}

    def _document_root(self):
        """Resolve the current managed document library location."""

        if self.library_root is not None:
            return self.library_root

        return get_library_root(
            settings_path=self.settings_path
        )


    def import_local_pdf(self, pdf_path):
        """Import a local PDF into the configured library."""

        if not isinstance(pdf_path, (str, Path)):
            raise TypeError(
                "pdf_path must be a string or Path"
            )

        with DocumentRepository(
            self._document_root()
        ) as repo:
            return import_local_pdf_into_repository(
                repo,
                pdf_path,
            )


    def list_documents(
        self,
        limit=100,
        *,
        include_deleted=False,
    ):
        """Return document dictionaries for the GUI or other clients."""

        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError(
                'limit must be an integer in 1..1000'
            )

        root = self._document_root()

        # Reading an empty library must not create a new database.
        if not (root / 'library.sqlite3').is_file():
            return []

        with DocumentRepository(root) as repo:
            documents = repo.list_documents(
                limit=limit,
                include_deleted=include_deleted,
            )

            return [
                document.to_dict()
                for document in documents
            ]

    def get_document(
        self,
        document_id,
        *,
        include_deleted=False,
    ):
        """Return one document dictionary, or None if not found."""

        if not isinstance(document_id, str) or not document_id:
            raise ValueError(
                'document_id must be a nonempty string'
            )

        root = self._document_root()

        if not (root / 'library.sqlite3').is_file():
            return None

        with DocumentRepository(root) as repo:
            document = repo.get(
                document_id,
                include_deleted=include_deleted,
            )

            if document is None:
                return None

            return document.to_dict()

    def extract_document_text(
        self,
        document_id,
        *,
        include_bookmarks=False,
        infer_headings=False,
    ):
        """Extract one version without saving the result."""

        if (
            not isinstance(document_id, str)
            or not document_id.strip()
        ):
            raise ValueError(
                "문서 ID를 입력해 주세요."
            )

        root = self._document_root()

        if not (root / "library.sqlite3").is_file():
            raise FileNotFoundError(
                "문서 라이브러리를 찾을 수 없습니다."
            )

        with DocumentRepository(root) as repo:
            document = repo.get(document_id)

            if document is None:
                raise KeyError(
                    "문서를 찾을 수 없거나 삭제된 문서입니다."
                )

            version = repo.get_version_info(
                document_id
            )

            if version is None:
                raise RuntimeError(
                    "문서 버전 정보가 없습니다."
                )

        content = extract_pdf_content(
            root,
            document,
            include_bookmarks=include_bookmarks,
            infer_headings=infer_headings,
        )

        return {
            "document_id": document_id,
            "family_id": version["family_id"],
            "version_number": version["version_number"],
            "sha256": document.file.sha256,
            **content,
        }

    def update_document_metadata(
        self,
        document_id,
        field,
        value,
        *,
        method='user',
        evidence=None,
    ):
        """Update document metadata with provenance tracking."""

        root = self._document_root()

        if not (root / 'library.sqlite3').is_file():
            raise KeyError(
                f'No document library: {root}'
            )

        with DocumentRepository(root) as repo:
            return repo.update_metadata(
                document_id,
                field,
                value,
                method=method,
                evidence=evidence,
            )

    def delete_document(self, document_id):
        """Logically delete a document without removing its file."""

        root = self._document_root()

        if not (root / 'library.sqlite3').is_file():
            return False

        with DocumentRepository(root) as repo:
            return repo.soft_delete(document_id)

    def restore_document(self, document_id):
        """Restore a logically deleted document."""

        root = self._document_root()

        if not (root / 'library.sqlite3').is_file():
            return False

        with DocumentRepository(root) as repo:
            return repo.restore(document_id)


    def _register_completed_run(self, root, run_id):
        """Isolate library failures from the arXiv download result."""

        try:
            return register_arxiv_run(
                download_root=root,
                run_id=run_id,
                library_root=self._document_root(),
            )

        except Exception as error:
            return {
                "imported": [],
                "duplicate": [],
                "restored": [],
                "failed": [{
                    "paper_key": None,
                    "error_type": type(error).__name__,
                    "reason": str(error),
                }],
            }

    def list_collections(self):
        with DocumentRepository(self._document_root()) as repo:
            return CollectionRepository(
                repo
            ).list_collections()

    def create_collection(
        self,
        name,
        *,
        document_type=None,
        tag=None,
    ):
        with DocumentRepository(self._document_root()) as repo:
            return CollectionRepository(repo).create_collection(
                name,
                document_type=document_type,
                tag=tag,
            )

    def list_collection_documents(
        self,
        collection_id,
        *,
        limit=1000,
    ):
        with DocumentRepository(self._document_root()) as repo:
            documents = CollectionRepository(
                repo
            ).list_documents(
                collection_id,
                limit=limit,
            )

            return [
                document.to_dict()
                for document in documents
            ]

    def collections_for_document(self, document_id):
        with DocumentRepository(self._document_root()) as repo:
            return CollectionRepository(
                repo
            ).collections_for_document(document_id)

    def add_document_to_collection(
        self,
        collection_id,
        document_id,
    ):
        with DocumentRepository(self._document_root()) as repo:
            CollectionRepository(repo).add_document(
                collection_id, document_id
            )

    def remove_document_from_collection(
        self,
        collection_id,
        document_id,
    ):
        with DocumentRepository(self._document_root()) as repo:
            CollectionRepository(repo).remove_document(
                collection_id, document_id
            )

    def reset_collection_membership(
        self,
        collection_id,
        document_id,
    ):
        with DocumentRepository(self._document_root()) as repo:
            CollectionRepository(repo).reset_override(
                collection_id, document_id
            )

    def rename_collection(self, collection_id, name):
        with DocumentRepository(self._document_root()) as repo:
            CollectionRepository(repo).rename_collection(
                collection_id, name
            )

    def set_collection_rule(
        self,
        collection_id,
        *,
        document_type=None,
        tag=None,
    ):
        with DocumentRepository(self._document_root()) as repo:
            CollectionRepository(repo).set_rule(
                collection_id,
                document_type=document_type,
                tag=tag,
            )

    def delete_collection(self, collection_id):
        with DocumentRepository(self._document_root()) as repo:
            CollectionRepository(repo).delete_collection(
                collection_id
            )

    def get_document_version_info(self, document_id):
        with DocumentRepository(self._document_root()) as repo:
            return repo.get_version_info(document_id)

    def list_document_versions(self, document_id):
        with DocumentRepository(self._document_root()) as repo:
            return repo.list_document_versions(document_id)


    # Foundation-3A: Project Application API.

    def create_project(
        self,
        name,
        *,
        description="",
        auto_latest=True,
    ):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).create_project(
                name,
                description=description,
                auto_latest=auto_latest,
            )

    def list_projects(self):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).list_projects()

    def get_project(self, project_id):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).get_project(
                project_id
            )

    def set_project_auto_latest(self, project_id, enabled):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).set_auto_latest(
                project_id, enabled
            )

    def complete_project(self, project_id):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).complete_project(
                project_id
            )

    def reopen_project(self, project_id):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).reopen_project(
                project_id
            )

    def add_project_document(self, project_id, document_id):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).add_document(
                project_id, document_id
            )

    def list_project_document_references(self, project_id):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).list_document_references(
                project_id
            )

    def get_project_document_reference(
        self,
        project_id,
        family_id,
    ):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).get_document_reference(
                project_id, family_id
            )

    def select_project_document_version(
        self,
        project_id,
        family_id,
        document_id,
    ):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).select_version(
                project_id,
                family_id,
                document_id,
            )

    def pin_project_document(self, project_id, family_id):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).pin_document(
                project_id, family_id
            )

    def unpin_project_document(self, project_id, family_id):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).unpin_document(
                project_id, family_id
            )

    def remove_project_document(self, project_id, family_id):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).remove_document(
                project_id, family_id
            )

    def update_project_details(
        self,
        project_id,
        *,
        name,
        description,
    ):
        with DocumentRepository(
            self._document_root()
        ) as repo:
            return ProjectRepository(
                repo
            ).update_project_details(
                project_id,
                name=name,
                description=description,
            )

    def create_requirement(
        self,
        project_id,
        title,
        *,
        description="",
        completion_criteria="",
    ):
        with DocumentRepository(
            self._document_root()
        ) as repo:
            return ProjectRepository(
                repo
            ).create_requirement(
                project_id,
                title,
                description=description,
                completion_criteria=completion_criteria,
            )

    def get_requirement(
        self,
        project_id,
        requirement_id,
    ):
        with DocumentRepository(
            self._document_root()
        ) as repo:
            return ProjectRepository(
                repo
            ).get_requirement(
                project_id,
                requirement_id,
            )

    def list_requirements(
        self,
        project_id,
        *,
        include_archived=False,
    ):
        with DocumentRepository(
            self._document_root()
        ) as repo:
            return ProjectRepository(
                repo
            ).list_requirements(
                project_id,
                include_archived=include_archived,
            )

    def update_requirement(
        self,
        project_id,
        requirement_id,
        *,
        title=None,
        description=None,
        completion_criteria=None,
        status=None,
    ):
        with DocumentRepository(
            self._document_root()
        ) as repo:
            return ProjectRepository(
                repo
            ).update_requirement(
                project_id,
                requirement_id,
                title=title,
                description=description,
                completion_criteria=completion_criteria,
                status=status,
            )

    def add_requirement_document(
        self,
        project_id,
        requirement_id,
        family_id,
    ):
        with DocumentRepository(
            self._document_root()
        ) as repo:
            return ProjectRepository(
                repo
            ).add_requirement_document(
                project_id,
                requirement_id,
                family_id,
            )

    def list_requirement_documents(
        self,
        project_id,
        requirement_id,
    ):
        with DocumentRepository(
            self._document_root()
        ) as repo:
            return ProjectRepository(
                repo
            ).list_requirement_documents(
                project_id,
                requirement_id,
            )

    def remove_requirement_document(
        self,
        project_id,
        requirement_id,
        family_id,
    ):
        with DocumentRepository(
            self._document_root()
        ) as repo:
            return ProjectRepository(
                repo
            ).remove_requirement_document(
                project_id,
                requirement_id,
                family_id,
            )


    def list_project_events(self, project_id, *, limit=100):
        with DocumentRepository(self._document_root()) as repo:
            return ProjectRepository(repo).list_events(
                project_id,
                limit=limit,
            )



    def import_revised_pdf(
        self,
        parent_document_id,
        pdf_path,
        *,
        change_note,
    ):
        """Register a revised PDF as a new document version."""

        with DocumentRepository(self._document_root()) as repo:
            return import_revised_pdf_into_repository(
                repo,
                parent_document_id,
                pdf_path,
                change_note=change_note,
            )
