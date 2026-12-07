import dataclasses
import os
import sys
from collections.abc import Iterable, Mapping
from numbers import Number
from pathlib import Path
from typing import Any
import tempfile
import weakref

from . import base
from .destructuring import Digested, register_destructurer
from .. import _attrs
from .. import digest


def find_path(value: Any) -> Path | None:
    """Return a :class:`~pathlib.Path` :func:`~fleche.digest.digest` would read, if any.

    Stops at the first ``Path`` reachable inside *value*, returning ``None``
    if there is none.  Which one comes back when there are several is
    unspecified: this answers "is there one", and the path itself is there to
    name in the resulting error.

    This is a *predicate helper*, not part of the storage protocol: it exists
    so a caller that cannot honour path semantics (notably
    :class:`fleche.remote.SshCache`, where a path's meaning does not survive
    the hop to another filesystem) can detect the situation up front instead
    of silently storing something else.  Shared cycles are visited once.

    **The walk deliberately mirrors** :func:`~fleche.digest.digest`, **not
    destructuring**, and that difference is the whole point.  Destructuring
    treats namedtuples, sets, and frozensets as opaque, but ``digest``
    recurses into all of them and *reads the file* — so a path hidden in one
    still decides the key.  Locally that is harmless, because the process
    computing the digest is the one holding the file.  Across a machine
    boundary it is not: the far side would digest the same name against its
    own filesystem, which is exactly the ``digest(x) == save_value(x)`` break
    the caller is trying to prevent.  Mirroring destructuring here would let
    ``Bundle(path, 0.5)`` through and reintroduce it.

    Mirroring means mirroring ``digest``'s *containers*, not a list of them:
    the iterable arm below walks anything iterable, as ``digest`` does, and
    skips only what ``digest`` itself never looks inside.  An allowlist of
    concrete types is the same bug in slower motion — it covers ``list`` and
    ``tuple`` and lets a ``deque`` through.
    """
    seen: set[int] = set()
    stack: list[Any] = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, Path):
            return item
        if isinstance(item, (digest.Digest, Number, str, bytes, bytearray)):
            continue
        if id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, Mapping):
            stack.extend(item.keys())
            stack.extend(item.values())
        elif dataclasses.is_dataclass(item) and not isinstance(item, type):
            stack.extend(getattr(item, f.name) for f in dataclasses.fields(item))
        elif _attrs.is_attrs_instance(item):
            stack.extend(v for _, v in _attrs.field_items(item))
        elif isinstance(item, Iterable):
            # ``digest``'s ``Iterable`` arm walks *any* iterable, so this one
            # has to as well: a path in a ``deque`` decides the key exactly as
            # much as one in a list, and an allowlist of concrete types silently
            # stops covering whatever a caller reaches for next.  Three
            # exclusions, each mirroring something ``digest`` does earlier:
            #
            # * numpy and pandas containers — digested by their sister
            #   package's hook, never by the ``Iterable`` arm.  The hook hashes
            #   a numeric buffer whole and reads only ``dtype=object`` elements
            #   one by one, so those are all that is walked.
            # * ``range`` — its elements are ``int`` by construction, and
            #   materializing ``range(10**9)`` onto the stack to learn that
            #   would be a denial of service.
            # * one-shot iterators, which are their own ``__iter__``.  Walking
            #   a generator consumes it; ``digest`` has already done so by the
            #   time a value could ship, so there is nothing left in one for us
            #   to find anyway.
            if digest._sister_package(type(item)) is not None:
                stack.extend(_object_elements(item))
                continue
            if isinstance(item, range):
                continue
            try:
                if iter(item) is item:
                    continue
            except TypeError:
                continue
            stack.extend(item)
    return None


def _object_elements(array: Any) -> list:
    """The Python objects a numpy or pandas container holds.

    Duck-typed, since fleche imports neither package.  A ``DataFrame`` or
    ``Series`` is taken apart into its labels and its object-typed data, which
    come back here as an ``Index`` or ``ndarray``; any other array-like yields
    its elements only if its dtype can hold objects.
    """
    if hasattr(array, "columns"):  # DataFrame
        return [array.index, array.columns, array.select_dtypes(include="object").to_numpy()]
    if hasattr(array, "index") and hasattr(array, "to_numpy"):  # Series
        return [array.index, array.to_numpy()]
    if not getattr(getattr(array, "dtype", None), "hasobject", False):
        return []
    if hasattr(array, "to_numpy"):  # Index
        array = array.to_numpy()
    return array.ravel().tolist()


