"""Drawings that a project keeps, the settings for them, and the disk space in use.

See docs/adr/011-kept-drawings.md. A drawing belongs to its project and not to a revision, because a
revision never changes and a drawing must be removable. Its original bytes are in
drawings/<project ID>/<digest> below the data folder.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import TypeAdapter, ValidationError

from ves import pictures
from ves.contracts import (
    Amount,
    Asker,
    Drawing,
    DrawingDeleted,
    DrawingList,
    DrawingOutline,
    DrawingPlace,
    DrawingsDeleted,
    DrawingSummary,
    DrawnView,
    FileName,
    PlacedDrawing,
    PlaceDrawing,
    ProjectStorage,
    SetSettings,
    Settings,
    SharedDrawings,
    Storage,
    VehicleConcern,
)
from ves.jobs import JobService, as_text, is_link
from ves.service import (
    CheckedFile,
    DomainError,
    ProjectService,
    in_checkout,
    now,
    older_than_a_day,
    read_revision,
    record_activity,
    stored_name,
)

MAX_BYTES = 64 * 1024 * 1024
MAX_SHOWN_BYTES = 5 * 1024 * 1024  # AI clients refuse larger pictures.
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
NAME, VIEW = TypeAdapter(FileName), TypeAdapter(DrawnView)


def check(kind: TypeAdapter, value: str, message: str):
    try:
        kind.validate_python(value)
    except ValidationError as error:
        raise DomainError("invalid_drawing", message) from error


def is_project_id(name: str) -> bool:
    """A damaged ID must not name another place."""
    try:
        return str(UUID(name)) == name
    except ValueError:
        return False


def media_type(start: bytes) -> str | None:
    if start.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if start.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if start[:4] == b"RIFF" and start[8:12] == b"WEBP":
        return "image/webp"
    return None


@contextlib.contextmanager
def disk_errors():
    try:
        yield
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT, errno.EFBIG):
            raise DomainError("no_space", "The disk is full", 503) from error
        message = "The drawing cannot be read or written now. Another program may use it"
        raise DomainError("drawing_busy", message, 503) from error


@dataclass
class Row:
    sha256: str
    state: str
    name: str
    media_type: str
    size_bytes: int
    added_at: str
    last_used_at: str


@dataclass
class Uses:
    """Which views and outlines of one project name each drawing."""

    views: dict[str, list[str]]
    outlines: dict[str, dict[str, int]]  # Outline name and its latest revision.
    head: int
    unreadable: list[int]

    def state(self, row: Row) -> str:
        if self.unreadable or self.outlines.get(row.sha256):
            return "in_use"
        if self.views.get(row.sha256):
            return "placed"
        return "unused" if older_than_a_day(row.last_used_at) else "recent"


class DrawingService:
    def __init__(self, projects: ProjectService):
        self.projects = projects
        self.root = projects.root / "drawings"
        # Revisions never change, so each is read once.
        self._named: dict[tuple[str, int], dict[str, set[str]]] = {}
        self._lock = threading.Lock()

    # --- Settings --------------------------------------------------------------------------------

    @staticmethod
    def _setting(db, scope: str, name: str) -> tuple[str | None, int]:
        row = db.execute(
            "SELECT value,version FROM settings WHERE scope=? AND name=?", (scope, name)
        ).fetchone()
        return row or (None, 0)

    @staticmethod
    def _set(db, scope: str, name: str, value: str):
        db.execute(
            """INSERT INTO settings VALUES (?,?,?,1) ON CONFLICT(scope,name)
               DO UPDATE SET value=excluded.value,version=version+1""",
            (scope, name, value),
        )

    def _settings(self, db) -> Settings:
        value, version = self._setting(db, "app", "keep_drawings")
        kept = "on_request" if value == "on_request" else "on_load"
        return Settings(keep_drawings=kept, version=version)

    def settings(self) -> Settings:
        with self.projects._connect() as db:
            return self._settings(db)

    def change_settings(self, change: SetSettings) -> Settings:
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._settings(db)
            if current.keep_drawings == change.keep_drawings:  # Also a repeated request.
                return current
            if current.version != change.expected_version:
                raise DomainError(
                    "stale_version", "The settings have changed. Read them again", 409
                )
            self._set(db, "app", "keep_drawings", change.keep_drawings)
            return self._settings(db)

    def _ai_may_see(self, db, project: str) -> bool:
        return self._setting(db, project, "ai_may_see_drawings")[0] == "yes"

    def share(self, project_id: UUID, ai_may_see: bool) -> DrawingList:
        """For the window only. An AI client must not be able to give itself access."""
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._head(db, str(project_id))
            value = "yes" if ai_may_see else "no"
            self._set(db, str(project_id), "ai_may_see_drawings", value)
        return self.list(project_id)

    # --- Reading ---------------------------------------------------------------------------------

    @staticmethod
    def _head(db, project: str) -> int:
        row = db.execute("SELECT revision FROM projects WHERE id=?", (project,)).fetchone()
        if not row:
            raise DomainError("not_found", "Project does not exist", 404)
        return row[0]

    def _names(self, db, project: str, revision: int) -> dict[str, set[str]]:
        """The drawings that the outlines of one revision name."""
        if (found := self._named.get((project, revision))) is None:
            found = defaultdict(set)
            text = read_revision(db, project, revision)
            if '"drawing"' in text:
                for outline in json.loads(text).get("outlines") or ():
                    if drawing := outline.get("drawing"):
                        found[drawing["sha256"]].add(outline["slug"])
            self._named[project, revision] = found
        return found

    def _uses(self, db, project: str) -> Uses:
        head = self._head(db, project)
        uses = Uses(defaultdict(list), defaultdict(dict), head, [])
        for view, digest in db.execute(
            """SELECT view,sha256 FROM drawing_views
               WHERE project_id=? AND sha256 IS NOT NULL ORDER BY view""",
            (project,),
        ):
            uses.views[digest].append(view)
        revisions = db.execute(
            "SELECT revision FROM revision_data WHERE project_id=? ORDER BY revision", (project,)
        ).fetchall()
        with self._lock:
            for (revision,) in revisions:
                try:
                    named = self._names(db, project, revision)
                except (DomainError, ValueError, LookupError, TypeError, AttributeError):
                    uses.unreadable.append(revision)
                    continue
                for digest, slugs in named.items():
                    uses.outlines[digest].update(dict.fromkeys(slugs, revision))
        return uses

    def _rows(self, db, project: str, state: str = "kept") -> tuple[list[Row], int]:
        """The drawings, oldest first, and how many records are damaged."""
        rows, damaged = [], 0
        for *texts, size in db.execute(
            """SELECT CAST(sha256 AS BLOB),CAST(state AS BLOB),CAST(name AS BLOB),
               CAST(media_type AS BLOB),CAST(added_at AS BLOB),CAST(last_used_at AS BLOB),
               size_bytes FROM drawings WHERE project_id=? AND state=? ORDER BY added_at,sha256""",
            (project, state),
        ):
            digest, stored, name, kind, added, used = map(as_text, texts)
            if DIGEST.fullmatch(digest) and (state != "kept" or isinstance(size, int) and kind):
                rows.append(Row(digest, stored, name, kind, size or 0, added, used))
            else:
                damaged += 1
        return rows, damaged

    def _row(self, db, project: str, digest: str) -> Row:
        for row in self._rows(db, project)[0]:
            if row.sha256 == digest:
                return row
        raise DomainError("not_found", "The project keeps no such drawing", 404)

    def _folder(self, project: str) -> Path:
        if not is_project_id(project):
            raise DomainError("unsafe_folder", "This project ID is damaged", 409)
        folder = self.root / project
        if is_link(self.root) or is_link(folder):
            raise DomainError("unsafe_folder", "The folder for drawings must not be a link", 409)
        return folder

    def _path(self, project: str, digest: str) -> Path:
        return self._folder(project) / digest.removeprefix("sha256:")

    def _file(self, project: str, row: Row) -> str:
        try:
            path = self._path(project, row.sha256)
            if is_link(path) or not path.is_file():
                return "missing"
            return "ok" if path.stat().st_size == row.size_bytes else "damaged"
        except (OSError, DomainError):
            return "missing"

    def _view(self, project: str, row: Row, uses: Uses) -> Drawing:
        latest = uses.outlines.get(row.sha256, {})
        return Drawing(
            sha256=row.sha256,
            size_bytes=row.size_bytes,
            added_at=row.added_at,
            last_used_at=row.last_used_at,
            state=uses.state(row),
            file=self._file(project, row),
            name=row.name,
            media_type=row.media_type,
            views=uses.views.get(row.sha256, []),
            outlines=[
                DrawingOutline(slug=slug, latest_revision=n, current=n == uses.head)
                for slug, n in sorted(latest.items())
            ],
        )

    def list(self, project_id: UUID) -> DrawingList:
        project = str(project_id)
        with self.projects._connect() as db:
            uses = self._uses(db, project)
            rows, damaged = self._rows(db, project)
            drawings = []
            for row in rows:
                try:
                    drawings.append(self._view(project, row, uses))
                except ValidationError:
                    damaged += 1
            return DrawingList(
                project_id=project_id,
                ai_may_see=self._ai_may_see(db, project),
                drawings=drawings,
                views=self._places(db, project),
                unreadable_revisions=uses.unreadable,
                unreadable_drawings=damaged,
            )

    def shared(self, project_id: UUID) -> SharedDrawings:
        """The list for an AI client and the command line."""
        found = self.list(project_id)
        fields = DrawingSummary.model_fields
        return SharedDrawings(
            project_id=project_id,
            ai_may_see=found.ai_may_see,
            drawings=[
                DrawingSummary(**{name: getattr(d, name) for name in fields})
                for d in found.drawings
            ],
            details=found if found.ai_may_see else None,
        )

    def open(self, project_id: UUID, digest: str) -> tuple[Drawing, CheckedFile]:
        """The picture, checked against its digest. Close the file."""
        project = str(project_id)
        with self.projects._connect() as db:
            row = self._row(db, project, digest)
            drawing = self._view(project, row, self._uses(db, project))
        path = self._path(project, digest)
        if drawing.file == "missing":
            raise DomainError("drawing_missing", "The file of this drawing is gone", 404)
        with disk_errors():
            stream = path.open("rb")
            try:
                return drawing, CheckedFile(stream, path.name, MAX_BYTES)
            except DomainError as error:
                stream.close()
                raise DomainError(
                    "drawing_damaged", "The file of this drawing changed", 409
                ) from error
            except BaseException:
                stream.close()
                raise

    def show(self, project_id: UUID, digest: str) -> tuple[bytes, str]:
        """The picture for an AI client, only where the person allowed it."""
        self._must_be_shared(project_id)
        drawing, file = self.open(project_id, digest)
        try:
            if file.size_bytes > MAX_SHOWN_BYTES:
                limit = MAX_SHOWN_BYTES // 1024**2
                raise DomainError("drawing_limit", f"The picture is larger than {limit} MiB", 413)
            data = b"".join(file)
        finally:
            file.close()
        self._record_picture("drawing_read", project_id, digest, len(data))
        return data, drawing.media_type

    def _must_be_shared(self, project_id: UUID):
        with self.projects._connect() as db:
            self._check_shared(db, str(project_id))

    def _check_shared(self, db, project: str):
        self._head(db, project)
        if not self._ai_may_see(db, project):
            message = "The person has not shared the drawings of this project with AI clients."
            message += " Only they can do that, in the studio window"
            raise DomainError("drawings_not_shared", message, 403)

    def _record_picture(self, action: str, project_id: UUID, subject: str, size: int):
        """Without a record there is no picture. Nor if the person ended the sharing meanwhile."""
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._check_shared(db, str(project_id))
            record_activity(db, action, "ai", str(project_id), subject, size)

    def show_build(
        self,
        jobs: JobService,
        job_id: UUID,
        view: str,
        about: str = "",
        concern: VehicleConcern | None = None,
    ) -> bytes:
        """A PNG picture of a built vehicle for an AI client. It shows what the drawings show.

        With a concern of the build, its place is marked. `about` are the words to write.
        """
        job = jobs.get(job_id)
        if job.job_type != "vehicle-build":
            raise DomainError("not_a_vehicle_build", f"A job of type {job.job_type} builds no car")
        self._must_be_shared(job.project_id)
        if job.status != "succeeded":
            raise DomainError("no_picture", f"This build has no picture. It is {job.status}", 409)
        file = jobs.artifact(job_id, "vehicle.glb")
        try:
            model = b"".join(file)
        finally:
            file.close()
        parts = (job.report or {}).get("parts")
        parts = [p for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []
        missing = [str(p.get("name")) for p in parts if p.get("built") is False]
        # What the report says of this build. A wheel that a later one makes is no longer named.
        unbuilt = (job.report or {}).get("not_modelled")
        unbuilt = unbuilt if isinstance(unbuilt, list) else []
        unbuilt = [str(p["title"]) for p in unbuilt if isinstance(p, dict) and p.get("title")]
        mark = None
        if concern is not None:
            outline = None
            if concern.box_mm is None and concern.outline is not None:
                design = self.projects.get_project(job.project_id, job.base_revision)
                lines = design.outlines or []
                outline = next((o for o in lines if o.slug == concern.outline), None)
            mark = pictures.mark_of(concern.box_mm, outline, view)
        elif about:
            mark = pictures.Mark("The places of a rule are not marked. get_rule_findings has them.")
        try:
            found = pictures.read(model)
            if not any(re.search(r"wheel|tyre|tire", p.name) for p in found):
                unbuilt.insert(0, "Wheels")
            data = pictures.draw(found, view, missing, about, mark, unbuilt)
        except ImportError as error:
            raise DomainError("cad_missing", "Pictures need the CAD packages", 503) from error
        except pictures.Unreadable as error:
            raise DomainError("no_picture", f"The model cannot be drawn: {error}", 409) from error
        self._record_picture("build_picture_read", job.project_id, str(job_id), len(data))
        return data

    # --- Places ----------------------------------------------------------------------------------

    @staticmethod
    def _places(db, project: str) -> list[PlacedDrawing]:
        found = []
        for view, place, version in db.execute(
            """SELECT view,CAST(place AS BLOB),version FROM drawing_views
               WHERE project_id=? AND sha256 IS NOT NULL ORDER BY view""",
            (project,),
        ):
            with contextlib.suppress(ValueError, TypeError):  # The file stays protected.
                fields = json.loads(place)
                found.append(PlacedDrawing(**fields | {"view": view, "version": version}))
        return found

    @staticmethod
    def _seen(db, project: str, view: str, expected: int | None) -> tuple[str | None, int]:
        """The drawing in the view and the version, if they are what the client saw."""
        row = db.execute(
            "SELECT sha256,version FROM drawing_views WHERE project_id=? AND view=?",
            (project, view),
        ).fetchone()
        digest, version = row or (None, 0)
        if (version if digest else None) != expected:
            message = "Another window has changed this view. Read the drawings again"
            raise DomainError("stale_version", message, 409)
        return digest, version

    @staticmethod
    def _put_down(db, project: str, view: str, digest: str | None, place: str | None, version: int):
        """An empty view keeps its row, so that a version never comes back."""
        db.execute(
            """INSERT INTO drawing_views VALUES (?,?,?,?,?) ON CONFLICT(project_id,view)
               DO UPDATE SET sha256=excluded.sha256,place=excluded.place,
               version=excluded.version""",
            (project, view, digest, place, version),
        )

    @staticmethod
    def _touch(db, project: str, digest: str | None):
        """A drawing that just left a view stays for another day, in case of a mistake."""
        db.execute(
            "UPDATE drawings SET last_used_at=? WHERE project_id=? AND sha256=?",
            (now(), project, digest),
        )

    @staticmethod
    def _check_view(view: str):
        check(VIEW, view, "A view is front, rear, left, right, top or under")

    def place(self, project_id: UUID, view: str, change: PlaceDrawing) -> PlacedDrawing:
        project = str(project_id)
        self._check_view(view)
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._head(db, project)
            self._row(db, project, change.sha256)
            before, version = self._seen(db, project, view, change.expected_version)
            place = DrawingPlace(**change.model_dump(exclude={"expected_version"}))
            self._put_down(db, project, view, place.sha256, place.model_dump_json(), version + 1)
            if before not in (None, place.sha256):
                self._touch(db, project, before)
        return PlacedDrawing(**place.model_dump(), view=view, version=version + 1)

    def clear_view(self, project_id: UUID, view: str, expected_version: int) -> DrawingList:
        """Take the drawing out of a view. The project still keeps it."""
        project = str(project_id)
        self._check_view(view)
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._head(db, project)
            before, version = self._seen(db, project, view, expected_version)
            self._put_down(db, project, view, None, None, version + 1)
            self._touch(db, project, before)
        return self.list(project_id)

    # --- Keeping ---------------------------------------------------------------------------------

    def receive(self, project_id: UUID, digest: str, name: str) -> Incoming:
        """Start to keep a drawing. Its record comes first, so a crash leaves nothing unknown."""
        project = str(project_id)
        if not DIGEST.fullmatch(digest):
            raise DomainError("invalid_drawing", "A digest is sha256: and 64 hexadecimal digits")
        check(NAME, name, "The file name needs 1 to 255 characters")
        if in_checkout(self.root):
            message = "Drawings are not kept in a project folder inside a Git checkout"
            raise DomainError("unsuitable_folder", message, 409)
        folder = self._folder(project)
        with self.projects._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._head(db, project)
            time = now()
            db.execute(
                "INSERT OR IGNORE INTO drawings VALUES (?,?,'saving',?,NULL,NULL,?,?)",
                (project, digest, name, time, time),
            )
        return Incoming(self, project_id, digest, name, folder)

    def _publish(self, incoming: Incoming, kind: str):
        project, digest = str(incoming.project_id), incoming.digest
        path = self._path(project, digest)
        with self.projects._connect() as db, disk_errors():
            db.execute("BEGIN IMMEDIATE")
            if not self._is_whole(path):  # Windows does not replace a file that is open.
                os.replace(incoming.path, path)
            time = now()
            db.execute(
                """INSERT INTO drawings VALUES (?,?,'kept',?,?,?,?,?)
                   ON CONFLICT(project_id,sha256) DO UPDATE SET
                   added_at=CASE state WHEN 'kept' THEN added_at ELSE excluded.added_at END,
                   state='kept',name=excluded.name,media_type=excluded.media_type,
                   size_bytes=excluded.size_bytes,last_used_at=excluded.last_used_at""",
                (project, digest, incoming.name, kind, incoming.size, time, time),
            )

    @staticmethod
    def _is_whole(path: Path) -> bool:
        if is_link(path):
            return False
        try:
            with path.open("rb") as stream:
                CheckedFile(stream, path.name, MAX_BYTES)
            return True
        except (OSError, DomainError):
            return False

    def _forget(self, project: str, digest: str):
        """Drop the record of an upload that did not finish."""
        with self.projects._connect() as db:
            db.execute(
                "DELETE FROM drawings WHERE project_id=? AND sha256=? AND state='saving'",
                (project, digest),
            )

    # --- Deleting --------------------------------------------------------------------------------

    def delete(
        self, project_id: UUID, digest: str, in_use: bool = False, by: Asker = "person"
    ) -> DrawingDeleted:
        """Delete one drawing for a person. One in use needs their explicit word."""
        project = str(project_id)
        with self.projects._connect() as db:
            self._uses(db, project)  # Reads the revisions before the write lock.
            db.execute("BEGIN IMMEDIATE")
            row = self._row(db, project, digest)
            if self._uses(db, project).state(row) in ("in_use", "placed") and not in_use:
                message = "A view or a saved outline uses this drawing. Confirm to delete it"
                raise DomainError("drawing_in_use", message, 409)
            self._mark(db, project, row, by)
        return self._finish(project, row)

    def delete_unused(
        self, project_id: UUID | None = None, by: Asker = "person"
    ) -> DrawingsDeleted:
        """Delete only unused drawings, of one project or of all."""
        with self.projects._connect() as db:
            if project_id:
                self._head(db, str(project_id))
                projects = [str(project_id)]
            else:
                known = {name for (name,) in db.execute("SELECT id FROM projects")}
                projects = [name for name in self._projects(db) if name in known]
        done = []
        for project in projects:
            with self.projects._connect() as db:
                self._uses(db, project)
                db.execute("BEGIN IMMEDIATE")
                uses = self._uses(db, project)
                rows = [r for r in self._rows(db, project)[0] if uses.state(r) == "unused"]
                for row in rows:
                    self._mark(db, project, row, by)
            done += [self._finish(project, row) for row in rows]
        freed = sum(d.size_bytes for d in done if not d.delete_pending)
        return DrawingsDeleted(drawings=done, freed_bytes=freed)

    @staticmethod
    def _projects(db) -> list[str]:
        """The projects that drawing records name, without damaged IDs."""
        query = "SELECT DISTINCT CAST(project_id AS BLOB) FROM drawings"
        return sorted(filter(is_project_id, (as_text(name) for (name,) in db.execute(query))))

    @staticmethod
    def _mark(db, project: str, row: Row, by: Asker):
        key = (project, row.sha256)
        record_activity(db, "drawing_deleted", by, *key, row.size_bytes)
        db.execute("UPDATE drawings SET state='deleting' WHERE project_id=? AND sha256=?", key)
        db.execute(
            """UPDATE drawing_views SET sha256=NULL,place=NULL,version=version+1
               WHERE project_id=? AND sha256=?""",
            key,
        )

    def _finish(
        self,
        project: str,
        row: Row,
        pauses: Sequence[float] = (0.1, 0.5),
        wait: Callable = time.sleep,
    ) -> DrawingDeleted:
        """Delete the file of a marked drawing, then its record. Otherwise the next start does."""
        gone = False
        for pause in (*pauses, None):
            # Under the write lock, or this could take a file that was just kept again.
            with self.projects._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                key = (project, row.sha256)
                if gone := self._unlink(db, key):
                    db.execute(
                        """DELETE FROM drawings
                           WHERE project_id=? AND sha256=? AND state='deleting'""",
                        key,
                    )
            if gone or pause is None:
                break
            wait(pause)
        return DrawingDeleted(
            project_id=UUID(project),
            sha256=row.sha256,
            size_bytes=row.size_bytes,
            delete_pending=not gone,
        )

    def _unlink(self, db, key: tuple[str, str]) -> bool:
        """Whether nothing is left to delete."""
        state = db.execute(
            "SELECT state FROM drawings WHERE project_id=? AND sha256=?", key
        ).fetchone()
        if state != ("deleting",):  # Kept again, or another process was faster.
            return True
        try:
            self._path(*key).unlink(missing_ok=True)
        except (OSError, DomainError) as error:
            print(f"ves drawings: a file is not deleted yet: {error}", file=sys.stderr)
            return False
        with contextlib.suppress(OSError):  # Not empty.
            self._folder(key[0]).rmdir()
        return True

    def clear_left(self):
        """At a start: finish deletions, and drop uploads that stopped more than a day ago.

        Only files of drawings in the store are touched. Trouble must not stop the start.
        """
        try:
            self._clear_left()
        except DomainError as error:
            print(f"ves drawings: the clean-up waits for the next start: {error}", file=sys.stderr)

    def _clear_left(self):
        with self.projects._connect() as db:
            projects = self._projects(db)
        for project in projects:
            with self.projects._connect() as db:
                every = {s: self._rows(db, project, s)[0] for s in ("kept", "saving", "deleting")}
            for row in (row for rows in every.values() for row in rows):
                self._clear_parts(project, row)
            for row in every["saving"]:
                if older_than_a_day(row.added_at):
                    with self.projects._connect() as db:
                        db.execute(
                            """UPDATE drawings SET state='deleting' WHERE project_id=?
                               AND sha256=? AND state='saving'""",
                            (project, row.sha256),
                        )
                    every["deleting"].append(row)
            for row in every["deleting"]:
                self._finish(project, row, pauses=())

    def _clear_parts(self, project: str, row: Row):
        with contextlib.suppress(OSError, DomainError):
            path = self._path(project, row.sha256)
            for part in path.parent.glob(f"{path.name}.part-*"):
                if time.time() - part.lstat().st_mtime > 24 * 3600:
                    part.unlink(missing_ok=True)

    # --- Space -----------------------------------------------------------------------------------

    def storage(self, jobs: JobService) -> Storage:
        with self.projects._connect() as db:
            settings = self._settings(db)
            projects = [
                (project, stored_name(as_text(request).encode()))
                for project, request in db.execute(
                    "SELECT id,CAST(create_request AS BLOB) FROM projects ORDER BY id"
                ).fetchall()
            ]
            sizes: dict[str, dict[str, list[int]]] = {}
            for project, _ in projects:
                sizes[project] = found = defaultdict(list)
                rows = self._rows(db, project)[0]
                uses = self._uses(db, project) if rows else None
                for row in rows:
                    found[f"drawings_{uses.state(row)}"].append(row.size_bytes)
        kept = jobs.all_kept_files()
        for job in kept:
            if job.project_id and str(job.project_id) in sizes:
                sizes[str(job.project_id)]["kept_files"].append(job.size_bytes)
        fields = (
            "drawings_in_use",
            "drawings_placed",
            "drawings_recent",
            "drawings_unused",
            "kept_files",
        )
        total = {name: [s for found in sizes.values() for s in found[name]] for name in fields}
        total["kept_files"] = [job.size_bytes for job in kept]  # Also of a damaged record.
        root = self.projects.root
        return Storage(
            keep_drawings=settings.keep_drawings,
            **{name: amount(total[name]) for name in fields},
            artifacts=amount(file_sizes(self.projects.artifacts.root)),
            database_bytes=sum(file_sizes(root, "projects.sqlite*")),
            free_bytes=shutil.disk_usage(root).free,
            projects=[
                ProjectStorage(
                    project_id=project,
                    name=name,
                    **{field: amount(sizes[project][field]) for field in fields},
                )
                for project, name in projects
            ],
        )


def amount(sizes: Iterable[int]) -> Amount:
    sizes = list(sizes)
    return Amount(count=len(sizes), size_bytes=sum(sizes))


def file_sizes(folder: Path, pattern: str = "*") -> list[int]:
    sizes = []
    for path in folder.glob(pattern):
        with contextlib.suppress(OSError):  # Deleted a moment ago.
            sizes.append(path.lstat().st_size)
    return sizes


class Incoming:
    """One upload. Always close it; without finish() nothing of it stays."""

    def __init__(
        self, service: DrawingService, project_id: UUID, digest: str, name: str, folder: Path
    ):
        self.service, self.project_id, self.digest, self.name = service, project_id, digest, name
        self.path = folder / f"{digest.removeprefix('sha256:')}.part-{uuid4()}"
        self.size, self._start, self._hash, self._stream = 0, b"", hashlib.sha256(), None
        try:
            with disk_errors():
                folder.mkdir(parents=True, exist_ok=True)
                self._stream = self.path.open("xb")
        except BaseException:
            self.close()
            raise

    def write(self, data: bytes):
        self.size += len(data)
        if self.size > MAX_BYTES:
            limit = MAX_BYTES // 1024**2
            raise DomainError("drawing_limit", f"A drawing can have at most {limit} MiB", 413)
        if len(self._start) < 12:
            self._start += data[:12]
            if len(self._start) >= 12 and media_type(self._start) is None:
                raise self._not_a_picture()
        self._hash.update(data)
        with disk_errors():
            self._stream.write(data)

    @staticmethod
    def _not_a_picture() -> DomainError:
        return DomainError("drawing_type", "A drawing must be a PNG, JPEG or WebP picture")

    def finish(self) -> Drawing:
        if (kind := media_type(self._start)) is None:
            raise self._not_a_picture()
        if f"sha256:{self._hash.hexdigest()}" != self.digest:
            raise DomainError("drawing_digest", "The bytes do not match the digest in the address")
        with disk_errors():
            self._stream.flush()
            os.fsync(self._stream.fileno())
            self._stream.close()
        self.service._publish(self, kind)
        kept = self.service.list(self.project_id).drawings
        if found := next((d for d in kept if d.sha256 == self.digest), None):
            return found
        raise DomainError("not_found", "The drawing was deleted meanwhile", 404)

    def close(self):
        if self._stream:
            self._stream.close()
        with contextlib.suppress(OSError):
            self.path.unlink(missing_ok=True)
        with contextlib.suppress(DomainError):
            self.service._forget(str(self.project_id), self.digest)
