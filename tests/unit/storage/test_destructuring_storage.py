import pytest
from collections import namedtuple, Counter, defaultdict, OrderedDict
from dataclasses import dataclass
from hypothesis import given, settings, HealthCheck, strategies as st
from fleche.storage import ChildItems, ValueMixin, DestructuringMixin
from fleche.storage.memory import MemoryBackend
from fleche.storage.base import ChildItems
from fleche.storage.destructuring import (
    DigestedDataclass,
    DigestedDict,
    DigestedIterable,
    DigestedMapping,
    Digested,
)
from fleche.digest import digest, Digest

from tests.strategies import st_base_values, st_nested_values, st_key_values, namedtuples


@dataclass(frozen=True)
class DestructuringMemory(DestructuringMixin, ValueMixin, MemoryBackend):
    """Test-only class: DestructuringMixin layered on top of ValueMixin + MemoryBackend."""
    __hash__ = object.__hash__


@pytest.fixture
def ds():
    # remaining_depth=0 (full splitting) so raw stored records expose the
    # Digested* structure these tests assert on.
    return DestructuringMemory(storage={}, remaining_depth=0)


def make_ds(remaining_depth=0):
    return DestructuringMemory(storage={}, remaining_depth=remaining_depth)


# ---- Roundtrip tests ----


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st_nested_values)
def test_roundtrip(ds, value):
    """Any nested value survives a save/load roundtrip."""
    key = ds.save(value)
    assert ds.load(key) == value


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st_nested_values)
def test_save_is_deterministic(ds, value):
    """Saving the same value twice yields the same key."""
    assert ds.save(value) == ds.save(value)


def test_evict(ds):
    data = [1, 2]
    key = ds.save(data)
    assert key in ds.list()

    ds.evict(key)
    assert key not in ds.list()
    with pytest.raises(KeyError):
        ds.load(key)


# ---- Hash transparency tests (req 1) ----
# Digested classes must hash exactly the way their underlying containers do,
# even when some values have been replaced by Digests.

st_scalars = st.one_of(
    st.integers(), st.floats(allow_nan=False), st.text(), st.binary(), st.booleans(),
)


@pytest.mark.parametrize("container", [list, tuple])
@given(st.lists(st_base_values, min_size=1, max_size=6))
def test_digest_transparency_iterable_all_digests(container, items):
    """DigestedIterable whose items are all Digests hashes like the original container."""
    c = container(items)
    di = DigestedIterable(container(digest(v) for v in items))
    assert digest(di) == digest(c)


@pytest.mark.parametrize("container", [list, tuple])
@given(st.lists(st_base_values, min_size=2, max_size=6))
def test_digest_transparency_iterable_mixed(container, items):
    """DigestedIterable with mixed plain and Digest items still hashes like the original."""
    c = container(items)
    # inline first item, store rest as Digest
    mixed = container([items[0]] + [digest(v) for v in items[1:]])
    di = DigestedIterable(mixed)
    assert digest(di) == digest(c)


@given(st.dictionaries(st_key_values, st_base_values, min_size=1, max_size=6))
def test_digest_transparency_dict_all_digests(d):
    """DigestedMapping whose keys and values are all Digests hashes like the original dict."""
    dd = DigestedMapping({digest(k): digest(v) for k, v in d.items()})
    assert digest(dd) == digest(d)


@given(st.dictionaries(st_key_values, st_base_values, min_size=2, max_size=6))
def test_digest_transparency_dict_mixed(d):
    """DigestedMapping with mixed plain and Digest entries still hashes like the original."""
    items = list(d.items())
    # inline first key-value pair, digest the rest
    mixed = {items[0][0]: items[0][1]}
    mixed.update({digest(k): digest(v) for k, v in items[1:]})
    dd = DigestedMapping(mixed)
    assert digest(dd) == digest(d)


# ---- Tests for mend ----


