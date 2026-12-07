# DEVELOPING.md

> **AI-agent reference.** This file is written for AI coding agents (Codex, Cursor, Aider, Claude, ...) working in or against this repo, linked from [AGENTS.md](../AGENTS.md) — not human-facing documentation.

Developing fleche's own source: commands, conventions, module map, architecture internals, test layout, and a map of open design work on the issue tracker.
If you just want to *use* fleche as a dependency instead, see [USAGE.md](USAGE.md).

## Commands

```bash
pip install -e ".[tests]" -e src/fleche-numpy -e src/fleche-pandas -e src/fleche-ase   # install with test deps and the sister packages
pytest tests/                                          # all tests
pytest tests/unit/digest/test_digest.py::test_name     # single test
pytest -m smoke                                        # one-round-trip-per-optional-dep packaging sanity
ty check src/                                          # type check (CI: .github/workflows/ty.yml)
python benchmarks/run_benchmarks.py                    # benchmarks (writes benchmarks/results.csv)
```

Python `>=3.11,<3.15`.
No committed lint config;
`pyproject.toml` has no `[tool.ruff]`/`[tool.flake8]`.

Optional dep extras: `numpy` / `pandas` / `ase` (each installs the matching sister package from PyPI;
CI installs the `src/` checkouts editable instead),
`cloudpickle`,
`dill`,
`sqlalchemy`,
`bagofholding`,
`ssh` (cloudpickle — **hard-required** for `SshCache`'s wire protocol, not optional within that feature),
`executorlib`,
`docs`,
`tests` (the `tests` extra already pulls in numpy and pandas themselves — not the sister packages — plus cloudpickle/dill/sqlalchemy/bagofholding/attrs and pytest/hypothesis/nbconvert/ipykernel/tabulate),
`ty` (pins the `ty` type-checker version run in CI).
`attrs` itself has no dedicated extra — it is only required to exercise the `attrs`-class digest/destructuring paths in tests;
runtime support degrades gracefully when `attrs` is missing.
Other optional deps are gated via `pyiron_snippets.import_alarm.ImportAlarm` — importing a backend without its extra installed raises at construction, not at module import.
pandas is imported lazily, inside `query._require_pandas()` (still through `ImportAlarm`), because `table()` is its only user and it took a third of `import fleche`;
SQLAlchemy is lazy the same way — `fleche.storage` resolves `Sql` and its `sql` module through a module-level `__getattr__` on first access;
`tests/unit/test_lazy_imports.py` checks that `import fleche` leaves pandas, sqlalchemy and `fleche.storage.sql` unimported.

## Conventions

- **Conventional Commits** are required (`feat:`/`fix:`/`docs:`/`test:`/`chore:`/`refactor:`, `!` or `BREAKING CHANGE:` for breaks).
  Release-please derives version bumps and changelog from `main`'s commit history — non-conforming messages are ignored by the release tooling.
  See [Commit messages](#commit-messages) below.
- Running inside a GitHub Action, **attribute commits to `claude[bot]`** (see [Commit attribution](#commit-attribution) below) so they aren't tagged to the workflow's PAT identity.
- If a task spans a separate issue/PR, keep the detailed response there;
  only post a quick link back to the original.
- Fail early when a dependency is missing;
  report the error rather than working around it.
- **One sentence per line** in `AGENTS.md` and `agents/*.md` (semantic line breaks).
  Start every sentence, and every `;`-separated clause, on its own line;
  break long `` `a`, `b`, `c` `` enumerations before each item.
  Never hard-wrap at a fixed column, and never join sentences back into one long line.
  Continuation lines of a list item are indented to the item's text.
  Markdown renders the lines as one paragraph, but a diff then touches only the sentences that changed, so concurrent PRs editing these files merge without conflicts.
  Keep tables to short cells;
  anything longer than a phrase belongs in a list.
  Run `python .github/workflows/reflow_agent_docs.py` after editing to apply this (`--check` only reports, exiting 1 if a file needs reflowing);
  it changes line breaks only, never words.

## Where to look

| Looking for | Start here |
|---|---|
| Decorator + helper attachment | `wrapper.py` |
| Hashing / digest dispatch | `digest.py` |
| Cache classes, mixins, stacks, GC | `caches.py` |
| Active cache, sticky context, metadata, `BoundWrapper` | `state.py` |
| TOML config + named-cache interning | `config.py` |
| Storage backends (memory / pickle / bagofholding / sql) | `storage/` |
| SSH remote forwarding | `remote.py` |
| Chainable queries | `query.py` |
| Test layout | [Test layout](#test-layout) |
| CI workflows | `.github/workflows/` (see [Other directories](#other-directories)) |
| What's been considered or rejected | [Design themes / open scope](#design-themes--open-scope-issue-tracker) |

---

## Module map

**Pipeline:** `wrapper.py` (decorator) → `call.py` (key building) → `digest.py` (hashing) → `caches.py` (cache objects) → `storage/` (backends).

**Public API (`fleche.__init__`):** `__version__`, `fleche`, `cache`, `meta`, `tags`, `project`, `BoundWrapper`, `Ignored`, `Required`, `D`, `wrap_executor`.
`SshCache` is not exported — reach it via `type="ssh"` config or `fleche.remote`.
`D(value)` passes non-empty hex strings (≤64 chars) through verbatim as lookup keys and digests anything else;
`Digest` arguments to a wrapped function are expanded back to their value before hashing.

**Sister packages:** `src/` holds more than `fleche` — `src/fleche-numpy/` (`fleche_numpy`),
`src/fleche-pandas/` (`fleche_pandas`) and `src/fleche-ase/` (`fleche_ase`) are separate distributions, each with its own `pyproject.toml`, static version,
`CHANGELOG.md` and release, registering digest hooks through the `fleche`/`digest` entry point (and destructurers through `fleche`/`destructure`).
They share fleche's single test suite under `tests/`, which expects all of them installed.
They may import `fleche.hashing`, `fleche.digest`'s public names and, to write a destructurer, `fleche.storage.destructuring.Digested`, nothing else from fleche;
`fleche_pandas` builds on `fleche_numpy.timedelta64_length`, and `fleche_ase` digests `Atoms.arrays`, so both depend on `fleche-numpy`.
fleche-ase came from its own repository (pmrv/fleche-ase) with its history, after its 0.3.0 release.
fleche itself never imports them, and the root sdist prunes them (`MANIFEST.in`).
Versions and tags: fleche tags bare versions (`0.23.1`) from setuptools-scm, whose `describe_command` matches `[0-9]*` only;
development checkouts version as the next minor (`release-branch-semver`, e.g. `0.24.0.devN`), so a sister package can require an unreleased fleche as `fleche >= 0.24.0.dev0`.
Sister packages started at 1.0.0, tag `<name>-<version>`, and release-please (`release-type: python`) bumps the `version` in their `pyproject.toml`.
Each package gets its own release PR (`separate-pull-requests`), so each is cut whenever its PR is merged, independently of the others;
a `Release-As: x.y.z` footer on a commit touching a package forces its next version.
Commits touching only `src/fleche-<x>/` release only that package (`exclude-paths` on the root package), so scope such commits by package, e.g. `fix(fleche-numpy): ...`.
`release-please.yml` publishes every path in `paths_released`;
fleche publishes from the `pypi` environment and each sister package from `pypi-<name>`, because PyPI allows only one pending trusted publisher per repository, workflow and environment;
each PyPI project needs a trusted publisher for `release-please.yml` and its environment (and one for `pypi-publish.yml`, the manual fallback, if that is used).
CI installs fleche and every `src/fleche-*` package editable through the composite action `.github/actions/install-fleche`, after a checkout with full history (`fetch-depth: 0`) so the editable fleche gets a real version and satisfies the sisters' `fleche >=` floor.
Adding another sister package touches the same spots: `src/fleche-<x>/`,
`release-please-config.json` (and the root's `exclude-paths`),
`MANIFEST.in`, the root `[project.optional-dependencies]`,
`_SISTER_PACKAGES` in `digest.py` if a built-in arm would accept its types, and a conda-forge feedstock.

**Backends (config `type` strings):** `"memory"`, `"void"`, `"pickle"` / `"cloudpickle"` / `"dill"`, `"bagofholding_hdf"`, `"sql"` (**calls only**), `"ssh"` (whole-cache forwarding).
Values and calls are stored separately so call records are queryable without deserializing heavy values.

### Core modules

- `state.py` — the active cache is a `ContextVar` with **no default**;
  `get_cache()`/`get_metadata()` fall back to config loaded lazily on first access and memoised in `_DEFAULTS` (clear it to force a re-read, as the config tests do).
  `cache(c)`/`meta(...)` set immediately and return a sticky context: `with` restores, discarding keeps the change.
  `cache(x, stack=True)` puts `x` in front of the current cache as a `CacheStack`.
  `BoundWrapper` pins cache + metadata at `.bind()` time and re-installs them around each call (metadata reset before cache);
  it is how calls cross pickle and executors.
  `BoundWrapper.__reduce__` pre-serialises `func` into a standalone bytes payload — plain `pickle` by reference when importable, else cloudpickle by value (`TypeError` when cloudpickle is missing) — so a `__main__`/notebook/closure func survives a stdlib-pickle carrier such as a `spawn`-context `ProcessPoolExecutor`, which hardcodes `pickle`.
- `wrapper.py` — the decorator and its helpers (`.call/.digest/.load/.contains/.query/.rerun/.bind`, mirrored on `.fleche.*`), registered via `_PRE_WRAPPER_SPECS`/`_POST_WRAPPER_SPECS`.
  Two-phase save: `cache.prepare(call)` seals the key *before* the body runs, so an argument-mutating body cannot leak into it.
  Any prepare failure runs the call uncached;
  a body exception, `None` result, failing `Future` or `RefreshingCache` evict calls `abandon()`;
  success calls `commit()` (for futures, from `add_done_callback`).
  `wrapper.__digest__ = partial(digest, func)` keeps decoration digest-transparent;
  without it every wrapper would digest as fleche's own closure.
  `_in_flight_lock` is a `_PicklableLock` so the closure survives cloudpickle-by-value.
- `call.py` — `Call` → `DigestedCall` (storage form, `Digest` keys;
  `result is None` means admitted by `prepare` but not committed) → `LazyCall` (deferred deserialisation), and back.
  `PreparedCall` is the two-phase middle state: a context manager that auto-abandons, never hashed or sent over the wire.
  `QueryCall` matches wildcards and ignores `code_digest` unless set;
  its metadata filters go through the module-level `metadata_matches(specs, metadata)`, shared with `Sql.query` and kept in agreement by the hypothesis test `test_sql_metadata_query_matches_call_matches`.
  `Call`, `DigestedCall` and `LazyCall` must digest identically when their fields agree.
  `FunctionProfile.of(func)` gathers all static per-function metadata;
  for an unimportable module, `version` falls back to the function's own `__version__`, not `None`.
- `digest.py` — `digest()` is the single public entry point;
  on `Indigestible` it loads entry points and retries once.
  Precedence: `add_hook` hooks, then a class-level `__digest__` (before the built-in `match` arms so dict/list subclasses can override;
  negatives cached in `_TYPES_WITHOUT_DIGEST`), then entry-point hooks (third-party types, numpy and pandas included), then `_SISTER_PACKAGES`, then the `_digest_bytes` match.
  Entry-point hooks sit below `__digest__` because they load lazily: above it, a subclass's digest would flip the first time some other value loaded them.
  They are sorted subclass-first (stable, by MRO length), so which plugin wins for a subclass does not depend on distribution discovery order.
  Both hook collections are tuples, replaced whole by `_set_hooks()` (which `add_hook` and `load_entry_points` call, and tests use to reset them), so `get_hooks()` returns a stable tuple and reading the hooks never copies;
  `_set_hooks()` also clears `_TYPES_WITHOUT_DIGEST`, which caches the types with neither `__digest__` nor an entry-point hook;
  `_digest_bytes` currently carries two copies of its `__digest__`/entry-point block, and only the second sits behind that guard, so the entry-point `isinstance` loop still runs for every value — edit both copies together (cleanup candidate).
  `_SISTER_PACKAGES` refuses, as `Indigestible`, the numpy, pandas and ASE types no hook took (the warnings in `wrapper.py` and `call.py` name the package to install, via `_install_hint`), matched by top-level module and class name along the MRO so fleche never imports those packages;
  the built-in arms would accept them (an ndarray is `Iterable`, `np.timedelta64` an `Integral`), and the `Indigestible` is what makes `digest()` load the entry points.
  A `datetime.timedelta` digests its exact length in microseconds, not the old `total_seconds()` float, which merged unequal values past about 285 years.
  Built-in `type` objects digest by name, user classes are `Indigestible` as values;
  dataclass and `attrs` instances share one flat field-dict layout.
  Functions digest code plus captured cells and defaults, so closures from one factory differ (a function with neither digests as its code object);
  cycles fold a relative-depth marker, the `__class__` cell is named via `digest_class`, and `__digest__` is honoured per instance.
  `CO_NESTED` is part of the code, so un-nesting a helper changes its key (`test_nesting_changes_a_function_digest`).
- Digest arm modules (`_numbers`, and `fleche_numpy`/`fleche_pandas` in the sister packages) are kept out of `digest.py` and take `_digest_bytes` as an argument to avoid import cycles;
  the sister packages' hooks pass `digest(v).encode()`, which is the same bytes.
  `hashing.py` is the only home of the hash primitive they share (patch `hashing.hashlib` to swap it everywhere);
  the hex encoding lives only there and in `digest.py`.
  `_numbers.py` walks `NUMBER_TREE`: non-NaN numbers digest equal iff they hold the same exact value (numpy's `==` is not the reference), converters must refuse inexact conversions themselves, NaNs digest by their float/complex bits, and `int` subclasses keep their own type name while `float` subclasses downcast.
  The tree is also drawn in a code comment and in `docs/digests/digest_equivalence.rst` — update both by hand.
  Equal values of different numeric types share one stored value, and the first save fixes the return type — intended.
  `fleche_numpy` digests dtype + shape + bytes, except structured dtypes (per field;
  padding is uninitialised) and object dtypes (per element).
  Timedeltas stay apart per library (`datetime.timedelta`, `pd.Timedelta` and `np.timedelta64` of one length are three digests, by maintainer decision), each by its exact length.
  A fixed-unit `np.timedelta64` digests its length in attoseconds (numpy's finest unit, as a Python int), so the unit never matters and numpy's int64 cross-unit `==`, which can wrap, is not the reference;
  `Y`/`M` digest as months, the generic unit as its bare count (numpy's `5 == 5 s == 5 ms` is not transitive), and NaT as one constant.
  `fleche_pandas` folds name/dtype/index in by hand (`hash_pandas_object` ignores them) and digests non-string object columns element-wise with fleche's own hash (pandas would `str()` them).
  A `pd.Timedelta` digests its exact length in nanoseconds through `to_timedelta64()`, not `.value`, which overflows beyond int64 ns;
  `pd.NaT` is a `datetime.datetime` subclass and keeps its datetime-arm digest.
  `_attrs.py` is import-safe without `attrs`.
- `caches.py` — every `BaseCache` has `prepare(call) → PreparedCall` and `save(PreparedCall | Call)`.
  `Cache.prepare` stashes argument values at once, and `save` only resolves the result;
  `CacheWrapper.prepare` delegates and rebinds `PreparedCall.cache = self` so wrapper policy governs the commit;
  read-only caches admit digest-only and reject at `save`.
  Between `prepare` and `commit` the stashed values are referenced by no record, so `Cache.gc` seeds its reachable set from `call.in_flight_digests()`, a per-process registry of live `PreparedCall`s.
  `gc` lists candidates, then reads the registry, then the records;
  `commit` deregisters only after the record is filed, so a call committing mid-sweep is seen by one read or the other — keep that order.
  Wrappers are `CacheWrapper` (forwards everything) plus behaviour mixins;
  `ReadOnlyMixin` is field-free and base-free, goes **first** in the bases, and is the marker `remote._is_read_only` checks.
  `FilteringMixin` filters `load`/`_query` by a predicate;
  `FilteredCache(ReadOnlyMixin, FilteringMixin)` is its read-only combination.
  `_MultiCache` owns fan-out via `_first_hit`/`_collect`/`_foreach` — write new multi-cache methods over these.
  `CacheStack` writes to `stack[0]` (the "lowest"), back-fills read hits into it, and cannot nest;
  `CachePool` is read-only, first-hit-wins, and never back-fills.
  Per-key locking: `_transfer_one` holds `_operation_context(key)` across `contains`→`save`;
  `CacheWrapper` forwards `_operation_context` and `CacheStack` really locks only `stack[0]` (the rest enter with `Intent.READ`), so wrapped targets lock their real cache;
  `redigest` holds old- and new-key locks;
  `CacheStack.load` serialises back-fill.
  Never mix call and value keys in one `Cache.shrink`.
  `redigest` has no rollback, by design;
  `gc` is mark-and-sweep, following sub-references when the value storage satisfies `HasChildDigests`.
  `SizeLimitedMixin` scans every call at init (#920) and evicts at random — override `_pick_eviction_target`.
- `query.py` — `QueryIterator.calls` is a zero-arg factory, so an iterator is re-iterable and reflects current cache state.
  `.table()` shrinks keys to unambiguous prefixes by default (`shrink_keys=False` on big caches) and prefixes clashing argument names with `a_`.
  `latest`/`oldest` need `Runtime` metadata: `ValueError` if no match carries it, `IndexError` if nothing matches.
  `sorted()` requires a key — `LazyCall` has no ordering, so a keyless sort could only raise.
- `metadata.py` — `@configurable` registers a `MetaData` class in `CONFIGURABLE` under its PascalCase name (what TOML uses) and sets `name` to the lowercase name;
  `Tags` needs constructor args, so it is not configurable.
  Static schemas live in `_keys: ClassVar`, which a test checks against `pre`/`post` output.
  `Runtime.cputime`/`systime` include child processes and are omitted (not `None`) where `resource` is missing.
- `config.py` — loading and round-tripping, see [Config](#config).
  Named caches are interned in `_live_caches` (the default also under `None`), so a name always returns one instance and SSH/file backends aren't reopened.
  `redact_config` returns a copy of a `cache_to_config` result without credentials (`SENSITIVE_CONFIG_KEYS`, URL passwords via `redact_url_password`);
  a backend whose config carries a new credential key adds it to that set.
- `security.py` — `SignedBytes` HMAC is hex-encoded so it never contains the pickle STOP byte, which is how `loads` finds the signature.
  Only pickle-family backends sign;
  the first key signs and all keys verify.
  `pickle_file._from_file` maps `SignatureMismatch` (well-formed signature no held key verifies) to `UnverifiedEntry` and any other `SignatureError` (malformed) to `CorruptEntry` — both read as a miss, but only the latter is evicted.
- `executor.py` — `wrap_executor` patches `.submit`: cached calls return a completed `Future`, and every other callable is `BoundWrapper`-bound so nested fleche calls see the active cache.
- `__main__.py` — `python -m fleche remote --serve`, routed here rather than `python -m fleche.remote` so `runpy` doesn't import `remote.py` twice.
- `remote.py` — `SshCache` forwards every cache op over one persistent SSH subprocess with length-prefixed **cloudpickle** frames.
  The `info` handshake warns on version skew and caches `read_only`;
  `info()` output is redacted (secret keys, URL passwords) with `config.redact_config` because it is ordinary user-visible data.
  Server `_REMOTE_METHODS` and client `_CLIENT_METHODS` change together (#737).
  `prepare` ships the `Call` and gets back the sealed `DigestedCall`;
  `save(prepared)` is two RPCs, and a failure between them leaves a `gc`-able orphan.
  `Path` arguments ship as strings, not content (#829).

### Storage (`storage/`)

- `base.py` — `OperationContext` is the root of both storage and cache hierarchies;
  chain `_operation_context` via `super()._operation_context(key, intent=intent)`.
  `Intent.READ` is a **no-op** placeholder for a future shared lock — never use it to guard a read-modify-write.
  `KeyManagement.expand` rejects prefixes under 4 chars;
  subclasses override only `_prefix_candidates`.
  `ValueMixin`/`CallMixin` bridge `save`/`load`/`query` onto `put`/`get`.
  `ValueMixin.save` skips keys `_contains` already reports (content-addressed, so the stored value is equal), while `CallMixin.save` always overwrites, since a record under one lookup key can change (`rerun`, metadata).
  The skip makes **`put` atomicity a hard invariant**: a key must become visible to `_contains`/`get` only once its entry is complete, crash mid-write included.
  Entries that are present but damaged anyway (pre-0.22 non-atomic writes, power loss without `fsync`, damage on disk) heal on read: a backend's `get` raises `CorruptEntry` (a `KeyError`) on a positive structural signal of damage, and `ValueMixin.load` evicts the entry, so the next `save` in any process writes it again.
  Only positive signals count, never an error an intact entry could also raise: pickle storages flag a malformed signature, a broken gzip stream, or unsigned data not ending in STOP, but not an unpickling error on intact bytes (a missing module);
  HDF5 storages raise no `CorruptEntry` at all, since a damaged file and one locked by a writer both surface as `OSError`.
  `UnverifiedEntry` (also a `KeyError`) is a well-formed signature no held key verifies (`security.SignatureMismatch`): another key holder's valid entry, or a tampered one, and never evicted.
  A damaged value is found only when read, so a new result whose value is already stored damaged costs one extra run: the lookup fails, evicts, and the function runs again (accepted).
  `SaveError` is the only exception a backend may let out of `put`: every backend wraps any serialisation (or copy) failure as `SaveError(value) from e`, deliberately broad because serializers re-raise whatever `__reduce__` raised.
  Callers key on it — `Call._to_digested` degrades a refused argument to a digest-only reference (hashed into the key, not stored) and `Cache.save` turns a refused result into `Rejected` — so a raw exception escaping `put` fails `prepare` and runs every call touching that value uncached.
  `@register_storage(name, kind)` on a backend class fills the config dispatch table.
  The registry is one dict, `base._STORAGE`: `(name, kind)` to the qualified name of the class holding it and its constructor.
  Each pair belongs to one class, compared by qualified name so a reload may re-register;
  another class under a taken pair raises `ValueError`.
  `sql` is in it from the start with no constructor, which `get_storage_constructor` resolves by importing `storage/sql.py`.
  Tests that register backends snapshot and restore `_STORAGE`.
  There is deliberately no inherited `to_config`: each concrete class writes its own, and `storage_to_config` checks the exact class so a subclass can't round-trip as its parent.
- `file.py` — `FileStorage` is **lock-free**: `put` writes a dot-prefixed temp sibling and renames it into place, so `_to_file` must write a complete file at whatever path it gets.
  `list()` skips `*.lock` and dot-files;
  legacy `*.lock` litter is deliberately not swept.
- `pickle_file.py` — serializers come from a lazily-importing `_SERIALIZERS` registry;
  gzip is detected by magic on read.
- `bagofholding_file.py` — the only backend that still locks (`filelock`, `lock_timeout`), and only in **multi-bag** mode (`prefix_length > 0`, default `2`), where one `.h5` is shared by keys and mutated in place.
  `prefix_length=0` is one file per key and lock-free;
  `None` infers from existing files, and a mismatch with files in `root` raises at construction.
  `refix(n)` / `consolidate(root, n)` migrate layouts.
  Multi-bag `put` writes into a `.staging-<key>` group and renames it to `<key>` under the bag lock, the in-file analogue of the temp-file rename;
  `list`/`_contains` never see staging groups, a refused save drops its staging group, and every `put` sweeps staging leftovers of dead writers from its bag.
  `rebag` rewrites through `put` for the same reason.
  Staging covers writes that end with the bag closed (exceptions, Ctrl-C/`SIGINT`), not SIGKILL or default-handler `SIGTERM` while `H5Bag.save` holds the bag open: HDF5 then leaves its open-for-write flag set and the whole bag unreadable, so `save` into it raises a raw `OSError` (pre-existing, unfixed).
  Check #893 before touching `lock_timeout`.
- `memory.py` — `put`/`get` deep-copy.
- `sql.py` — `Sql` stores calls only and is not a `StorageBackend`: it saves in one transaction and evicts with one `DELETE`, child rows going by `ON DELETE CASCADE` (SQLite needs `foreign_keys=ON` per connection).
  `query` always pushes name/module/version/code/argument filters to SQL, metadata filters only when every value is a simple scalar, and re-checks metadata in Python regardless.
  `journal_mode` is set once per database: `WAL`, or `DELETE` on a network filesystem.
  `:memory:` is detected via `engine.url.database`, since the rendered URL percent-encodes it.
  MySQL needs `VARCHAR(255)` on indexed columns.
  Across processes sharing one server database,
  `_create_schema` retries `create_all` (concurrent first opens race on `CREATE TABLE`) and `save` retries a transaction aborted as a deadlock victim (InnoDB 1213, Postgres `40P01`/`40001`, up to `_DEADLOCK_ATTEMPTS`);
  `regression/test_sql_non_sqlite_backends.py::test_concurrent_processes_on_fresh_database` pins both against real servers.
- `destructuring.py` — `DestructuringMixin` stores containers, dataclasses and attrs instances as separately stored parts (`remaining_depth`), composed **above** `ValueMixin`.
  `Digested*` markers keep digest equivalence via `__digest__` and rebuild fields via `object.__new__` + `__setattr__`, so `init=False`/`InitVar`/frozen/slots round-trip.
  Records whose class resolves any pickle hook (`__getstate__`, `__setstate__`, `__reduce__`, ...) to something other than `object`'s are never claimed by the dataclass/attrs predicates, so they are stored whole and the serializer runs the hooks (#1104);
  that includes the hooks dataclasses writes for frozen slotted classes and attrs for slotted ones (attrs' `__setstate__` resets `cache_hash`), so `attrs.define` records are stored whole.
  Wrappers mark exactly the path from an entry's root to each reference: in `sunder` an inlined wrapper child counts as a reference,
  `Digested.get` mends nested wrappers, and `_raw_sub_digests` searches them, so `child_digests` and `gc` see references held through an inlined wrapper;
  `DigestedIterable` hashes via its underlying container, so an inlined tuple wrapper stays a valid dict key.
  NamedTuples are not destructured (their constructor takes fields, not one iterable) but count as scalars (depth 0), inlined whole.
  Scalars (depth 0, inlined like `int`) are `_SCALAR_TYPES` plus `_FOREIGN_SCALARS`, the latter matched by module and class name so numpy and pandas stay unimported;
  anything else no destructurer claims is opaque (depth ∞).
  `register_destructurer` appends to `_DESTRUCTURERS`, first match wins.
  Packages declare destructurers under the `fleche` entry point `destructure`;
  `_load_entry_points` registers them once, before the first `DestructuringMixin.save`, since destructuring decides before anything is digested and so cannot wait for digest's lazy entry-point load.
  fleche-numpy uses it for `dtype=object` arrays (`fleche_numpy.destructure.DigestedArray`) and makes other arrays without object fields leaves (depth 0);
  fleche-pandas makes `DataFrame`/`Series`/`Index` leaves, fleche-ase an `Atoms` without a live calculator (one other than `SinglePointCalculator`).
  `intern` (`_intern_rec`) and every destructurer return `(result, depth, size)`: size travels up like depth, a bytes-ish estimate of what the value holds once inlined (its own plus its inlined children's, 0 when stored apart).
  With the value backend's `remaining_size` set, a node is stored as its own entry once its size reaches it or its depth reaches `remaining_depth`, whichever comes first.
  `Digested` inherits `storage.base.ChildItems`: every record that holds other stored entries declares them once through the abstract `child_items()`, and the record-level `child_digests()` derives from it.
  `ValueStorage._raw_sub_digests` is one generic reader over that interface instead of a per-mixin `match`, so a wrapper registered via `register_destructurer` takes part in `gc`/`count_reuses` (#883, #905).
- `paths.py` — a `Path` is one more destructurer, registered at import: a file becomes a `FileBlob(name, content)`, a directory a `DirectoryBlob({child name: entry})` with its own name left out.
  Both are `Digested` records, so they go through the same `sunder`/`mend` as containers, and file bodies inline or get their own `bytes` entry by the store's `remaining_depth`/`remaining_size` like any leaf.
  There is no plain form to rebuild into: both `_rebuild_*` return the record, and an empty directory (no slots) still becomes one.
  `mend` materializes them as `TempPath`s, whose temp tree lives while any path derived from it is referenced;
  a subdirectory stored apart is read with the backend's `get` and written into its parent's tree.
  The `Path` arm of `digest` builds the records' `underlying()` shape from disk (`digest(path) == values.save(path)`), so change the two together, salts included.
  A missing or unreadable path is `Indigestible`: the call runs uncached.
  Inside an opaque value a path is pickled as a name.
  Reference walks (`child_digests`, `count_reuses`, hence `gc`) read entries with the backend's `get`, not `load`: `load` mends, which hides the records' references and would build a temp tree per stored path.
  `find_path` mirrors `digest`'s walk, not destructuring, and backs the `SshCache` guard: a `Path` never crosses the wire (`RemotePathUnsupported`), a path argument degrades to a digest-only reference and a path result to `Rejected`.
- `thread_safe.py` — `SerializingMixin` and `PerKeyLockMixin` (striped locks keyed by the instance, so instances must be **hashable**) subclass `OperationContext` directly, so they attach at either layer.
  `_PicklableLock`/`_PicklableRLock` pickle without state — in-process only.

**Composition:** concrete classes are `@dataclass(frozen=True)` composed by MRO, with locking already baked in — do not wrap them again: `Cache(PerKeyLockMixin, BaseCache)`,
`CacheStack(PerKeyLockMixin, _MultiCache)`,
`CachePool(ReadOnlyMixin, _MultiCache)`,
`ValueMemory(PerKeyLockMixin, DestructuringMixin, ValueMixin, MemoryBackend)`,
`CallMemory(PerKeyLockMixin, CallMixin, MemoryBackend)` (file and HDF5 pairs follow the same pattern),
`Sql(PerKeyLockMixin, CallStorage)`;
`ValueVoid`/`CallVoid` have no lock.
Dataclass fields from every base merge into one `__init__`, so don't pass `init=False` on user-facing fields;
internal state uses `field(init=False, repr=False, compare=False)` and is rebuilt in `__post_init__`.
`MemoryBackend` subclasses need `__hash__ = object.__hash__` (frozen dataclasses regenerate `__hash__`, and the `dict` field is unhashable);
`__init_subclass__` enforces it.

## Architecture notes

### Core data flow

1. Decoration builds a `FunctionProfile`;
   `code_digest` hashes code plus captures and defaults, falling back to code-only (with a warning) when those can't be digested.
2. On call: `Digest` args expanded → `Call.from_call()` binds and applies defaults (so defaults reach the key regardless of `hash_code`) → ignored args stripped → `to_lookup_key()` → `digest()`.
3. Hit → stored result;
   miss → `pre` hooks, `prepare`, execute, `post` hooks, `commit`.
4. Runs uncached on a `None` return (warning), an `Indigestible` argument, or a missing `Required` kwarg.

### Cache key control

Decorator kwargs: `version`, `meta`, `hash_version`, `hash_module`, `hash_code`, `require`/`ignore`, `isolate` (tempdir via `os.chdir` — **not thread-safe**);
per-argument `Ignored[T]` / `Required[T]`.
`hash_code=False` stays the default because flipping it invalidates every cache, so closures from one factory share an entry unless `hash_code=True`.

### Config

`cache_from_config(d)` dispatches in order: list → `CacheStack`;
`pool` → `CachePool`;
`template` → expand via `_CACHE_TEMPLATES` and recurse;
`type="ssh"` → `SshCache`;
`max_size` → `SizeLimitedCache`;
else `Cache`;
`read_only: true` then wraps it in `ReadOnlyCache`.
`BaseCache.from_config` imports `config` lazily (module level would be circular) and may return another class than `cls`.
`_load_config` rebases relative `root`/`url` onto each file's directory before merging;
programmatic values still resolve against the CWD.
The type reference is `config.py`'s module docstring;
discovery and merge rules are in [USAGE.md](USAGE.md#config-files--where-fleche-looks-and-whats-in-them).

## Test layout

- `unit/digest/test_sister_packages.py` pins pre-split numpy/pandas digests and checks that fleche refuses those types without the sister packages.
- `unit/<module>/` mirrors the source (`caches/`, `call/`, `config/`, `digest/`, `fleche/`, `metadata/`, `storage/`), filenames named after the feature;
  cross-module files (`test_remote.py`, `test_executor.py`, `test_pickle.py`, `test_main.py`, `test_cache_sticky.py`, `test_lazy_imports.py`) sit at `unit/` top level;
  `integration/` is end-to-end (including every notebook via `test_notebooks.py`);
  `regression/` pins bugs, `test_issue_<N>.py` one file per issue (a few older files are named by feature instead);
  `smoke/` is one round-trip per optional dep (`pytest -m smoke`).
- `tests/conftest.py` makes `import test` fail on every interpreter, so no test may rely on CPython's optional `test` package.
- Gate optional deps with `pytest.importorskip` or a `skipif` on an import flag — never a bare `try/except ImportError`.
- `tests/fixtures.py`: `call_storage` / `value_storage` / `storage_backend` are parametrised over every backend — add a new backend there (three spots: `_build_value_storage`, `_build_call_storage` and `storage_backend` itself, #791).
  `paired_storages` sweeps `(value_storage, call_storage)` pairs diagonally rather than crosswise.
  `FLECHE_TEST_POSTGRES_URL` / `FLECHE_TEST_MYSQL_URL` add real-server `Sql` cases.
  `clean_cache` is not activated — use `with cache(clean_cache):`.
  Concurrency tests share `run_workers()`.
  `tests/strategies.py` holds the shared hypothesis strategies.
- Deleting tests: redundancy is collective, so "covers nothing uniquely" is no criterion;
  remove only tests strictly weaker than a same-file sibling, keeping per-file coverage identical.

## Other directories

- `docs/` — Sphinx;
  `docs/digests/digest_equivalence` covers stdlib types, while `numpy`,
  `pandas` and `ase` each get a standalone page documenting how the sister package digests and stores its types, collected under `docs/plugins.rst` together with the entry-point mechanism (`docs/digests/entry_points.rst`).
  `docs/figures/` SVGs are checked in (the RTD builder has no `dot`), and `gen_diagrams.py` also refreshes the PNGs embedded in `notebooks/Destructuring.ipynb`.
  `docs/notebooks/` is symlinks, so a new notebook needs one.
- `.github/workflows/` — `test-minimum-deps.yml` uses `uv pip install --resolution lowest-direct` (not `uv sync`, whose lock floats deps up) in a venv pinned to the `requires-python` floor — keep the pin in sync.
  `perf-triage.yml` adds the `benchmark` label that triggers `benchmarks.yml`;
  when no baseline artifact exists,
  `benchmarks.yml` recomputes one at the merge base in a venv of its own (the base's core and sister packages together), so the job's environment keeps the PR's install for the PR run;
  `rendernb.yml` re-executes notebooks on the `rendernb` label.
  `ci-failure-summary.yml` triages every failed or timed-out run of the workflows in its `workflows:` list, bot-triggered runs included;
  the workflow downloads the failed-job logs, a Claude confined to Read/Grep/Glob inside that directory (no shell, no network, no GitHub token) writes the summary, and the workflow posts it — a PR comment, or an issue when no PR is found;
  it is shared with landau and assyst, and only its `workflows:` list may differ between the repos — keep the rest portable.
  The in-PR Claude app can't push under `.github/workflows/`;
  those edits need a maintainer.

## Design themes / open scope (issue tracker)

Map of open design work.
Issue numbers are the entry points — fetch them before re-litigating.
This section tracks **current state only**: when a PR merges, move whatever an agent needs to know into the reference sections above and delete its entry here.
Git history is the changelog — no PR numbers, dates or release versions here.

**Open design directions**

- Concurrency (#444): `gc` #450, `expand` lock scope #453, gc vs writers #826 (see `caches.py` for what is closed);
  `BackgroundSaveMixin` #447 for off-hot-path I/O.
- Performance (#625, read its newest comment;
  #440): raw-bytes digests behind a `hash_version` bump, `blake2b` switch (#615), double cache+storage locking, HDF5 open per access, `Sql` fsync per key.
  `Sql` call-store size (#1101, measured schema variants in the issue): hex-text digests are stored 2–3× per row;
  BLOB digests plus composite `WITHOUT ROWID` keys shrink it ~2.3×, with no `hash_version` bump, but existing DBs need a schema version and a copy migration.
- Cold value tier for HPC (#552).
- Config redesign (#568), explicit config location (#1019), Linux-only XDG assumptions (#868, #885).
- Path handling (#522): files are stored by content and restored as `TempPath`s (`storage/paths.py`);
  open are paths over `SshCache` (refused today;
  needs mending on the client, #829).
- Query expressiveness (#87, #82);
  eviction policies (#161, #6);
  digest dispatch registry (#333, #834);
  enum digests (#1022, `Flag` members currently raise `RecursionError`).
- Re-keying after a module rename (#942 has a tested recipe).
- Central SQL call index on HPC (#1047 is the field report and entry point): no compute fallback when the server is down, hosted-server tooling and its config write-back,
  `autostart` on shared cluster nodes.
- Destructuring store layout (#1063 is the entry point — read its newest comments before touching `destructuring.py`): per-leaf value files dominate NFS write time.
  Agreed direction: a size-based split, sized from what is cheap, never by speculative pickling — done as `remaining_size` (plain bytes, unset by default) on value backends: every destructurer returns a bytes-ish size estimate next to the depth, and a node gets an entry of its own once its own size plus its inlined children's reaches the limit, or its depth reaches `remaining_depth`;
  the variant with a per-registration `should_split` judged against a log2-bytes level was closed in its favor.
  Depth 0 is declared per type by the sister packages (numpy arrays, pandas containers, light `Atoms`);
  whether unknown opaque types should default to depth 0 too is undecided — keep them at ∞ until it is.
  Records whose class has pickle hooks are stored whole (no field-level dedup);
  #1106 tracks getting the dedup back by destructuring along `__reduce_ex__` instead of `fields()`.
  #1084 (sub-issue) is the mid-term follow-up: destructure pandas and ASE objects along their digest structure instead of the depth-0 stopgap;
  `Atoms` digests already compose from part digests, a `DataFrame`'s does not (row-wise `hash_pandas_object`), so that side needs a `hash_version` bump + `redigest`, or a wrapper carrying the saved digest (relaxing the `Digested` contract).
  A 16-store production census (in the thread) supports depth 0 for plain arrays: duplication from inlining is small (≤ ~5 % of reachable store bytes) and sits in small arrays a size threshold would miss, while per-file overhead dominates — except when a large leaf is both a top-level result and nested in another result, which only the size split catches.
  `Digest` elements stay back-references, so a result that contains a `Digest` as data saves fine but can never be loaded (#1108 is the field report: `.load()` raises `KeyError`, or would silently return the wrong object on a key collision);
  whether that warrants a private marker type, a save-time refusal or a `str` conversion is undecided — the earlier census argued no caller returns digests as data, which #1108 disproves.

**Known bugs**: #826 gc can still evict a value stored but not yet registered as in flight, or in flight in another process;
#1108 a result containing a `Digest` saves but never loads (destructuring reads it back as a back-reference — every value backend, workaround `str(...)`);
#893/#903 multi-bag `filelock.Timeout` under contention;
#895 cache hits return a plain `Future` (accepted);
#918 destructuring ignores digest hooks;
#1047 concurrent workers computing the same call on the `sql` backend can raise `IntegrityError` out of the decorated function (a duplicate insert should count as a hit;
also #790).

**Feature requests**: #829, #854, #855.

**Open refactor issues**, by area (check before refactoring nearby): `wrapper.py`/`call.py`/`executor.py` #639, #788, #901, #960, #961;
`caches.py` #688, #710, #711, #761, #762, #789, #809, #920, #921;
`config.py` #708, #884, #922;
`remote.py` #737, #832, #944;
`digest.py` #834, #923;
`storage/` #739, #760, #790, #833, #974, #975;
`metadata.py` #902;
`query.py` #962;
tests/tooling #791, #867, #869, #886, #982, #983;
CI/packaging #900, #945, #946, #947, #976, #985.

**Standing decisions**

- Cache-key-invalidating changes ship without a `hash_version` bump;
  say so in the commit body and point at `Cache.redigest()`.
- README's "Thread-Safe" bullet overclaims;
  ask the maintainer before reopening #950.

**Out of scope / deferred**

- MPI-rank-parallel caching in core (#870): rejected, belongs in an addon;
  lookup keys carry no rank, so ranks can diverge on hit/miss and skip collectives.
- Parked for 2.0: #170, #93, #99, #82.
  `backburner`: #333, #404.
- Terminology "cache" → "stash" (#350), `.fleche.*` naming (#222), "cache-oriented programming" (#70).

## Commit messages

Always write commit messages in the [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) format (`<type>[optional scope]: <description>`, e.g. `feat:`, `fix:`, `docs:`, `test:`, `chore:`, `refactor:`).
This repo's releases are driven by **release-please**, which derives version bumps and changelog entries from the conventional-commit history on `main` — non-conforming messages are ignored by the release tooling.
Use `!` after the type/scope (or a `BREAKING CHANGE:` footer) for breaking API changes;
`release-please-config.json` sets `bump-minor-pre-major`, so pre-1.0 a breaking marker bumps the minor version, not to `1.0.0`.
A change that merely invalidates cache keys is not an API break: ship it as a `fix:` (or `feat:`) whose body explains the invalidation and points at `Cache.redigest()`;
the version bump is not the place to carry that warning.

## Commit attribution

When running inside a GitHub Action, git may be authenticated as someone other than you (`.github/workflows/claude.yaml` authenticates through `claude-code-action`'s OAuth token;
no workflow carries a user PAT).
Without intervention, any commits you create would be attributed to that identity.
Always attribute your commits to the bot identity instead:

```
git -c user.name="claude[bot]" \
    -c user.email="claude[bot]@users.noreply.github.com" \
    commit --author="claude[bot] <claude[bot]@users.noreply.github.com>" ...
```

Or set the identity once per session:

```
git config user.name "claude[bot]"
git config user.email "claude[bot]@users.noreply.github.com"
```