class TempPath(type(Path())):  # ty: ignore[unsupported-base]
    """
    A Path that deletes its backing temp tree when no references remain.
    Paths derived via /, .parent, .with_suffix, etc. share the same
    TemporaryDirectory and keep it alive collectively.

    On 3.12+ propagation rides ``with_segments``, the single hook pathlib
    routes every derived path through.  3.11 has no such instance hook — its
    derivation goes through the *classmethods* ``_from_parsed_parts`` /
    ``_from_parts``, which never see the originating instance — so there the
    class keeps a weak registry of live temp roots and re-attaches the
    matching ``TemporaryDirectory`` to any path constructed under one.  The
    registry holds only weak references: instances alone keep a root alive,
    so cleanup semantics are identical on both versions.
    """

    # str(root dir) -> TemporaryDirectory, weakly; used by the 3.11 branch only.
    _live_roots: "weakref.WeakValueDictionary[str, tempfile.TemporaryDirectory]" = (
        weakref.WeakValueDictionary()
    )

    @classmethod
    def mkdtemp(
        cls,
    ) -> "TempPath":
        root = tempfile.TemporaryDirectory(
            suffix="fleche",
            ignore_cleanup_errors=True,
        )
        obj = cls(root.name)
        object.__setattr__(obj, "_temp_root", root)
        if sys.version_info < (3, 12):
            cls._live_roots[str(obj)] = root
        return obj

    if sys.version_info >= (3, 12):

        def with_segments(self, *pathsegments):
            new = super().with_segments(*pathsegments)
            root = getattr(self, "_temp_root", None)
            if root is not None:
                object.__setattr__(new, "_temp_root", root)
            return new

    else:

        @classmethod
        def _adopt_live_root(cls, new: "TempPath") -> "TempPath":
            path_str = str(new)
            for root_str, root in list(cls._live_roots.items()):
                if path_str == root_str or path_str.startswith(root_str + os.sep):
                    object.__setattr__(new, "_temp_root", root)
                    break
            return new

        @classmethod
        def _from_parsed_parts(cls, drv, root, parts):
            return cls._adopt_live_root(super()._from_parsed_parts(drv, root, parts))

        @classmethod
        def _from_parts(cls, args):
            return cls._adopt_live_root(super()._from_parts(args))



# ---- path records -----------------------------------------------------------
#
# A Path is destructured like any container: the predicate registered at the
# bottom of this module hands it to the sunder below, which reads it into a
# FileBlob / DirectoryBlob record.  From there it is ordinary destructuring:
# children are interned (and stored apart or inlined by the store's depth and
# size policy), records hash transparently through ``underlying()``, gc follows
# ``child_items()``, and ``mend`` turns a loaded record back into a path.


def _write(storage: Any, target: Path, entry: Any) -> None:
    """Write one directory entry or file body to *target*.

    *entry* is what the record holds for it: the body inline (``bytes``), a
    subdirectory inline (:class:`DirectoryBlob`), or the :class:`~fleche.digest.Digest`
    of either, stored apart.  A stored entry is read with the backend's ``get``
    rather than ``load``: loading would mend a subdirectory into a temp tree of
    its own, while here it has to be written into its parent's.
    """
    if isinstance(entry, digest.Digest):
        entry = storage.get(entry)
    if isinstance(entry, DirectoryBlob):
        entry._write_into(storage, target)
    elif isinstance(entry, (bytes, bytearray)):
        target.write_bytes(entry)
    else:
        raise TypeError(
            f"path entry {target.name!r} resolved to unexpected type {type(entry).__name__}"
        )