@pytest.mark.parametrize("container", [list, tuple])
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st_base_values, min_size=1, max_size=6))
def test_digested_iterable_mend_roundtrip(container, ds, items):
    """DigestedIterable stored by ds can be re-assembled via mend."""
    c = container(items)
    key = ds.save(c)
    # Access the raw stored value directly from the backend dict (bypasses mend)
    raw = ds.storage[key]
    assert isinstance(raw, DigestedIterable)
    assert raw.mend(ds) == c


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.dictionaries(st.text(), st_base_values, min_size=1, max_size=6))
def test_digested_dict_mend_roundtrip(ds, d):
    """DigestedMapping stored by ds can be re-assembled via mend."""
    key = ds.save(d)
    # Access the raw stored value directly from the backend dict (bypasses mend)
    raw = ds.storage[key]
    assert isinstance(raw, DigestedMapping)
    assert raw.mend(ds) == d


# ---- Tests for remaining_depth ----


@pytest.mark.parametrize("container", [list, tuple])
@given(st.lists(st_scalars, min_size=1, max_size=6))
def test_remaining_depth_m1_destructures_everything(container, items):
    """With remaining_depth=-1, every element (including scalars) gets its own storage slot."""
    ds = make_ds(remaining_depth=-1)
    key = ds.save(container(items))
    raw = ds.storage[key]
    assert isinstance(raw, DigestedIterable)
    assert all(isinstance(i, Digest) for i in raw.items)


@pytest.mark.parametrize("container", [list, tuple])
@given(st.lists(st_scalars, min_size=1, max_size=6))
def test_remaining_depth_1_inlines_scalars(container, items):
    """With remaining_depth=1, scalar elements are inlined; the container is stored as a plain container (req 3)."""
    ds = make_ds(remaining_depth=1)
    c = container(items)
    key = ds.save(c)
    raw = ds.storage[key]
    # All scalars inlined → no DigestedIterable wrapper, just the plain container
    assert raw == c
    assert type(raw) is container
    assert ds.load(key) == c


@pytest.mark.parametrize("container", [list, tuple])
def test_remaining_depth_1_still_destructures_nested(container):
    """With remaining_depth=1, nested containers (depth > 1) are still stored separately."""
    ds = make_ds(remaining_depth=1)
    data = container([1, [2, 3]])
    key = ds.save(data)
    raw = ds.storage[key]
    assert isinstance(raw, DigestedIterable)
    assert raw.items[0] == 1
    assert isinstance(raw.items[1], Digest)
    assert ds.load(key) == data


@pytest.mark.parametrize("container", [list, tuple])
def test_remaining_depth_2_inlines_flat_list(container):
    """With remaining_depth=2, a flat list (depth 1) inside another list is inlined (req 3)."""
    ds = make_ds(remaining_depth=2)
    data = container([1, [2, 3]])
    key = ds.save(data)
    raw = ds.storage[key]
    # All children inlined → stored as plain container, no DigestedIterable
    assert raw == data
    assert ds.load(key) == data


@pytest.mark.parametrize("container", [list, tuple])
def test_remaining_depth_2_destructures_deeper(container):
    """With remaining_depth=2, a list nested 3 deep is still stored separately."""
    ds = make_ds(remaining_depth=2)
    data = container([1, [[2]]])
    key = ds.save(data)
    raw = ds.storage[key]
    assert isinstance(raw, DigestedIterable)
    assert raw.items[0] == 1
    assert isinstance(raw.items[1], Digest)
    assert ds.load(key) == data


@given(remaining_depth=st.integers(min_value=0, max_value=5))
def test_remaining_depth_roundtrip_nested(remaining_depth):
    """Any remaining_depth correctly roundtrips nested data."""
    ds = make_ds(remaining_depth=remaining_depth)
    data = {"a": 1, "b": [2, [3, 4]], "c": (5,)}
    key = ds.save(data)
    assert ds.load(key) == data


def test_remaining_depth_reduces_storage_slots():
    """Higher remaining_depth should use fewer storage slots."""
    ds0 = make_ds(remaining_depth=0)
    ds2 = make_ds(remaining_depth=2)

    data = [1, 2, [3, 4]]
    ds0.save(data)
    ds2.save(data)

    assert len(list(ds2.list())) < len(list(ds0.list()))


