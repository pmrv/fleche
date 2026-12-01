Destructuring
=============

Most value backends (``"memory"``, ``"pickle"``, ``"cloudpickle"``, ``"dill"``,
``"bagofholding_hdf"``) do not store a collection as one opaque blob.  Instead
they *destructure* it: the collection is recursively taken apart, each part is
stored as its own entry under the SHA-256 digest of its content, and the parent
entry keeps digest references in place of the parts it lost.  On load the
references are followed and the original nesting is reassembled ("mended") —
the process is invisible to the caller.

Because entries are keyed by content, destructuring deduplicates: any
sub-structure that appears in more than one saved value — or many times inside
the same value — is stored exactly once.

Containers that are destructured: :class:`list`, :class:`tuple`,
:class:`dict`, :mod:`dataclasses` instances, ``attrs`` instances, and, with
fleche-numpy installed, numpy arrays of ``dtype=object``.  Scalars are leaves,
and so are namedtuples and the types the :doc:`plugins <../plugins>` declare
as such; everything else is treated as an opaque leaf.

Deduplication
-------------

The figure below shows two saved values that share the sub-list ``[2, 3]``.
The sub-list digests identically in both saves, so the second save finds the
entry already present; each parent stores a digest reference in its place.

.. image:: ../figures/dedup_forest.svg
   :alt: Two nested values sharing a sub-list, stored as a flat forest of
         three entries where the shared sub-list appears once.
   :width: 100%

The digest labels are real — the layouts in all figures on this page are built
in code in the :doc:`Destructuring notebook <../notebooks/Destructuring>`,
which reproduces every label shown here.

The ``remaining_depth`` parameter
---------------------------------

How finely a value is split is controlled by the ``remaining_depth`` option of
the value backend (integer, default ``1``).  Depth is measured *up from the
leaves*: a scalar (a number, :class:`str`, :class:`bytes`, ``None``, a
:mod:`datetime` date, time or timedelta, ``np.bool_``, ``pd.NA``, a
:func:`~collections.namedtuple`) has depth 0,
and a container has depth ``1 + max(child depths)``.  Note that this is not
the distance from the root — two siblings can have different depths.

The rule is a single comparison:

* a node whose depth is **less than** ``remaining_depth`` is inlined into its
  parent's entry;
* a node whose depth is **greater than or equal to** ``remaining_depth``
  becomes an entry of its own, referenced by digest.

.. image:: ../figures/remaining_depth.svg
   :alt: The same nested value partitioned into storage entries at
         remaining_depth 0, 1, 2, and 3.
   :width: 100%

With ``remaining_depth = 0`` every node is stored separately — maximal
splitting and maximal sharing between saves.  With the default
``remaining_depth = 1`` scalars are inlined into their parent container, so a
flat list of numbers is a single entry while nested sub-collections still
split off.  Higher values produce fewer, larger entries and less structural
sharing.  The top-level value always gets an entry, whatever the setting.

Because entries are content-addressed, a value's digest does not depend on how
it was split: the same value saved under any ``remaining_depth`` yields the
same key (which is why one set of digest labels serves all four panels above).

``remaining_depth`` is set per value backend in your ``fleche.toml`` cache
section — see :ref:`configuring-destructuring` in the configuration reference
for the syntax.

Splitting by size
-----------------

Folding by depth puts a large value inside every entry that holds it.  The
optional ``split_level`` setting of the value backend gives values of about
``2**split_level`` bytes or more an entry of their own, so they are stored once
however many entries refer to them.  For example, ``20`` is about 1 MiB and
``24`` about 16 MiB.  Unset, nothing is split by size.

A value split this way keeps its depth: its parent still folds by
``remaining_depth`` and refers to it by digest.  Only the types that know their
size take part, judged without serializing them: ``bytes`` and ``str`` by
length, and with the sister packages installed, numpy arrays by ``nbytes``,
pandas containers by ``memory_usage`` (object columns count their references
only) and ASE ``Atoms`` by the bytes of their per-atom arrays.  Other values
are never split by size.

Special cases
-------------

A few kinds of value deliberately break the depth pattern:

.. image:: ../figures/special_cases.svg
   :alt: Four panels showing opaque objects, depth-infinity propagation,
         namedtuples versus plain tuples, and empty containers.
   :width: 100%

**Opaque objects.**  Values with no registered destructurer — sets, arbitrary
objects — are assigned depth ∞.  They can never be inlined and always get an
entry of their own, at every ``remaining_depth``.

**∞ propagates upward.**  Since a container's depth is
``1 + max(child depths)``, a container holding an opaque value is depth ∞ as
well and also splits at every setting.

**Types declared by the plugins.**  The :doc:`plugins <../plugins>` declare
how their types are stored; see the page of each.  Without the package
installed, its types are opaque.

**Namedtuples.**  A plain tuple destructures normally, but a
:func:`~collections.namedtuple` is never taken apart: its constructor does not
accept a single iterable the way :class:`tuple` does.  It counts as a scalar
(depth 0) instead and inlines whole into its parent, fields included — even a
field that would be opaque on its own.

**Empty containers.**  ``[]``, ``()``, and ``{}`` count as scalars (depth 0):
there is nothing to split, so they inline with their parent like any other
leaf.

**Records are rebuilt without construction.**  A destructured dataclass or
attrs instance is read back via :py:meth:`object.__new__` plus
:py:meth:`object.__setattr__` for each field, bypassing ``__init__``,
``__post_init__``, attrs converters and attrs validators.  Validators do not
re-run on load, and attributes that are not fields (set in ``__post_init__``,
say) are not stored and do not come back.  Make sure your validators express
*invariants of the data*, not *side effects to perform on construction*.

**Records with pickle hooks are stored whole.**  A dataclass or attrs instance
whose class has any pickle hook other than :class:`object`'s —
``__getstate__``, ``__setstate__``, ``__reduce__``, ``__reduce_ex__``,
``__getnewargs__`` or ``__getnewargs_ex__``, its own or inherited — is never
taken apart.  It is opaque (depth ∞), and the backend's serializer pickles it,
so the hooks run in both directions.  That includes the hooks ``dataclasses``
writes for frozen slotted classes and ``attrs`` writes for slotted ones (the
default for ``attrs.define``), so those records are stored whole too.  Their
digest is unaffected.

Extending and inspecting
------------------------

:func:`~fleche.storage.register_destructurer` teaches the storage to split
additional container types; see :doc:`../dev/extending_destructurer` for the
registration contract.

Two introspection helpers expose the reference graph without mending:
:meth:`~fleche.storage.destructuring.DestructuringMixin.child_digests` returns
the digests an entry references directly (the arrows in the figures), and
:meth:`~fleche.storage.destructuring.DestructuringMixin.count_reuses` tallies
how often each entry is referenced by others — useful for spotting shared
structure and for GC-style audits.

Trying it out
-------------

The :doc:`Destructuring notebook <../notebooks/Destructuring>` rebuilds every
layout shown on this page in a ``ValueMemory`` storage and prints the raw
entries, so you can experiment with your own values.