class FileBlob(Digested):
    """A stored file: its basename paired with its content.

    A file is identified by *(name, content)*.  The content is a child like any
    other: inlined as ``bytes``, or stored apart under its own digest once the
    store's ``remaining_size`` says it is big enough, where it deduplicates with
    every other file — and every plain ``bytes`` value — holding the same body.
    On load it materializes at ``<tempdir>/<name>`` so ``.name`` / ``.suffix`` /
    ``.stem`` are faithful.

    Plain ``__dict__`` (no ``__slots__``) so H5 can reconstruct it.
    """

    def __init__(self, name: str, content: Any):
        self.name = name
        self.content = content  # bytes inline, or the Digest of the stored bytes

    def __eq__(self, other):
        return isinstance(other, FileBlob) and (self.name, self.content) == (
            other.name,
            other.content,
        )

    def __hash__(self):
        # A path can be a dict key, so its record, inlined in the key's place, must hash.
        return hash((FileBlob, self.name, self.content))

    def __repr__(self):
        return f"FileBlob({self.name!r}, {self.content!r})"

    def underlying(self):
        # The "FileBlob" salt keeps a file from digesting like a bare
        # (name, content) tuple; fleche.digest's Path arm builds the same shape.
        return ("FileBlob", self.name, self.content)

    def child_items(self) -> list[tuple[str, Any]]:
        """One slot: the content, labelled with the basename it belongs to."""
        return [(self.name, self.content)]

    def mend(self, storage) -> Path:
        target = TempPath.mkdtemp() / self.name
        _write(storage, target, self.content)
        return target

    @classmethod
    def _slots(cls, value: Path) -> list[tuple[str, bytes]]:
        return [(value.name, value.read_bytes())]

    @classmethod
    def _rebuild_plain(cls, value: Path, labels: tuple, children: tuple) -> "FileBlob":
        # There is no plain form to fall back to (a bare Path would store a
        # name, not a file), so with or without references it is the record.
        ((name,), (content,)) = labels, children
        return cls(name, content)

    _rebuild_digest = _rebuild_plain


class DirectoryBlob(Digested):
    """A stored directory: ``{name: entry}``, identified by its tree alone.

    The directory's own name is **not** part of its identity, its children's
    names are.  A file entry is the file's content (``bytes``, or their digest),
    a subdirectory entry is its own :class:`DirectoryBlob` (inline, or its
    digest).  A reloaded directory is therefore named by its digest, its
    children by their real names.

    Plain ``__dict__`` (no ``__slots__``) so H5 can reconstruct it.
    """

    def __init__(self, contents: Mapping[str, Any]):
        self.contents = dict(contents)

    def __eq__(self, other):
        return isinstance(other, DirectoryBlob) and self.contents == other.contents

    def __hash__(self):
        return hash((DirectoryBlob, frozenset(self.contents.items())))

    def __repr__(self):
        return f"DirectoryBlob({self.contents!r})"

    def underlying(self):
        # The "DirectoryBlob" salt keeps a tree from digesting like a bare
        # {name: entry} dict; fleche.digest's Path arm builds the same shape.
        return ("DirectoryBlob", self.contents)

    def child_items(self) -> list[tuple[str, Any]]:
        """One slot per directory entry, labelled with its basename."""
        return list(self.contents.items())

    def mend(self, storage) -> Path:
        # No stored root name: materialize under the tree's digest.
        root = TempPath.mkdtemp() / str(digest.digest(self))
        self._write_into(storage, root)
        return root

    def _write_into(self, storage: Any, path: Path) -> None:
        path.mkdir()
        for name, entry in self.contents.items():
            _write(storage, path / name, entry)

    @classmethod
    def sunder(cls, intern, value: Path):
        result, depth, size = super().sunder(intern, value)
        if not isinstance(result, DirectoryBlob):
            # An empty directory has no slots, and Digested.sunder hands back
            # the value itself for those; the record is what has to be stored.
            result = cls({})
        return result, depth, size

    @classmethod
    def _slots(cls, value: Path) -> list[tuple[str, Any]]:
        # Files enter as their bytes (inside a directory the name is the key, so
        # only the content is the child), subdirectories as Paths, which come
        # back through the path destructurer.  Anything else (sockets, fifos,
        # broken links) is skipped, as fleche.digest skips it.
        return [
            (child.name, child.read_bytes() if child.is_file() else child)
            for child in sorted(value.iterdir())
            if child.is_file() or child.is_dir()
        ]

    @classmethod
    def _rebuild_plain(cls, value: Path, labels: tuple, children: tuple) -> "DirectoryBlob":
        return cls(dict(zip(labels, children)))

    _rebuild_digest = _rebuild_plain


def _sunder_path(intern, value: Path):
    """The destructurer for :class:`~pathlib.Path`: a file or directory becomes its record."""
    if value.is_file():
        return FileBlob.sunder(intern, value)
    if value.is_dir():
        return DirectoryBlob.sunder(intern, value)
    raise base.SaveError(
        f"cannot store {str(value)!r}: only existing files and directories can be stored"
    )


register_destructurer(lambda v: isinstance(v, Path), _sunder_path)