# Draws from st_nested_values like test_count_reuses_nonnegative below, so the
# same cold-runner deadline problem applies (seen at 404ms on CI).
@settings(deadline=None)
@given(
    value=st_nested_values,
    write_depth=st.integers(min_value=0, max_value=5),
    read_depth=st.integers(min_value=0, max_value=5),
)
def test_cross_depth_roundtrip(value, write_depth, read_depth):
    """Data written at one remaining_depth is readable at any other."""
    shared = {}
    writer = DestructuringMemory(storage=shared, remaining_depth=write_depth)
    reader = DestructuringMemory(storage=shared, remaining_depth=read_depth)
    key = writer.save(value)
    assert reader.load(key) == value


@pytest.mark.parametrize("data", [[], (), {}])
def test_remaining_depth_empty_containers(data):
    """Empty containers with remaining_depth > 0 round-trip correctly."""
    ds = make_ds(remaining_depth=2)
    key = ds.save(data)
    loaded = ds.load(key)
    assert loaded == data
    assert type(loaded) is type(data)


# ---- Plain-container passthrough (req 3) ----


@pytest.mark.parametrize("container", [list, tuple])
def test_plain_container_stored_when_all_inline(container):
    """When all elements are inlined, the container is stored without a Digested wrapper."""
    ds = make_ds(remaining_depth=10)
    data = container([1, 2, container([3, 4])])
    key = ds.save(data)
    raw = ds.storage[key]
    # Everything fits within remaining_depth → plain container, no DigestedIterable
    assert not isinstance(raw, Digested)
    assert raw == data


def test_plain_dict_stored_when_all_inline():
    """When all dict entries are inlined, the dict is stored without a DigestedMapping wrapper."""
    ds = make_ds(remaining_depth=10)
    data = {"a": 1, "b": [2, 3]}
    key = ds.save(data)
    raw = ds.storage[key]
    assert not isinstance(raw, Digested)
    assert raw == data


# ---- Namedtuple tests ----

Point = namedtuple('Point', ['x', 'y'])
Triple = namedtuple('Triple', ['a', 'b', 'c'])


def test_namedtuple_roundtrip(ds):
    """A namedtuple survives a save/load roundtrip as the same type."""
    p = Point(x=1, y=2)
    key = ds.save(p)
    loaded = ds.load(key)
    assert loaded == p
    assert type(loaded) is Point


def test_namedtuple_not_destructured(ds):
    """Namedtuples are stored atomically, not wrapped in DigestedIterable."""
    p = Point(x=3, y=4)
    key = ds.save(p)
    raw = ds.storage[key]
    assert not isinstance(raw, DigestedIterable)
    assert type(raw) is Point


def test_namedtuple_in_list_roundtrip(ds):
    """A namedtuple inside a list is preserved through the roundtrip."""
    data = [Point(x=1, y=2), 42, "hello"]
    key = ds.save(data)
    loaded = ds.load(key)
    assert loaded == data
    assert type(loaded[0]) is Point


def test_namedtuple_in_dict_roundtrip(ds):
    """A namedtuple stored as a dict value round-trips correctly."""
    data = {"point": Point(x=5, y=6), "other": 99}
    key = ds.save(data)
    loaded = ds.load(key)
    assert loaded == data
    assert type(loaded["point"]) is Point


def test_namedtuple_nested_in_list_not_destructured(ds):
    """Namedtuple nested inside a list is stored atomically (not broken apart)."""
    p = Point(x=7, y=8)
    data = [p, 1]
    key = ds.save(data)
    raw = ds.storage[key]
    assert isinstance(raw, DigestedIterable)
    # At remaining_depth=0 the namedtuple child is stored separately, like any
    # scalar, but when retrieved it must still be a Point, not a plain tuple.
    assert raw.items[0] == digest(p)
    assert type(ds.storage[digest(p)]) is Point
    loaded = ds.load(key)
    assert type(loaded[0]) is Point


