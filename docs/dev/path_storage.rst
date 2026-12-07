Path Storage Internals
======================

How ``fleche`` stores :class:`~pathlib.Path` values — single files and whole
directory trees — by content.  For the practical version, see
:doc:`/recipes/files_and_paths`.

The model, in one line
----------------------

``fleche`` follows git's split: **content is content-addressed; names live in
trees.**  Concretely —

* a **file** is identified by ``(basename, content)`` — its name matters, its
  bytes deduplicate;
* a **directory** is identified by its **tree alone** — child names are part of
  it, but the directory's own root name is not (a reloaded directory is named by
  its digest);
* plain **bytes** are anonymous file content — return them when you don't want a
  name to enter the cache key.

A ``Path`` is destructured like any container.  :mod:`fleche.storage.paths`
registers a destructurer for it, so wherever
:class:`~fleche.storage.destructuring.DestructuringMixin` meets a path — at the
top level, or nested inside a list, dict, or dataclass — it reads it into a
record, and ``load`` mends the record back into a path.  There is no separate
storage layer: the records are :class:`~fleche.storage.destructuring.Digested`
like the container wrappers, and go through the same ``sunder``/``mend``
machinery, the same inline-or-store policy, and the same ``gc`` walk.

How a file is stored
--------------------

A file becomes a :class:`~fleche.storage.paths.FileBlob` record: its basename
paired with its content.  The content is the record's one child, so the store
decides about it exactly as it would about a ``bytes`` value in a list:

* by default (``remaining_size`` unset) the body is a depth-0 leaf and is
  **inlined** into the record;
* once it reaches ``remaining_size`` it is stored **apart**, as plain ``bytes``
  under its content digest, and the record holds that digest instead — shared
  by every file (and every ``bytes`` value) with the same content.

On load the content is materialized at ``<tempdir>/<name>`` and returned as an
ordinary path, so ``.name`` / ``.suffix`` / ``.stem`` are faithful and a consumer
needs no special-casing.  When the body is stored apart, only the small record
differs per name, so **renaming a file does not duplicate its body** — a rename
adds one record and reuses the bytes.

How a directory is stored
-------------------------

A directory becomes a :class:`~fleche.storage.paths.DirectoryBlob`: a
``{name: entry}`` mapping, where a file entry is the file's content and a
subdirectory entry is its own ``DirectoryBlob``.  Each entry is inlined or
stored apart by the same policy, so with the defaults every directory level is
an entry of its own (a subdirectory has depth 1 or more) carrying its files'
bodies inline, and ``remaining_size`` moves bodies big enough out into entries
of their own.  The directory's **own** name never enters this — two trees with
identical contents under different root names hash identically.  On load the
tree is rebuilt under ``<tempdir>/<digest>`` (hashed root, faithful children); a
subdirectory stored apart is read with the backend's ``get`` and written into
its parent's tree rather than mended into a temp tree of its own.

The ``digest(path) == values.save(path)`` invariant
---------------------------------------------------

This is the load-bearing property.  ``fleche`` *looks up* a cached call by
``digest(arguments)`` but *stores* it under ``values.save(arguments)``; the two
must agree, or a call that takes or returns a path would never hit.  A record
digests as its ``underlying()`` — ``("FileBlob", name, content)`` and
``("DirectoryBlob", {name: entry})`` — and a :class:`~fleche.digest.Digest` in a
slot digests the same as the value it names, so a record's digest does not
depend on what the store inlined.  The ``Path`` arm of
:func:`~fleche.digest.digest` builds that same shape straight from the
filesystem, ``"FileBlob"`` / ``"DirectoryBlob"`` salts included.

Paths under ``remaining_depth`` and ``remaining_size``
------------------------------------------------------

Because a path is a destructurer, both knobs apply to it exactly as to any
container, and none of them can take content treatment away: a nested path is
read into its record whether the record is then inlined into its parent or
written out.  A file record has depth 1 (its body is a leaf); a directory
record has depth one more than its deepest entry.  So at the default
``remaining_depth=1`` every path gets an entry of its own, and a higher setting
folds small path records into their parents like any other shallow container.
``remaining_size`` decides which file bodies are worth an entry of their own —
which is also what decides whether identical bodies deduplicate.

Records must declare their references
-------------------------------------

A record whose body was stored apart holds a *reference* to it.  That makes it
a node in the value store's reference graph, and anything walking that graph —
:meth:`~fleche.caches.Cache.gc`,
:meth:`~fleche.storage.destructuring.DestructuringMixin.count_reuses` — has to
be told so.  A record that reports no children looks like a leaf, its content
looks unreferenced, and ``gc`` reclaims the bytes out from under it; the entry
survives as a record pointing at nothing, and the next load raises
``KeyError``, which the wrapper reports as an ordinary cache miss.  Silent data
loss, triggered by routine maintenance.

:class:`~fleche.storage.paths.FileBlob` and
:class:`~fleche.storage.paths.DirectoryBlob` declare them like every other
``Digested`` record, through :class:`~fleche.storage.base.ChildItems`.  One
declaration per record type, read by every walker: ``mend`` materializes a
tree by walking the entries, and the sweep finds the record's outgoing edges by
walking :meth:`~fleche.storage.base.ChildItems.child_items`.

