import contextlib
import json
import logging
import sys
import threading
import time
from typing import Iterable, Any, List
from pathlib import Path
from dataclasses import dataclass, field
from .base import Intent, KeyManagement, CallStorage, register_storage
from .thread_safe import PerKeyLockMixin
from ..call import DigestedCall, QueryCall, metadata_matches
from ..digest import Digest, DIGEST_LENGTH, digest

from pyiron_snippets.import_alarm import ImportAlarm

logger = logging.getLogger("fleche.storage")

with ImportAlarm(
    "Sql requires 'sqlalchemy' to be installed. "
    "Install it with `pip install fleche[sqlalchemy]`.",
    raise_exception=True,
) as sqlalchemy_alarm:
    from sqlalchemy import (
        create_engine,
        String,
        Integer,
        ForeignKey,
        UniqueConstraint,
        select,
        and_,
        delete,
    )
    from sqlalchemy import event
    from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
    from sqlalchemy.orm import (
        declarative_base,
        sessionmaker,
        relationship,
        aliased,
        Mapped,
        mapped_column,
    )
    from sqlalchemy.types import JSON

    Base = declarative_base()

    # MySQL/MariaDB reject ``VARCHAR`` columns without an explicit length; every
    # other dialect we support (sqlite, Postgres) treats unbounded ``String`` as
    # ``TEXT`` and is happy. Use ``with_variant`` so the length is applied only
    # on the MySQL family — keep ``TEXT`` for everyone else. 255 is the MySQL
    # convention for indexable VARCHARs and easily fits Python qualified names
    # and JSON-encoded scalar versions.
    _NAME_LEN = 255
    _Name = String().with_variant(String(_NAME_LEN), "mysql", "mariadb")

    class CallModel(Base):
        __tablename__ = "calls"
        key = mapped_column(String(DIGEST_LENGTH), primary_key=True)
        name: Mapped[str] = mapped_column(_Name, nullable=False)
        module: Mapped[str] = mapped_column(_Name, nullable=True)
        version: Mapped[str] = mapped_column(_Name, nullable=True)
        code_digest: Mapped[str] = mapped_column(String(DIGEST_LENGTH), nullable=True)
        result: Mapped[str] = mapped_column(String(DIGEST_LENGTH), nullable=True)

        arguments = relationship(
            "ArgumentModel",
            back_populates="call",
            cascade="all, delete-orphan",
            order_by="ArgumentModel.position",
        )

    class ArgumentModel(Base):
        __tablename__ = "arguments"
        id = mapped_column(Integer, primary_key=True, autoincrement=True)
        call_key = mapped_column(
            String(DIGEST_LENGTH),
            ForeignKey("calls.key", ondelete="CASCADE"),
            nullable=False,
        )
        position = mapped_column(Integer, nullable=False)
        name = mapped_column(_Name, nullable=False)
        value = mapped_column(String(DIGEST_LENGTH), nullable=False)

        __table_args__ = (
            UniqueConstraint("call_key", "name", name="uq_arguments_call_name"),
        )

        call = relationship("CallModel", back_populates="arguments")

    class MetaModel(Base):
        __tablename__ = "metadata"
        id = mapped_column(Integer, primary_key=True, autoincrement=True)
        call_key = mapped_column(
            String(DIGEST_LENGTH),
            ForeignKey("calls.key", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
        name: Mapped[str] = mapped_column(_Name, nullable=False, index=True)
        data: Mapped[dict] = mapped_column(JSON, nullable=False)

        __table_args__ = (
            UniqueConstraint("call_key", "name", name="uq_metadata_call_name"),
        )


def _coerce_sqlite_url(path_or_url: str | None) -> str:
    """Normalise the user-facing ``url=`` argument.

    Accepts a filesystem path (treated as sqlite), a ``sqlite:`` URL
    (passed through, parent dir auto-created), or any other SQLAlchemy URL
    such as ``postgresql://`` / ``mysql+pymysql://`` (passed through
    verbatim). Only sqlite paths get the parent-dir-create convenience.
    Leading ``~`` is expanded to the home directory in both bare paths and
    ``sqlite:///`` URLs.
    """
    if path_or_url is None:
        return "sqlite:///:memory:"

    s = str(path_or_url)

    # Already a SQLAlchemy URL of any dialect (driver scheme contains "://"
    # or the short ``sqlite:foo`` form). Leave it alone.
    if "://" in s or s.startswith("sqlite:"):
        url = s
    else:
        abs_path = Path(s).expanduser().absolute()
        url = f"sqlite:///{abs_path}"

    if url.startswith("sqlite:///"):
        db_path = url[len("sqlite:///"):]
        if db_path and db_path != ":memory:":
            expanded = Path(db_path).expanduser()
            if expanded != Path(db_path):
                url = f"sqlite:///{expanded}"
            expanded.parent.mkdir(parents=True, exist_ok=True)

    return url


# Use constants for the PRAGMA executions to avoid raw string injection risks.
SQLITE_FOREIGN_KEYS_ON = "PRAGMA foreign_keys=ON"

# Filesystem types (as reported by /proc/mounts) known to be network-backed.
# SQLite's WAL mode relies on shared-memory locking between all writers, which
# does not work once those writers are on different hosts (see
# https://www.sqlite.org/wal.html: "All processes using a database must be on
# the same host computer; WAL does not work over a network filesystem.").
_NETWORK_FS_TYPES = frozenset(
    {
        "nfs", "nfs4", "nfsd", "cifs", "smb", "smb2", "smb3", "smbfs",
        "afs", "afpfs", "ceph", "cephfs", "glusterfs", "9p", "lustre",
        "gpfs", "panfs",
    }
)


def _is_network_filesystem(path: Path) -> bool:
    """Best-effort check whether ``path`` lives on a network filesystem.

    Linux-only (parses ``/proc/mounts``); any failure to determine the type
    (non-Linux platform, missing ``/proc/mounts``, permissions, an odd mount
    line) is treated as "not a network filesystem" so a failed check never
    blocks database creation -- it just falls back to WAL's default-on
    behaviour.
    """
    if not sys.platform.startswith("linux"):
        return False
    try:
        resolved = str(path.resolve())
        best_match = ""
        fstype = None
        with open("/proc/mounts") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3:
                    continue
                mount_point, fs_type = parts[1], parts[2]
                if (
                    (resolved == mount_point or resolved.startswith(mount_point.rstrip("/") + "/"))
                    and len(mount_point) >= len(best_match)
                ):
                    best_match, fstype = mount_point, fs_type
        logger.debug("Detected filesystem type %r for %s (mount point %r)", fstype, path, best_match)
        return fstype is not None and fstype.lower() in _NETWORK_FS_TYPES
    except OSError:
        logger.debug("Could not determine filesystem type for %s", path, exc_info=True)
        return False


def _configure_sqlite_pragmas(engine, db_path: Path | None) -> None:
    # PRAGMA is sqlite-only; running it on Postgres/MySQL connections would
    # raise at connect time, so gate the listener on the dialect.
    if engine.dialect.name != "sqlite":
        return

    # WAL mode requires a real file; skip it for in-memory databases where it
    # is a silent no-op but adds an unnecessary round-trip.  Ask the parsed
    # URL rather than ``str(url)``: SQLAlchemy percent-encodes the colons of
    # ``:memory:`` when rendering, so a string match never fires.  ``None``
    # is the bare ``sqlite://`` form, which is in-memory too.
    is_memory = engine.url.database in (None, ":memory:")

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        # foreign_keys is a per-connection setting in SQLite (it does not
        # persist in the db file), so it must be re-applied on every connect.
        cursor = dbapi_connection.cursor()
        try:
            # We use a static constant string here. We cannot use sqlalchemy.text()
            # because we are operating on a raw DBAPI cursor at the 'connect' event.
            cursor.execute(SQLITE_FOREIGN_KEYS_ON)
        finally:
            cursor.close()

    if is_memory:
        return

    # journal_mode, unlike foreign_keys, is persisted in the database file
    # itself, so it only needs to be set once at engine creation rather than
    # on every connection.
    use_wal = db_path is None or not _is_network_filesystem(db_path)
    if not use_wal:
        logger.warning(
            "Cache database %s appears to be on a network filesystem; "
            "SQLite's WAL journal mode does not work across hosts, so it "
            "has been disabled in favor of the default rollback journal.",
            db_path,
        )
    with engine.connect() as conn:
        conn.exec_driver_sql(f"PRAGMA journal_mode={'WAL' if use_wal else 'DELETE'}")


def _create_schema(engine, attempts: int = 5) -> None:
    """Run ``create_all``, retrying when concurrent initializers collide.

    ``create_all`` checks for each table and then creates the missing ones,
    so processes opening the same empty server database at once race and
    the losers fail on ``CREATE TABLE`` ("already exists" on MariaDB, a
    unique violation on Postgres' catalog).  A retry sees the winner's
    tables and skips them.
    """
    for attempt in range(1, attempts):
        try:
            Base.metadata.create_all(engine)
            return
        except DBAPIError:
            time.sleep(0.05 * attempt)
    Base.metadata.create_all(engine)


_DEADLOCK_ATTEMPTS = 5


def _is_deadlock(error: "OperationalError") -> bool:
    """Whether *error* is the server aborting our transaction as a deadlock
    victim (InnoDB 1213; Postgres SQLSTATE 40P01/40001), which is safe to
    retry from the start."""
    orig = error.orig
    state = getattr(orig, "pgcode", None) or getattr(orig, "sqlstate", None)
    if state in ("40P01", "40001"):
        return True
    args = getattr(orig, "args", ())
    return bool(args) and args[0] == 1213


def _is_stale_read(error: "OperationalError") -> bool:
    """Whether *error* is MariaDB refusing to write a row that changed since
    our transaction read it (1020, raised under ``innodb_snapshot_isolation``,
    the default since 11.6)."""
    args = getattr(error.orig, "args", ())
    return bool(args) and args[0] == 1020


@dataclass(frozen=True)
class Sql(PerKeyLockMixin, CallStorage):
    """SQLAlchemy-backed CallStorage with JSON metadata and DB-backed expand()."""

    url: str | None = None
    echo: bool = field(default=False, compare=False)

    engine: Any = field(init=False, repr=False, compare=False)
    session: Any = field(init=False, repr=False, compare=False)
    _local: threading.local = field(default_factory=threading.local, init=False, repr=False, compare=False)

    @sqlalchemy_alarm
    def __post_init__(self) -> None:
        coerced_url = _coerce_sqlite_url(self.url)
        assert coerced_url is not None
        object.__setattr__(self, "url", coerced_url)
        # ``check_same_thread=False`` is a pysqlite-only flag; passing it to
        # any other DBAPI driver raises ``TypeError`` at connect time.
        is_sqlite = coerced_url.startswith("sqlite:")
        connect_args = {"check_same_thread": False} if is_sqlite else {}
        engine = create_engine(coerced_url, echo=self.echo, future=True, connect_args=connect_args)
        db_path = None
        if is_sqlite and coerced_url.startswith("sqlite:///"):
            raw_path = coerced_url[len("sqlite:///"):]
            if raw_path and raw_path != ":memory:":
                db_path = Path(raw_path)
        _configure_sqlite_pragmas(engine, db_path)
        _create_schema(engine)
        object.__setattr__(self, "engine", engine)
        object.__setattr__(self, "session", sessionmaker(
            bind=engine, expire_on_commit=False, future=True
        ))

    def __reduce__(self):
        # Constructor args are the complete durable state; __post_init__ rebuilds
        # engine/session and the mixin's lock fields are self-contained picklable types.
        return (type(self), (self.url, self.echo))

    def to_config(self) -> dict[str, Any]:
        return {"type": "sql", "url": self.url, "echo": self.echo}

    @contextlib.contextmanager
    def _session_context(self):
        if getattr(self._local, "session", None) is not None:
            yield
            return
        session = self.session()
        self._local.session = session
        try:
            yield
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
            self._local.session = None

    @contextlib.contextmanager
    def _operation_context(self, key, *, intent: Intent = Intent.WRITE):
        with self._session_context():
            with super()._operation_context(key, intent=intent):
                yield

    def _persist_call(self, call: DigestedCall, key: Digest) -> Digest:
        session = self._local.session
        existing = session.get(CallModel, str(key))
        if existing is not None:
            if self._fetch_call(key) == call:
                return key

            session.delete(existing)
            session.flush()

        call_model = CallModel(
            key=str(key),
            name=call.name,
            module=call.module,
            version=json.dumps(call.version) if call.version is not None else None,
            code_digest=call.code_digest,
            result=call.result if call.result is None else str(call.result),
        )
        session.add(call_model)
        # The per-key lock only covers this process: another one may have
        # inserted the same call since the SELECT above.  Flush the
        # row on its own, so that only errors from it are taken for a collision.
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            if not self._contains(key):
                raise
            logger.debug("Call %s was saved concurrently, keeping that record", key)
            return key

        for i, (k, v) in enumerate(call.arguments.items()):
            session.add(
                ArgumentModel(
                    call_key=str(key), position=i, name=str(k), value=str(v)
                )
            )

        if call.metadata:
            session.add_all(
                [
                    MetaModel(call_key=str(key), name=name, data=data)
                    for name, data in call.metadata.items()
                ]
            )
        session.commit()
        return key

    def _fetch_call(self, key: Digest) -> DigestedCall:
        session = self._local.session
        call_model = session.execute(
            select(CallModel).where(CallModel.key == str(key))
        ).scalar_one_or_none()
        if call_model is None:
            raise KeyError(key)

        arguments = {arg.name: Digest(arg.value) for arg in call_model.arguments}

        meta_rows = (
            session.execute(select(MetaModel).where(MetaModel.call_key == str(key)))
            .scalars()
            .all()
        )
        return DigestedCall(
            name=call_model.name,
            arguments=arguments,
            metadata={row.name: (row.data or {}) for row in meta_rows},
            module=call_model.module,
            version=(json.loads(call_model.version) if isinstance(call_model.version, str) else call_model.version) if call_model.version is not None else None,
            code_digest=Digest(call_model.code_digest) if call_model.code_digest is not None else None,
            result=(
                Digest(call_model.result) if call_model.result is not None else None
            ),
        )

    def _contains(self, key: Digest) -> bool:
        return (
            self._local.session.execute(
                select(CallModel.key).where(CallModel.key == str(key))
            ).first()
            is not None
        )

    def list(self) -> Iterable[Digest]:
        with self._session_context():
            return [Digest(row[0]) for row in self._local.session.execute(select(CallModel.key))]

    def _prefix_candidates(self, prefix: str) -> Iterable[Digest]:
        rows = self._local.session.execute(
            select(CallModel.key)
            .where(CallModel.key.like(f"{prefix}%"))
            .order_by(CallModel.key)
            .limit(2)
        ).all()
        return [Digest(r[0]) for r in rows]

    def _evict(self, key: Digest) -> None:
        session = self._local.session
        # Bypass ORM object loading and cascade-via-Python; rely on DB-level
        # ON DELETE CASCADE (foreign_keys=ON is set for SQLite via PRAGMA at
        # connect time; Postgres/MySQL enforce FK cascades natively).
        session.execute(
            delete(CallModel).where(CallModel.key == str(key))
        )
        session.commit()

    def save(self, call: DigestedCall) -> Digest:
        key = call.to_lookup_key()
        with self._operation_context(key):
            logger.debug("Saving call %s", key)
            # ``_persist_call`` runs a SELECT for the existing row and folds the
            # overwrite-vs-no-op decision into a single transaction; ``CallMixin``'s
            # ``contains`` / ``evict`` pre-check would be a redundant SELECT plus
            # an extra DELETE+COMMIT round-trip on collisions. Per-key locking via
            # ``PerKeyLockMixin`` keeps concurrent saves serialised (see
            # ``test_sql_concurrent_save.py``).  That lock is per process;
            # across processes InnoDB may still pick concurrent inserts as
            # deadlock victims, and the documented remedy is to retry.
            for attempt in range(1, _DEADLOCK_ATTEMPTS):
                try:
                    return self._persist_call(call, key)
                except OperationalError as e:
                    stale = _is_stale_read(e)
                    if not stale and not _is_deadlock(e):
                        raise
                    self._local.session.rollback()
                    # Only rows of this very call are read and then written, so
                    # a stale one means another process just replaced it.
                    if stale and self._contains(key):
                        logger.debug("Call %s was replaced concurrently, keeping that record", key)
                        return key
                    logger.debug("Conflict saving call %s, retrying", key)
                    time.sleep(0.01 * attempt)
            return self._persist_call(call, key)

    def load(self, key: Digest | str) -> DigestedCall:
        with self._operation_context(key):
            key = self._normalize_key(key)
            logger.debug("Loading call with key %s", key)
            return self._fetch_call(key)

    def _normalize_value(self, v: Any) -> str:
        """Return the stored form used in SQL for argument/result matching.

        We must match the generic CallStorage.query semantics which compare
        digest(template_value) == digest(stored_call_value).
        In this backend, stored argument/result values are hex-digest strings,
        and digest(Digest(x)) == x. Therefore we should always compare
        Arg.value/CallModel.result to str(digest(template_value)).
        """
        return str(digest(v))

    def _build_call_conditions(self, template: QueryCall) -> List[Any]:
        conditions = []
        if template.name is not None:
            conditions.append(CallModel.name == template.name)
        if template.module is not None:
            conditions.append(CallModel.module == template.module)
        if template.version is not None:
            conditions.append(CallModel.version == json.dumps(template.version))
        if template.code_digest is not None:
            conditions.append(CallModel.code_digest == template.code_digest)
        if template.result is not None:
            conditions.append(
                CallModel.result == self._normalize_value(template.result)
            )
        return conditions

    def _apply_argument_filters(self, stmt: Any, arguments: dict[str, Any] | None) -> Any:
        if not arguments:
            return stmt

        for k, v in arguments.items():
            Arg = aliased(ArgumentModel)
            on_clause = and_(
                Arg.call_key == CallModel.key,
                Arg.name == str(k),
            )
            if v is not None:
                on_clause = and_(on_clause, Arg.value == self._normalize_value(v))
            stmt = stmt.join(Arg, on_clause)
        return stmt

    def _apply_metadata_filters(
        self, stmt: Any, meta_specs: dict[str, dict[str, Any]] | None
    ) -> Any:
        if not meta_specs:
            return stmt

        # Determine if all filters are server-side compatible
        server_side_meta = True
        for _mname, filters in meta_specs.items():
            for _k, _v in (filters or {}).items():
                if _v is None or not isinstance(_v, (str, bool, int, float)):
                    server_side_meta = False
                    break
            if not server_side_meta:
                break

        if server_side_meta:
            # Build joins and conditions per metadata name
            for mname, filters in meta_specs.items():
                M = aliased(MetaModel)
                stmt = stmt.join(
                    M,
                    and_(
                        M.call_key == CallModel.key,
                        M.name == mname,
                    ),
                )
                for k, v in (filters or {}).items():
                    if isinstance(v, bool):
                        stmt = stmt.where(M.data[k].as_boolean() == v)
                    elif isinstance(v, int):
                        stmt = stmt.where(M.data[k].as_integer() == v)
                    elif isinstance(v, float):
                        stmt = stmt.where(M.data[k].as_float() == v)
                    else:
                        stmt = stmt.where(M.data[k].as_string() == v)
        return stmt

    def query(self, template: QueryCall) -> Iterable[DigestedCall]:
        """Find cached calls matching a template using SQL-side filtering.

        Semantics match :meth:`~fleche.storage.base.CallStorage.query`:

        - Fields set to None are wildcards.
        - Arguments and result are compared by digest(template_value) == digest(stored_value).
        - Metadata can be filtered by providing template.metadata as a mapping of
          metadata name -> dict of key/value filters. An empty dict for a given
          name means "presence of that metadata name". Filters with simple types
          (str, bool, int, float) are pushed down to SQL via JSON-extract
          expressions; other types (e.g., lists) or None values fall back to
          client-side checks after loading.

        This method builds a SELECT over calls, joining the arguments table and
        metadata table as needed to reduce candidate rows, then loads the
        resulting calls and performs any remaining client-side validation.

        Args:
            template: A Call used as a template. None-valued fields are wildcards.

        Yields:
            Call: Matching calls including their decoded metadata.
        """
        with self._session_context():
            stmt = select(CallModel.key).select_from(CallModel)

            conditions = self._build_call_conditions(template)
            if conditions:
                stmt = stmt.where(and_(*conditions))

            stmt = self._apply_argument_filters(stmt, template.arguments)
            stmt = self._apply_metadata_filters(stmt, template.metadata)

            # Distinct to avoid duplicate keys if multiple argument joins could overlap
            stmt = stmt.distinct()

            keys = [Digest(k) for (k,) in self._local.session.execute(stmt).all()]

        # The SQL filters above only narrow the candidates; metadata_matches decides.
        for k in keys:
            c = self.load(k)
            if metadata_matches(template.metadata, c.metadata):
                yield c


register_storage("sql", kind="call")(Sql)