def test_namedtuple_inlined_like_scalar():
    """A namedtuple has depth 0: at remaining_depth=1 it inlines whole into its parent."""
    ds = make_ds(remaining_depth=1)
    p = Point(x=7, y=8)
    key = ds.save([p, 1])
    # nothing is referenced, so the parent is stored plain, Point and all
    assert ds.storage[key] == [p, 1]
    assert type(ds.storage[key][0]) is Point
    assert set(ds.storage) == {key}
    assert ds.load(key) == [p, 1]


def test_namedtuple_counts_as_depth_zero_child():
    """A list of namedtuples has depth 1, so remaining_depth=2 inlines it into its parent."""
    ds = make_ds(remaining_depth=2)
    inner = [Point(1, 2), Point(3, 4)]
    key = ds.save([inner, 5])
    assert ds.storage[key] == [inner, 5]
    assert set(ds.storage) == {key}
    assert ds.load(key) == [inner, 5]


# Each example may create a fresh namedtuple class, which can blow the default
# 200ms deadline on a cold CI runner and get flagged as flaky (as for
# test_count_reuses_nonnegative below).
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
@given(namedtuples(st_base_values))
def test_namedtuple_hypothesis_roundtrip(ds, nt):
    """Hypothesis-generated namedtuples round-trip with their type preserved."""
    key = ds.save(nt)
    loaded = ds.load(key)
    assert loaded == nt
    assert type(loaded) is type(nt)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
@given(namedtuples(st_base_values))
def test_namedtuple_hypothesis_not_destructured(ds, nt):
    """Hypothesis-generated namedtuples are never stored as DigestedIterable."""
    key = ds.save(nt)
    raw = ds.storage[key]
    assert not isinstance(raw, DigestedIterable)
    assert type(raw) is type(nt)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
@given(namedtuples(st_base_values))
def test_namedtuple_save_is_deterministic(ds, nt):
    """Saving the same namedtuple twice yields the same key."""
    assert ds.save(nt) == ds.save(nt)


# ---- Digest element in container (_intern_rec early-return, destructuring.py:116) ----


def test_digest_element_in_list_as_reference(ds):
    """A Digest inside a list is treated as a back-reference to a stored value.

    Exercises the ``if isinstance(value, digest.Digest): return value, -1``
    guard in _intern_rec (destructuring.py line 116), which fires when the
    recursive traversal encounters an already-digested sub-value.
    """
    inner = "inner_value"
    inner_key = ds.save(inner)  # stores "inner_value" under digest("inner_value")
    # Save a list whose first element is an existing Digest reference.
    outer_key = ds.save([inner_key, 1])
    loaded = ds.load(outer_key)
    # The Digest is resolved back to its stored value via back-reference.
    assert loaded[0] == inner
    assert loaded[1] == 1


# ---- count_reuses ----


def test_count_reuses_empty_storage():
    """Empty storage produces an empty counter."""
    ds = make_ds()
    assert ds.count_reuses() == {}


def test_count_reuses_scalar():
    """A scalar stored directly has no sub-references; its count is 0."""
    ds = make_ds()
    key = ds.save(42)
    hits = ds.count_reuses()
    assert hits[key] == 0
    assert set(hits.keys()) == {key}


def test_count_reuses_flat_list_children_referenced_once():
    """Elements of a flat list (remaining_depth=0) are each referenced once by the parent."""
    ds = make_ds(remaining_depth=0)
    data = [1, 2, 3]
    outer_key = ds.save(data)
    sub_keys = {digest(v) for v in data}

    hits = ds.count_reuses()

    assert hits[outer_key] == 0
    for k in sub_keys:
        assert hits[k] == 1


def test_count_reuses_shared_sub_list():
    """When two outer lists share the same inner list, that inner list's count is 2."""
    ds = make_ds(remaining_depth=0)
    inner = [2, 3]
    k1 = ds.save([1, inner])
    k2 = ds.save([4, inner])
    inner_key = digest(inner)

    hits = ds.count_reuses()

    assert hits[inner_key] == 2
    assert hits[k1] == 0
    assert hits[k2] == 0


