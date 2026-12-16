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

When a part gets an entry of its own
------------------------------------

Two settings of the value backend decide how finely a value is split, and they
work alike.  Each measures every node from the leaves up and holds it against a
limit: a node under both limits is inlined into its parent's entry, and a node
that reaches either becomes an entry of its own, referenced by digest.  The
top-level value always gets an entry.

.. list-table::
   :header-rows: 1
   :stub-columns: 1
   :widths: 20 35 45

   * -
     - ``remaining_depth``
     - ``remaining_size``
   * - measures
     - levels of nesting
     - bytes held, estimated
   * - a leaf
     - 0
     - its own size
   * - a container
     - ``1 + max(child depths)``
     - the sum of its children's sizes; a child with an entry of its own adds 0
   * - splits off at
     - ``depth >= remaining_depth``
     - ``size >= remaining_size``
   * - bounds
     - how deeply an entry nests
     - how big an entry gets

Both figures below split the same value, so their panels compare directly.
Because entries are content-addressed, a value's digest does not depend on how
it was split: the same value yields the same key under any setting, which is
why one set of digest labels serves every panel.

By depth
^^^^^^^^

Depth is measured *up from the leaves*: a scalar (a number, :class:`str`,
:class:`bytes`, ``None``, a :mod:`datetime` date, time or timedelta,
``np.bool_``, ``pd.NA``, a :func:`~collections.namedtuple`) has depth 0, and a
container has depth ``1 + max(child depths)``.  This is not the distance from
the root: two siblings can have different depths.

.. image:: ../figures/remaining_depth.svg
   :alt: The same nested value partitioned into storage entries at
         remaining_depth 0, 1, 2, and 3.
   :width: 100%

With ``remaining_depth = 0`` every node is stored separately: maximal
splitting and maximal sharing between saves.  With ``remaining_depth = 1``
scalars are inlined into their parent container, so a flat list of numbers is
a single entry while nested sub-collections still split off.  Higher values
produce fewer, larger entries and less structural sharing.

Depth ignores how big a value is.  With ``remaining_depth = 1`` a large array
is inlined into its parent like an integer, so every entry that holds the array
stores a copy of it.

By size
^^^^^^^

Size is measured up from the leaves too: a node holds its own bytes plus those
of the children inlined into it.  A child with an entry of its own adds
nothing, since its parent keeps only its digest.  So small values fold upward
until together they are worth an entry, and a large one gets an entry as soon
as it is reached, and is stored once however many entries refer to it.

.. image:: ../figures/remaining_size.svg
   :alt: The same nested value partitioned into storage entries at
         remaining_size 8, 16, 24, and 40.
   :width: 100%

Every scalar here counts 8 bytes.  At ``remaining_size = 8`` each scalar
splits off, and the lists, left holding nothing, fold into the root.  At ``16``
the two inner pairs split off, and ``[3, [4, 5]]``, holding only ``3`` once
``[4, 5]`` is gone, folds into the root: a layout no ``remaining_depth``
produces.  At ``24`` and ``40`` the layouts match depth 2 and 3.

Sizes are estimates, read from what is cheap and never by serializing.
``bytes`` and ``str`` count their length, other scalars eight bytes, and
containers only their children.  With the sister packages installed, numpy
arrays count ``nbytes``, pandas containers ``memory_usage`` and ASE ``Atoms``
the bytes of their per-atom arrays.

Both together
^^^^^^^^^^^^^

A node gets an entry of its own when it reaches either limit.  Size never keeps
together what depth splits, so entries come out about ``remaining_size`` big
only when ``remaining_depth`` is high enough not to split them first.  With
``remaining_depth = 1``, for example, every list of the value above splits by
depth whatever ``remaining_size`` says.

Both settings are set per value backend in your ``fleche.toml`` cache section;
see :ref:`configuring-destructuring` in the configuration reference for the
syntax and defaults.

Folding by size
---------------

Depth ignores how big a value is.  With ``remaining_depth = 1`` a large array
is inlined into its parent like an integer, so every entry that holds the array
stores a copy of it.  The optional ``remaining_size`` setting of the value backend bounds that: a value gets an entry of its own once it holds about
``remaining_size`` bytes.  A value holds its own bytes plus those of the
children inlined into it.  A child with an entry of its own adds nothing, since
its parent keeps only its digest.  Small values thus fold upward until together
they are worth an entry, and a large one is stored once however many entries
refer to it.

A value gets an entry of its own when it reaches either limit,
``remaining_depth`` or ``remaining_size``.  So entries come out about
``remaining_size`` big only when ``remaining_depth`` is high enough not to split
them first.

Sizes are estimates, read from what is cheap and never by serializing.
``bytes`` and ``str`` count their length, other scalars eight bytes, and
containers only their children.  With the sister packages installed, numpy
arrays count ``nbytes``, pandas containers ``memory_usage`` and ASE ``Atoms``
the bytes of their per-atom arrays.

.. _digests-in-results:

Never store a ``Digest`` inside a value
---------------------------------------

.. danger::

   Never return a :class:`~fleche.digest.Digest` from a cached function, and
   never put one anywhere inside its result — not as a dict value, a list or
   tuple item, or a dataclass/attrs field.  This covers call keys from
   ``func.digest(...)``, digests from :func:`fleche.D`, and value digests from
   :func:`fleche.digest.digest`.

The references the parent entry keeps in place of its stored parts *are*
:class:`~fleche.digest.Digest` instances.  A ``Digest`` that is part of your
data looks exactly like one of them, so on load it is followed as a reference
to a value entry instead of being returned as itself:

- If it is a **call key** (``func.digest(...)``) nested in the result, no
  value entry has that key: the save succeeds and ``func.contains(...)`` is
  ``True``, but every ``func.load(...)`` raises :class:`KeyError`.
- If it is a **value digest**, nested or returned directly, the load silently
  returns the stored value it names in place of the digest.

A call key returned directly happens to round-trip today; do not rely on it.

Every value backend behaves this way, and fleche does not currently reject
such results on save, so nothing warns you until the first load.

.. code-block:: python

   @fleche
   def view(x):
       return {"fit": fit.digest(x)}        # WRONG: .load() raises KeyError

   @fleche
   def view(x):
       return {"fit": str(fit.digest(x))}   # a plain str round-trips

Prefer not to embed keys in results at all: a call's key and its stored
argument digests already *are* its provenance, so recompute them where you
need them with ``func.digest(...)`` or ``func.query(...)``.  If you must keep a
key as data, convert it to a plain :class:`str` first.

Special cases
-------------

A few kinds of value deliberately break the pattern:

.. image:: ../figures/special_cases.svg
   :alt: Four panels showing opaque objects, depth-infinity propagation,
         namedtuples versus plain tuples, and empty containers.
   :width: 100%

**Opaque objects.**  Values with no registered destructurer — sets, arbitrary
objects — are assigned depth ∞ and count no size.  They can never be inlined
and always get an entry of their own, at every ``remaining_depth`` and
``remaining_size``.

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
field that would be opaque on its own.  Its size counts its scalar fields
only, so a large array in a namedtuple goes uncounted.

**Empty containers.**  ``[]``, ``()``, and ``{}`` count as scalars (depth 0,
size 0): there is nothing to split, so they inline with their parent like any
other leaf.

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