The walk reads entries with the backend's ``get`` rather than ``load``, for two
reasons.  Correctness: ``load`` mends, and mending resolves child references
away — a materialized ``Path`` no longer knows which entries it came from.
Cost: mending a stored path means copying its whole tree into a temp
directory, so a graph walk through ``load`` would rebuild every stored file on
disk purely to ask what it points at.

Salting (the tuple idiom)
-------------------------

``FileBlob`` and ``DirectoryBlob`` salt their digests with the class name via the
tuple idiom from :doc:`custom_digests`.  This keeps a ``DirectoryBlob`` from
colliding with a plain ``dict`` carrying the same ``{name: entry}`` mapping, and
a ``FileBlob`` record from colliding with an unrelated value of the same shape.
Note that file *content* needs no such marker: it is plain ``bytes``, and the
"this is a file" information lives in the ``FileBlob`` record (top level) or the
parent ``DirectoryBlob`` entry (inside a tree), never in the content itself.

Choosing content-only
---------------------

There is no separate "anonymous path" type: if you want a file's content without
its name in the key, return the ``bytes``.  There is deliberately no way to make
a *directory's* root name significant — directories are trees, and their root
name is treated as incidental (typically a temp dir).  If a root name carries
meaning, name a *child* meaningfully instead, or wrap the tree's identity in your
own value.

Why paths stop at the SSH boundary
----------------------------------

:class:`~fleche.remote.SshCache` is the one cache where "store this path"
cannot mean what it means everywhere else, because the two sides do not share
a filesystem.  Values cross the wire by cloudpickle, and a pickled ``Path`` is
only its string — so a path handed to the remote is a *name it resolves
itself*.  Three things follow, and each of them is silent:

* ``save_value`` on the remote destructures the path against the
  **server's** disk.  If a file happens to sit at that name it is stored, under
  the digest of *those* bytes; ``digest(path) == values.save(path)`` — the
  invariant the seal in :meth:`~fleche.caches.BaseCache.prepare` rests on —
  is broken, and the record lands under a key no client ever recomputes.
* if nothing sits there, the server raises ``Indigestible`` from the middle of
  an RPC.
* ``load_value`` materializes into a temp directory on the **server** and can
  only ship the name back.  The :class:`TempPath` guard does not survive the
  hop either — ``PurePath.__reduce__`` reconstructs from ``parts`` alone, so
  the ``_temp_root`` attribute is dropped and the class-level ``_live_roots``
  registry is per-process — so the server frees the tree as soon as its own
  reference dies, and the client is left with a dangling name for a filesystem
  it cannot see.

So :class:`~fleche.remote.SshCache` refuses instead, via
:func:`~fleche.storage.paths.find_path` and
:class:`~fleche.remote.RemotePathUnsupported`.  ``find_path`` mirrors
:func:`~fleche.digest.digest`, **not** destructuring: what makes a path
dangerous here is that it decides the key, and ``digest`` reads files inside
namedtuples, sets, and arbitrary iterables that a destructuring save stores
verbatim.  Mirroring the narrower walk would let ``Bundle(path, 0.5)`` cross.  That exception subclasses
:class:`~fleche.storage.SaveError` so the existing two-phase-save degradations
carry it: a path argument becomes a digest-only reference **whose digest was
computed locally**, which keeps the seal intact and lookups correct, and a path
result becomes :class:`~fleche.caches.Rejected`, so the call runs uncached
rather than wrongly cached.

The degradation is deliberately per *argument*, not per call.  ``prepare`` is
the one RPC that carries argument values rather than digests, so a call
carrying a path cannot be shipped whole; it stashes the arguments one at a
time through :class:`~fleche.remote._RemoteValues` instead, and
:meth:`~fleche.call.Call.stash`'s existing per-argument ``SaveError`` fallback
does the rest — only the path arguments are digested-and-not-stored, and their
siblings are stored and remain loadable off the record.  Falling back to the
blanket digest-only admission instead would cost every other argument for the
sake of one path, which is neither what the guard promises nor necessary.  See :ref:`file-remote-caches` for the user-facing
version.

Making paths genuinely work over SSH is a separate feature, tracked in
`issue #829 <https://github.com/pmrv/fleche/issues/829>`_.  It does not go away
because paths are ordinary destructured records: on an
:class:`~fleche.remote.SshCache` the destructuring layer runs on the *server*,
so the path still crosses the wire as a name and ``mend`` still materializes on
the server's disk.  The shape of the fix is visible above, though.  Reading a
path into its record **client-side** (its ``sunder`` with everything kept
inline) yields a ``FileBlob`` / ``DirectoryBlob`` that ships fine and whose
digest is the ``Path`` arm's by construction, so the seal holds.  The load side
needs the server to hand back records unmended, so the client mends into its
own temp directory and owns the :class:`TempPath` lifetime.  That makes #829
the general question of where ``mend`` runs, a change to the RPC surface rather
than to this module.

See also
--------

* :doc:`/usage/file_semantics` — the user-facing contract this implements.
* :doc:`/recipes/files_and_paths` — copy-paste recipes.
* :doc:`/notebooks/Files` — a runnable walkthrough.
* :doc:`custom_digests` — the tuple-digest idiom these blobs use.