def test_count_reuses_all_keys_present():
    """count_reuses always includes every key returned by list(), even if count is 0."""
    ds = make_ds(remaining_depth=0)
    ds.save([10, 20])
    all_storage_keys = set(ds.list())
    hits = ds.count_reuses()
    assert set(hits.keys()) == all_storage_keys


def test_count_reuses_dict_keys_and_values_counted():
    """Digest references in both dict keys and values are counted."""
    ds = make_ds(remaining_depth=0)
    data = {1: [2, 3]}
    ds.save(data)

    inner_key = digest([2, 3])
    hits = ds.count_reuses()

    assert hits[inner_key] == 1
    # The key half.  Without this line, dropping the keys from
    # DigestedMapping.child_items passes the whole suite.
    assert hits[digest(1)] == 1


def test_count_reuses_inlined_scalars_not_double_counted():
    """With remaining_depth=1 scalars are inlined; no sub-keys are created, all counts are 0."""
    ds = make_ds(remaining_depth=1)
    ds.save([1, 2, 3])
    hits = ds.count_reuses()
    assert len(hits) == 1
    assert list(hits.values()) == [0]


# Each example builds, digests and stores a freshly generated nested value —
# dataclass and namedtuple classes included — which can blow the default 200ms
# deadline on a cold CI runner and get flagged as flaky.
@settings(deadline=None)
@given(st_nested_values)
def test_count_reuses_nonnegative(value):
    """All reuse counts are non-negative for any stored value."""
    ds = make_ds(remaining_depth=0)
    ds.save(value)
    hits = ds.count_reuses()
    assert all(v >= 0 for v in hits.values())


# ---- child_items: the one declaration every reader walks ----


@dataclass
class Holder:
    """One slot small enough to inline, one big enough to be stored."""

    small: int
    big: list


def test_child_items_declares_every_slot_with_its_label():
    """The ``(label, child)`` pairs each built-in wrapper reports.

    Asserted directly rather than through ``child_digests``, which discards the
    labels and filters the children down to the ``Digest`` ones — the two
    halves of the declaration most easily got wrong, and the two that no
    other test reads.
    ``DigestedFields`` is the built-in whose labels have to map back to
    attribute names, because its ``mend`` sets them.
    """
    ds = make_ds(remaining_depth=0)

    iterable = ds.load_raw(ds.save([1, 2]))
    assert isinstance(iterable, DigestedIterable)
    assert iterable.child_items() == [(None, digest(1)), (None, digest(2))]

    # Keys first, then values: a key stored under its own digest is a child too.
    mapping = ds.load_raw(ds.save({1: [2, 3]}))
    assert isinstance(mapping, DigestedMapping)
    assert mapping.child_items() == [(None, digest(1)), (None, digest([2, 3]))]

    # At the default depth a record keeps whichever slots were small enough to
    # inline, so this also pins "every slot, whether or not it holds a Digest".
    shallow = make_ds(remaining_depth=1)
    fields = shallow.load_raw(shallow.save(Holder(small=7, big=[1, 2, 3])))
    assert isinstance(fields, DigestedDataclass)
    assert fields.child_items() == [("small", 7), ("big", digest([1, 2, 3]))]

    # Same for a mapping, whose halves inline independently: here the key is
    # written out and the value is not.
    mixed = shallow.load_raw(shallow.save({("a", "b"): 1}))
    assert isinstance(mixed, DigestedMapping)
    assert mixed.child_items() == [(None, digest(("a", "b"))), (None, 1)]


def test_an_incomplete_child_items_subclass_cannot_be_instantiated():
    """A record type cannot join the reference graph halfway.

    ``child_items`` is abstract so that a record type which forgets it fails at
    instantiation, rather than reporting no children and having ``gc`` reclaim
    its sub-values — a ``KeyError`` on the next load, reported as a cache miss.
    """
    with pytest.raises(TypeError, match="child_items"):
        type("Incomplete", (ChildItems,), {})()


# ---- Mapping subclass destructuring ----
# DigestedMapping is generic over Mapping, mirroring how DigestedIterable is
# generic over list/tuple: ``sunder`` and ``mend`` reconstruct via
# ``type(value)(...)``.  Only the exact types on the _DESTRUCTURERS allowlist
# (dict, OrderedDict) are destructured; subclasses may repurpose that
# constructor (defaultdict, Counter) and are stored verbatim as opaque values.


def test_ordereddict_roundtrip(ds):
    """OrderedDict round-trips with its type and order preserved."""
    od = OrderedDict([("b", 1), ("a", 2), ("c", 3)])
    key = ds.save(od)
    loaded = ds.load(key)
    assert loaded == od
    assert type(loaded) is OrderedDict
    assert list(loaded) == ["b", "a", "c"]


def test_ordereddict_is_destructured(ds):
    """OrderedDict is wrapped in a DigestedMapping whose items preserve the mapping type."""
    od = OrderedDict([("a", 1), ("b", [2, 3])])
    key = ds.save(od)
    raw = ds.storage[key]
    assert isinstance(raw, DigestedMapping)
    assert type(raw.items) is OrderedDict


def test_ordereddict_digest_transparency():
    """DigestedMapping wrapping an OrderedDict hashes like the original OrderedDict."""
    od = OrderedDict([("a", 1), ("b", 2)])
    dd = DigestedMapping(OrderedDict((digest(k), digest(v)) for k, v in od.items()))
    assert digest(dd) == digest(od)


def test_ordereddict_digest_distinct_from_dict():
    """OrderedDict and dict with the same entries hash differently — verify we preserve that."""
    od = OrderedDict([("a", 1), ("b", 2)])
    d = {"a": 1, "b": 2}
    assert digest(od) != digest(d)
    ds_local = make_ds()
    assert ds_local.save(od) != ds_local.save(d)


def test_empty_ordereddict_roundtrip(ds):
    """An empty OrderedDict is stored verbatim and round-trips as OrderedDict."""
    od = OrderedDict()
    key = ds.save(od)
    raw = ds.storage[key]
    assert not isinstance(raw, Digested)
    loaded = ds.load(key)
    assert loaded == od
    assert type(loaded) is OrderedDict


def test_ordereddict_mend_preserves_type(ds):
    """The raw DigestedMapping's mend reconstructs an OrderedDict, not a plain dict."""
    od = OrderedDict([("a", 1), ("b", 2)])
    key = ds.save(od)
    raw = ds.storage[key]
    assert isinstance(raw, DigestedMapping)
    mended = raw.mend(ds)
    assert type(mended) is OrderedDict
    assert mended == od


def test_ordereddict_nested_in_dict_roundtrip(ds):
    """An OrderedDict nested in a regular dict is preserved through destructuring."""
    data = {"inner": OrderedDict([("x", 1), ("y", 2)]), "other": 42}
    key = ds.save(data)
    loaded = ds.load(key)
    assert loaded == data
    assert type(loaded["inner"]) is OrderedDict
    assert list(loaded["inner"]) == ["x", "y"]


def test_dict_nested_in_ordereddict_roundtrip(ds):
    """A plain dict value inside an OrderedDict round-trips with both types preserved."""
    data = OrderedDict([("a", {"x": 1, "y": 2}), ("b", 3)])
    key = ds.save(data)
    loaded = ds.load(key)
    assert loaded == data
    assert type(loaded) is OrderedDict
    assert type(loaded["a"]) is dict


# ---- Off-allowlist container types are opaque ----


def test_defaultdict_is_opaque(ds):
    """defaultdict is off the allowlist: its constructor wants a factory, not pairs."""
    dd = defaultdict(list, {"a": [1], "b": [2, 3]})
    key = ds.save(dd)
    assert not isinstance(ds.storage[key], Digested)
    loaded = ds.load(key)
    assert type(loaded) is defaultdict
    assert loaded == dd


def test_counter_is_opaque(ds):
    """Counter is off the allowlist: its constructor would count the pairs."""
    cnt = Counter({"a": 5, "b": 6})
    key = ds.save(cnt)
    assert not isinstance(ds.storage[key], Digested)
    loaded = ds.load(key)
    assert type(loaded) is Counter
    assert loaded == cnt


def test_dict_subclass_is_opaque(ds):
    """Even a well-behaved dict subclass is opaque until opted in explicitly."""

    class MyDict(dict):
        pass

    md = MyDict({"a": 1, "b": [2, 3]})
    key = ds.save(md)
    assert not isinstance(ds.storage[key], Digested)
    loaded = ds.load(key)
    assert type(loaded) is MyDict
    assert loaded == md


def test_list_subclass_is_opaque(ds):
    """List subclasses are opaque too — same exact-type rule as mappings."""

    class MyList(list):
        pass

    ml = MyList([1, [2, 3]])
    key = ds.save(ml)
    assert not isinstance(ds.storage[key], Digested)
    loaded = ds.load(key)
    assert type(loaded) is MyList
    assert loaded == ml


# DirectoryBlob is now an opaque type owned by PathValueMixin (see
# tests/unit/storage/test_paths.py for its end-to-end coverage).  DestructuringMixin
# leaves it alone — no match arm catches it — so it has no presence here.
# ---- Inlined wrappers ----
#
# A wrapper shallow enough to be inlined into its parent can still hold a
# reference further down.  Wrappers then mark the whole path from the entry's
# root to the reference, plain subtrees stay plain, and load and GC descend
# into the inlined wrappers.  Reachable with explicit Digest elements today.


def test_inlined_wrapper_is_mended():
    ds = make_ds(remaining_depth=2)
    ref = ds.save((7, (8, 9)))
    key = ds.save([[1, ref]])
    raw = ds.storage[key]
    assert isinstance(raw, DigestedIterable)
    assert isinstance(raw.items[0], DigestedIterable)
    assert ds.load(key) == [[1, (7, (8, 9))]]
    assert key == digest([[1, ref]])


def test_wrappers_mark_only_the_path_to_a_reference():
    ds = make_ds(remaining_depth=4)
    ref = ds.save((7, (8, 9)))
    value = [0, [1, [2, ref]], [3, 4]]
    key = ds.save(value)
    raw = ds.storage[key]
    assert set(ds.storage) == {key, ref}
    assert isinstance(raw.items[1], DigestedIterable)
    assert isinstance(raw.items[1].items[1], DigestedIterable)
    assert raw.items[2] == [3, 4] and type(raw.items[2]) is list
    assert ds.load(key) == [0, [1, [2, (7, (8, 9))]], [3, 4]]


def test_inlined_wrapper_in_dict_and_dataclass():
    @dataclass
    class Box:
        inner: list

    ds = make_ds(remaining_depth=3)
    ref = ds.save((7, (8, 9)))
    value = {"a": Box([1, ref]), "b": 2}
    key = ds.save(value)
    loaded = ds.load(key)
    assert loaded == {"a": Box([1, (7, (8, 9))]), "b": 2}
    assert ds.child_digests(key) == {ref}


def test_inlined_tuple_wrapper_as_dict_key():
    ds = make_ds(remaining_depth=2)
    ref = ds.save((7, (8, 9)))
    key = ds.save({(1, ref): 2})
    assert ds.load(key) == {(1, (7, (8, 9))): 2}
    assert ds.child_digests(key) == {ref}


def test_references_in_inlined_wrappers_are_children():
    ds = make_ds(remaining_depth=2)
    ref = ds.save((7, (8, 9)))
    key = ds.save([[1, ref]])
    assert ds.child_digests(key) == {ref}
    assert ds.count_reuses()[ref] == 1


def test_gc_keeps_value_referenced_from_inlined_wrapper():
    from fleche.caches import Cache
    from fleche.call import Call
    from fleche.storage.memory import CallMemory, ValueMemory

    cache = Cache(values=ValueMemory({}, remaining_depth=2), calls=CallMemory({}))
    ref = cache.values.save((7, (8, 9)))
    cache.save(Call(name="f", arguments={"x": 1}, result=[[1, ref]]))
    cache.gc()
    assert cache.values.load(ref) == (7, (8, 9))
