"""Unit tests for :mod:`fleche.remote`.

These tests drive the server loop in a background thread with ``os.pipe()``
streams in place of an SSH subprocess.  The same wire protocol is exercised;
only the transport is swapped.
"""

import collections
import dataclasses
import io
import os
import subprocess
import sys
import threading
import types
from typing import Any

import pytest

import fleche.state as _state
from fleche.call import Call, QueryCall
from fleche.caches import Cache, Rejected
from fleche.config import cache_to_config, load_cache_config
from fleche.digest import Digest, digest
from fleche.remote import (
    RemoteConnectionError,
    RemotePathUnsupported,
    SshCache,
    _Connection,
    _dispatch,
    _read_frame,
    _run_server,
    _SshConnection,
    _REMOTE_METHODS,
    _write_frame,
    serve,
)
from fleche.storage import CallMemory, ValueMemory
from fleche.storage.base import SaveError


class _PipeConnection(_Connection):
    """In-process transport for tests: run ``serve()`` in a thread.

    Two ``os.pipe()`` pairs connect the client's write/read to the server's
    read/write.  No SSH involved.
    """

    def __init__(self, cache):
        super().__init__()
        self._cache = cache
        self._thread = None
        self._server_stdin = None
        self._server_stdout = None

    def _open(self):
        server_in_r, client_out_w = os.pipe()
        client_in_r, server_out_w = os.pipe()
        client_stdin = os.fdopen(client_out_w, "wb", buffering=0)
        client_stdout = os.fdopen(client_in_r, "rb", buffering=0)
        self._server_stdin = os.fdopen(server_in_r, "rb", buffering=0)
        self._server_stdout = os.fdopen(server_out_w, "wb", buffering=0)
        self._thread = threading.Thread(
            target=serve,
            args=(self._server_stdin, self._server_stdout, self._cache),
            daemon=True,
        )
        self._thread.start()
        return client_stdin, client_stdout

    def _close(self):
        # Closing client's stdin signals EOF on server's stdin -> serve() returns.
        for s in (self._stdin, self._stdout):
            try:
                if s is not None:
                    s.close()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        for s in (self._server_stdin, self._server_stdout):
            try:
                if s is not None:
                    s.close()
            except Exception:
                pass
        self._server_stdin = None
        self._server_stdout = None


def _make_remote(cache):
    """Return an :class:`SshCache` whose connection is an in-process pipe."""
    sc = SshCache(host="test-host")
    object.__setattr__(sc, "_conn", _PipeConnection(cache))
    return sc


@pytest.fixture
def server_cache():
    return Cache(ValueMemory({}), CallMemory({}))


@pytest.fixture
def remote(server_cache):
    sc = _make_remote(server_cache)
    yield sc
    sc.close()


# ---------------------------------------------------------------------------
# Frame protocol
# ---------------------------------------------------------------------------


def test_frame_round_trip():
    buf = io.BytesIO()
    payload = ("hello", {"a": 1, "b": [1, 2, 3]}, None)
    _write_frame(buf, payload)
    buf.seek(0)
    assert _read_frame(buf) == payload


def test_frame_eof_raises():
    with pytest.raises(EOFError):
        _read_frame(io.BytesIO())


def test_frame_truncated_raises():
    buf = io.BytesIO()
    _write_frame(buf, ("x" * 100,))
    buf.truncate(8)  # half a header + nothing
    buf.seek(0)
    with pytest.raises(EOFError):
        _read_frame(buf)


# ---------------------------------------------------------------------------
# BaseCache surface
# ---------------------------------------------------------------------------


def test_save_and_load(remote, server_cache):
    c = Call(name="f", arguments={"x": 1}, result=42)
    key = remote.save(c)
    # The remote cache actually holds the data.
    assert server_cache.contains(key)
    # The client can load it back through the SSH layer.
    lc = remote.load(key)
    assert lc.result == 42
    assert dict(lc.arguments) == {"x": 1}


def test_contains_miss(remote):
    assert remote.contains("0" * 64) is False


def test_load_value(remote, server_cache):
    """``load_value`` fetches one stored value by its content digest.

    Driven directly rather than through ``query()`` + ``LazyCall.result``:
    that route reaches ``load_value`` only incidentally, and
    ``test_query_lazy_load_value_round_trips`` below already owns it as a
    contract.  Saving straight into the server's value storage gives us the
    digest without a second RPC, so this test covers the ``load_value``
    entry of the client/server method inventories and nothing else.
    """
    key = server_cache.values.save("hello")
    assert remote.load_value(key) == "hello"


def test_evict(remote, server_cache):
    c = Call(name="f", arguments={"x": 1}, result=99)
    key = remote.save(c)
    assert server_cache.contains(key)
    remote.evict(key)
    assert not server_cache.contains(key)


def test_load_missing_raises_keyerror(remote):
    with pytest.raises(KeyError):
        remote.load("0" * 64)


def test_query_returns_lazy_calls(remote):
    keys = []
    for x in range(3):
        keys.append(remote.save(Call(name="f", arguments={"x": x}, result=x * 2)))
    results = list(remote.query(name="f"))
    assert len(results) == 3
    by_x = {lc.arguments["x"]: lc.result for lc in results}
    assert by_x == {0: 0, 1: 2, 2: 4}


def test_query_lazy_load_value_round_trips(remote):
    """``LazyCall._cache`` should point at the client, not the server."""
    remote.save(Call(name="f", arguments={"x": 5}, result="payload"))
    [lc] = list(remote.query(name="f"))
    # Accessing result triggers another RPC via the client cache.
    assert lc.result == "payload"


def test_expand_and_shrink(remote):
    key = remote.save(Call(name="g", arguments={"a": 1}, result=1))
    expanded = remote.expand(key[:8])
    assert expanded == key
    shrunk = remote.shrink(key)
    assert key.startswith(shrunk)


def test_shrink_variadic(remote):
    """shrink(*keys): single key → Digest, multiple → tuple in order."""
    k1 = remote.save(Call(name="g", arguments={"a": 1}, result=1))
    k2 = remote.save(Call(name="g", arguments={"a": 2}, result=2))
    # Single key returns a scalar Digest.
    single = remote.shrink(k1)
    assert isinstance(single, str)
    assert k1.startswith(single)
    # Multiple keys return a tuple in input order.
    many = remote.shrink(k1, k2)
    assert isinstance(many, tuple)
    assert len(many) == 2
    assert k1.startswith(many[0])
    assert k2.startswith(many[1])


# ---------------------------------------------------------------------------
# _dispatch registry
# ---------------------------------------------------------------------------


def test_dispatch_unknown_method_raises_valueerror():
    cache = Cache(ValueMemory({}), CallMemory({}))
    with pytest.raises(ValueError, match="Unknown remote cache method: 'nope'"):
        _dispatch(cache, "nope", (), {})


def test_dispatch_covers_every_registered_method():
    """Every name a client stub calls must have a registry entry."""
    assert set(_REMOTE_METHODS) == {
        "save",
        "load",
        "load_value",
        "save_value",
        "prepare",
        "evict",
        "contains",
        "expand",
        "shrink",
        "query",
    }


def test_dispatch_evict_is_void_even_if_cache_returns_a_value(monkeypatch):
    """`evict`'s return value is not part of the wire contract (regression for #638):
    a registry entry that forgot `void=True` would leak it across the wire."""
    cache = Cache(ValueMemory({}), CallMemory({}))
    monkeypatch.setattr(Cache, "evict", lambda self, key: "not-none")
    assert _dispatch(cache, "evict", ("deadbeef",), {}) is None


# ---------------------------------------------------------------------------
# Error propagation
# ---------------------------------------------------------------------------


def test_keyerror_propagates(remote):
    # An empty cache has no entries to match a short prefix, so expand
    # raises KeyError; the exception must travel back across the wire.
    with pytest.raises(KeyError):
        remote.expand("deadbeef")


def test_rejected_propagates():
    """A server-side ``Rejected`` arrives at the client as ``Rejected``."""
    server = Cache(ValueMemory({}), CallMemory({})).readonly()
    sc = _make_remote(server)
    try:
        with pytest.raises(Rejected):
            sc.save(Call(name="f", arguments={}, result=1))
    finally:
        sc.close()


def test_read_only_short_circuits_save_and_evict():
    """`save`/`evict` against a read-only remote raise locally, no RPC."""
    server = Cache(ValueMemory({}), CallMemory({})).readonly()
    sc = _make_remote(server)
    try:
        # Trigger the info fetch once so the read_only flag is cached.
        assert sc.read_only is True

        # Now spy on the connection: any further RPC means we failed to
        # short-circuit.  `save` and `evict` should raise without
        # touching the wire.
        rpc_calls = []
        original_call = sc._conn.call

        def spy(method, *args, **kwargs):
            rpc_calls.append(method)
            return original_call(method, *args, **kwargs)

        sc._conn.call = spy  # type: ignore[method-assign]

        with pytest.raises(Rejected):
            sc.save(Call(name="f", arguments={}, result=1))
        with pytest.raises(Rejected):
            sc.evict("deadbeef")
        assert rpc_calls == [], f"unexpected RPCs: {rpc_calls}"
    finally:
        sc.close()


def test_read_only_false_for_writable_remote(remote):
    """A normal remote cache reports `read_only == False`."""
    assert remote.read_only is False


# ---------------------------------------------------------------------------
# Two-phase save protocol over the wire
# ---------------------------------------------------------------------------


def test_prepare_commit_round_trip(remote, server_cache):
    """`prepare` stashes the arguments server-side before the body runs;
    `commit` ships the result value and then the plain digested record —
    a PreparedCall itself never goes over the wire."""
    from fleche.call import PreparedCall

    shipped = []
    original_call = remote._conn.call

    def spy(method, *args, **kwargs):
        shipped.append((method, args))
        return original_call(method, *args, **kwargs)

    remote._conn.call = spy  # type: ignore[method-assign]

    xs = [1, 2]
    c = Call(name="f", arguments={"xs": xs}, module="m", version="1")
    sealed = c.to_lookup_key()
    prepared = remote.prepare(c)
    assert prepared.cache is remote
    assert prepared.digested.to_lookup_key() == sealed
    # The argument value is already on the server before any commit.
    assert server_cache.values.load(digest([1, 2])) == [1, 2]
    xs.append(3)  # the "function body" mutates the argument
    key = prepared.commit(xs)
    assert key == sealed  # NOT c.to_lookup_key(): that drifted with the mutation
    # The commit took two trips (result value, then the record), and nothing
    # PreparedCall-shaped ever crossed the wire.
    assert [m for m, _ in shipped if m in ("save_value", "save")] == ["save_value", "save"]
    assert not any(
        isinstance(a, PreparedCall) for _, args in shipped for a in args
    )
    lc = remote.load(key)
    assert lc.result == [1, 2, 3]  # result: as returned
    assert lc.arguments["xs"] == [1, 2]  # argument: as passed


def test_unstorable_result_rejects_like_local_save():
    """A result the server's value storage refuses must reject the commit —
    not degrade to a digest-only reference that files a dangling record."""

    class PickyValues(ValueMemory):
        __hash__ = object.__hash__

        def save(self, value, key=None):
            if value == "REFUSE_ME":
                raise SaveError("refused")
            return super().save(value, key)

    server = Cache(PickyValues({}), CallMemory({}))
    sc = _make_remote(server)
    try:
        c = Call(name="f", arguments={"x": 1}, module="m", version="1")
        prepared = sc.prepare(c)
        with pytest.raises(Rejected):
            prepared.commit("REFUSE_ME")
        assert not server.contains(c.to_lookup_key())
    finally:
        sc.close()


def test_commit_none_result_round_trips(remote, server_cache):
    c = Call(name="f", arguments={"x": 1}, module="m", version="1")
    key = remote.prepare(c).commit(None)
    assert remote.load(key).result is None


def test_read_only_prepare_is_local_and_commit_rejects():
    """`prepare` against a read-only remote seals the key locally — no RPC,
    nothing stashed — and the commit's `save` is rejected without a round trip."""
    server = Cache(ValueMemory({}), CallMemory({})).readonly()
    sc = _make_remote(server)
    try:
        # Trigger the info fetch once so the read_only flag is cached.
        assert sc.read_only is True

        rpc_calls = []
        original_call = sc._conn.call

        def spy(method, *args, **kwargs):
            rpc_calls.append(method)
            return original_call(method, *args, **kwargs)

        sc._conn.call = spy  # type: ignore[method-assign]

        c = Call(name="f", arguments={"xs": [1, 2]}, module="m", version="1")
        prepared = sc.prepare(c)
        assert prepared.digested.to_lookup_key() == c.to_lookup_key()
        assert list(server.cache.values.list()) == []  # nothing stashed
        with pytest.raises(Rejected):
            prepared.commit(42)
        assert rpc_calls == [], f"unexpected RPCs: {rpc_calls}"
    finally:
        sc.close()


def test_reconnect_invalidates_info_cache(remote, server_cache):
    """`reconnect()` drops the cached info so the next read re-fetches."""
    info1 = remote.info()
    pid1 = info1["pid"]
    assert remote._info_cache is not None
    remote.reconnect()
    assert remote._info_cache is None
    # First post-reconnect read_only access re-populates the cache.
    _ = remote.read_only
    assert remote._info_cache is not None
    # Same in-process server thread → same pid; the point is the
    # cache was repopulated, not its content.
    assert remote._info_cache["pid"] == pid1


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


def test_reconnect_reopens_subprocess(remote, server_cache):
    key = remote.save(Call(name="f", arguments={"x": 1}, result=1))
    remote.reconnect()
    # After reconnect a new server thread is running against a *fresh* cache
    # in our test fixture — wait, actually the fixture reuses server_cache,
    # so the data should still be there.
    assert remote.contains(key)


def test_close_is_idempotent(remote):
    remote.close()
    remote.close()


# ---------------------------------------------------------------------------
# Diagnostics on connection drop
# ---------------------------------------------------------------------------


class _DeadConnection(_Connection):
    """Transport whose 'server' is already EOF — first call raises immediately."""

    def __init__(self, diag: str = ""):
        super().__init__()
        self._diag = diag

    def _open(self):
        # Write side has no reader; read side is already at EOF.
        client_in_r, _server_out_w = os.pipe()
        os.close(_server_out_w)
        _server_in_r, client_out_w = os.pipe()
        os.close(_server_in_r)
        stdin = os.fdopen(client_out_w, "wb", buffering=0)
        stdout = os.fdopen(client_in_r, "rb", buffering=0)
        return stdin, stdout

    def _diagnose(self) -> str:
        return self._diag


def test_connection_drop_includes_diagnose_output():
    """When the remote dies, the diagnose() string is part of the error."""
    from fleche.remote import RemoteConnectionError

    conn = _DeadConnection(diag="remote exit code: 127\nmodule: command not found")
    with pytest.raises(RemoteConnectionError) as excinfo:
        conn.call("contains", "abc")
    msg = str(excinfo.value)
    assert "Remote cache connection lost during 'contains'" in msg
    assert "SshCache.reconnect()" in msg
    assert "remote exit code: 127" in msg
    assert "module: command not found" in msg


def test_connection_drop_without_diagnose_keeps_old_message():
    """Empty _diagnose() (base default) leaves the error message unchanged."""
    from fleche.remote import RemoteConnectionError

    conn = _DeadConnection(diag="")
    with pytest.raises(RemoteConnectionError) as excinfo:
        conn.call("contains", "abc")
    msg = str(excinfo.value)
    assert "Remote cache connection lost during 'contains'" in msg
    assert "SshCache.reconnect()" in msg
    # No spurious blank lines appended.
    assert not msg.endswith("\n")


def test_info_round_trip(remote, server_cache):
    """`SshCache.info()` returns the server's self-snapshot."""
    from fleche.config import cache_to_config

    info = remote.info()
    assert info["cache"] == cache_to_config(server_cache)
    assert info["cwd"] == os.getcwd()
    assert isinstance(info["hostname"], str) and info["hostname"]
    assert info["python"] == sys.executable
    assert info["pid"] == os.getpid()
    # cache_name is None in the test rig (the in-process serve() takes no arg).
    assert info["cache_name"] is None


def test_info_echoes_cache_name():
    """`serve(..., cache_name=...)` makes the name visible to info()."""
    import sys as _sys

    server = Cache(ValueMemory({}), CallMemory({}))
    sc = SshCache(host="test-host")

    class _NamedPipe(_PipeConnection):
        def _open(self):
            import os as _os

            server_in_r, client_out_w = _os.pipe()
            client_in_r, server_out_w = _os.pipe()
            client_stdin = _os.fdopen(client_out_w, "wb", buffering=0)
            client_stdout = _os.fdopen(client_in_r, "rb", buffering=0)
            self._server_stdin = _os.fdopen(server_in_r, "rb", buffering=0)
            self._server_stdout = _os.fdopen(server_out_w, "wb", buffering=0)
            self._thread = threading.Thread(
                target=serve,
                args=(self._server_stdin, self._server_stdout, self._cache),
                kwargs={"cache_name": "myname"},
                daemon=True,
            )
            self._thread.start()
            return client_stdin, client_stdout

    object.__setattr__(sc, "_conn", _NamedPipe(server))
    try:
        assert sc.info()["cache_name"] == "myname"
    finally:
        sc.close()


# ---------------------------------------------------------------------------
# Info redaction and version handshake
# ---------------------------------------------------------------------------


def test_server_info_redacts_credentials(tmp_path):
    """The config in the info handshake carries neither signing keys nor URL passwords."""
    from fleche.caches import Cache
    from fleche.remote import _server_info
    from fleche.storage import CallMemory, ValuePickleFile

    key = bytes(range(32))
    cache = Cache(ValuePickleFile(tmp_path, secret_key=[key]), CallMemory({}))
    config = _server_info(cache, None)["cache"]
    assert config["values"]["secret_key"] == "<redacted>"
    assert key.hex() not in repr(config)
    assert config["values"]["root"] == str(tmp_path)


def test_is_read_only_of_cache_stack_follows_write_target():
    """A ``CacheStack`` is read-only iff its write layer (``stack[0]``) is.

    :func:`~fleche.remote._is_read_only` is what the SSH client keys on to
    short-circuit ``save``/``evict`` without paying a wire round-trip only to
    receive :class:`~fleche.caches.Rejected`.  For a stack that flag must
    match ``CacheStack.save``'s actual write target — ``stack[0]`` — regardless
    of what the higher (read-through) layers permit; the read-only-ness of any
    ``stack[i>0]`` never blocks a save, and a writable ``stack[0]`` fronted by
    read-only higher layers must not be treated as read-only.  The base branch
    (a plain :class:`~fleche.caches.Cache` → ``False``) is already exercised
    by the ``remote`` fixture's ``info()`` handshake and the ``CachePool``
    branch by ``test_cache_pool.test_cache_pool_is_recognised_as_read_only``;
    this fills in the remaining ``CacheStack`` branch.
    """
    from fleche.caches import Cache, CacheStack, ReadOnlyCache
    from fleche.remote import _is_read_only
    from fleche.storage import CallMemory, ValueMemory

    def _mem() -> Cache:
        return Cache(ValueMemory({}), CallMemory({}))

    # Writable at the write layer, read-only above → not read-only.
    writable_first = CacheStack((_mem(), ReadOnlyCache(_mem())))
    assert _is_read_only(writable_first) is False

    # Read-only at the write layer → read-only (higher layers don't matter).
    ro_first = CacheStack((ReadOnlyCache(_mem()), _mem()))
    assert _is_read_only(ro_first) is True


def test_info_exposes_versions(remote):
    """info() includes `fleche_version` and `cloudpickle_version`."""
    info = remote.info()
    assert "fleche_version" in info
    assert "cloudpickle_version" in info
    # Same process, same versions.
    import cloudpickle as _cp
    from fleche.remote import _fleche_version

    assert info["fleche_version"] == _fleche_version()
    assert info["cloudpickle_version"] == _cp.__version__


def test_version_skew_logs_warning(remote, caplog):
    """Mismatched fleche/cloudpickle versions in info trigger a warning."""
    import logging
    from fleche.remote import _warn_on_version_skew

    caplog.set_level(logging.WARNING, logger="fleche.remote")
    _warn_on_version_skew(
        {"fleche_version": "999.0.0", "cloudpickle_version": "999.0"}
    )
    msgs = [r.getMessage() for r in caplog.records]
    assert any("fleche version skew" in m for m in msgs)
    assert any("cloudpickle version skew" in m for m in msgs)


def test_handshake_runs_on_first_op(remote, server_cache):
    """The first BaseCache method drives the handshake (populates info cache)."""
    assert remote._info_cache is None
    remote.contains("deadbeef")  # any op
    assert remote._info_cache is not None
    assert "fleche_version" in remote._info_cache


def test_forward_stderr_appends_to_buffer():
    """The stderr forwarder mirrors lines into the diagnostic buffer."""
    import collections as _c
    from fleche.remote import _forward_stderr

    buf: _c.deque[str] = _c.deque(maxlen=5)
    stream = io.BytesIO(b"module: command not found\nbash: line 1: oops\n")
    _forward_stderr(stream, "test.remote", buf)
    assert list(buf) == ["module: command not found\n", "bash: line 1: oops\n"]


# ---------------------------------------------------------------------------
# Server-side error recovery
# ---------------------------------------------------------------------------
#
# ``serve()`` documents two error-recovery contracts:
#
#   1. A frame whose payload isn't ``(method, args, kwargs)`` is logged and
#      skipped; the loop keeps reading subsequent frames instead of dying.
#   2. If a cache-raised exception cannot be cloudpickled, the server replaces
#      it with a ``RuntimeError`` carrying its repr + traceback so the client
#      always receives an ``("err", ...)`` frame instead of a wire-protocol
#      error (which would surface as a bare ``EOFError`` on the client).
#
# Both branches are exercised in-process by piping pre-built request bytes
# through ``serve()`` and inspecting the responses it writes back.


def test_serve_malformed_frame_is_skipped_and_loop_continues(caplog):
    """A non-tuple request is logged as malformed; the next well-formed
    frame is still handled, so a noisy client can't wedge the server."""
    import logging

    server_in = io.BytesIO()
    _write_frame(server_in, "not a tuple")          # malformed
    _write_frame(server_in, ("contains", ("0" * 64,), {}))  # well-formed
    server_in.seek(0)
    server_out = io.BytesIO()

    cache = Cache(ValueMemory({}), CallMemory({}))
    caplog.set_level(logging.ERROR, logger="fleche.remote")
    serve(server_in, server_out, cache)

    assert any(
        "Malformed request frame" in r.getMessage() for r in caplog.records
    ), "expected the malformed frame to be logged"

    # Exactly one response written — for the second, well-formed frame.
    server_out.seek(0)
    tag, payload = _read_frame(server_out)
    assert tag == "ok"
    assert payload is False  # `contains` misses on an empty cache
    with pytest.raises(EOFError):
        _read_frame(server_out)


def test_serve_falls_back_when_exception_is_unpicklable(monkeypatch):
    """Cache exceptions that can't be cloudpickled are wrapped in a
    ``RuntimeError`` so an ``("err", ...)`` frame is always delivered."""
    from fleche import remote as _remote

    class Unpicklable(RuntimeError):
        def __reduce__(self):
            raise TypeError("this exception cannot travel across the wire")

    def raising_dispatch(cache, method, args, kwargs):
        raise Unpicklable("boom")

    monkeypatch.setattr(_remote, "_dispatch", raising_dispatch)

    server_in = io.BytesIO()
    _write_frame(server_in, ("contains", ("0" * 64,), {}))
    server_in.seek(0)
    server_out = io.BytesIO()

    cache = Cache(ValueMemory({}), CallMemory({}))
    serve(server_in, server_out, cache)

    server_out.seek(0)
    tag, payload = _read_frame(server_out)
    assert tag == "err"
    # The fallback replaces the un-cloudpicklable exception with a plain
    # RuntimeError carrying enough context for a human to diagnose it.
    assert isinstance(payload, RuntimeError)
    assert not isinstance(payload, Unpicklable)
    msg = str(payload)
    assert "Unpicklable" in msg
    assert "boom" in msg


# ---------------------------------------------------------------------------
# Config integration
# ---------------------------------------------------------------------------


def test_cache_from_config_builds_sshcache():
    from fleche.config import cache_from_config

    c = cache_from_config(
        {
            "type": "ssh",
            "host": "user@example.com",
            "cache_name": "shared",
            "python": "python3.12",
            "ssh_options": ["-o", "ControlMaster=auto"],
        }
    )
    assert isinstance(c, SshCache)
    assert c.host == "user@example.com"
    assert c.cache_name == "shared"
    assert c.python == "python3.12"
    assert c.ssh_options == ("-o", "ControlMaster=auto")
    c.close()


def test_cache_to_config_round_trip():
    from fleche.config import cache_from_config, cache_to_config

    original = {
        "type": "ssh",
        "host": "user@example.com",
        "cache_name": "shared",
        "ssh_options": ["-o", "ControlMaster=auto"],
    }
    c = cache_from_config(original)
    try:
        d = cache_to_config(c)
    finally:
        c.close()
    assert d["type"] == "ssh"
    assert d["host"] == "user@example.com"
    assert d["cache_name"] == "shared"
    assert d["ssh_options"] == ["-o", "ControlMaster=auto"]


def test_sshcache_default_command_has_no_shell_wrapper():
    """Without setup_commands, args are passed as a list — no shell parsing."""
    c = SshCache(host="user@example.com", cache_name="shared")
    try:
        cmd = c._conn._build_command()
    finally:
        c.close()
    assert cmd[:2] == ["ssh", "user@example.com"]
    assert cmd[2:] == ["python3", "-m", "fleche", "remote", "--serve", "--cache", "shared"]


def test_sshcache_setup_commands_prefixed_with_exec():
    """setup_commands run via the remote shell and `exec` into the server."""
    c = SshCache(
        host="user@example.com",
        cache_name="shared",
        setup_commands=("module load python/3.11", "source ~/.venv/bin/activate"),
    )
    try:
        cmd = c._conn._build_command()
    finally:
        c.close()
    assert cmd[:2] == ["ssh", "user@example.com"]
    assert len(cmd) == 3, f"setup_commands should collapse into one shell arg, got {cmd!r}"
    remote = cmd[2]
    assert remote.startswith("module load python/3.11 && source ~/.venv/bin/activate && exec ")
    # The server invocation is shell-quoted so paths with spaces survive.
    assert "python3 -m fleche remote --serve --cache shared" in remote


def test_sshcache_setup_commands_config_round_trip():
    from fleche.config import cache_from_config, cache_to_config

    original = {
        "type": "ssh",
        "host": "user@example.com",
        "setup_commands": ["module load python/3.11", "source ~/.venv/bin/activate"],
    }
    c = cache_from_config(original)
    try:
        assert c.setup_commands == (
            "module load python/3.11",
            "source ~/.venv/bin/activate",
        )
        d = cache_to_config(c)
    finally:
        c.close()
    assert d["setup_commands"] == [
        "module load python/3.11",
        "source ~/.venv/bin/activate",
    ]


def test_sshcache_setup_commands_omitted_from_config_when_empty():
    from fleche.config import cache_to_config

    c = SshCache(host="user@example.com")
    try:
        d = cache_to_config(c)
    finally:
        c.close()
    assert "setup_commands" not in d


def test_sshcache_workdir_cds_before_exec():
    """workdir prepends a `cd` ahead of the server exec."""
    c = SshCache(
        host="user@example.com",
        cache_name="shared",
        workdir="~/my project",
    )
    try:
        cmd = c._conn._build_command()
    finally:
        c.close()
    assert cmd[:2] == ["ssh", "user@example.com"]
    assert len(cmd) == 3, f"workdir should collapse into one shell arg, got {cmd!r}"
    remote = cmd[2]
    # The workdir is shell-quoted so paths with spaces survive.
    assert remote.startswith("cd '~/my project' && exec ")
    assert "python3 -m fleche remote --serve --cache shared" in remote


def test_sshcache_workdir_runs_before_setup_commands():
    """The `cd` precedes setup_commands in the combined shell snippet."""
    c = SshCache(
        host="user@example.com",
        workdir="/opt/project",
        setup_commands=("source ~/.venv/bin/activate",),
    )
    try:
        cmd = c._conn._build_command()
    finally:
        c.close()
    remote = cmd[2]
    assert remote.startswith("cd /opt/project && source ~/.venv/bin/activate && exec ")


def test_sshcache_workdir_config_round_trip():
    from fleche.config import cache_from_config, cache_to_config

    original = {
        "type": "ssh",
        "host": "user@example.com",
        "workdir": "~/project",
    }
    c = cache_from_config(original)
    try:
        assert c.workdir == "~/project"
        d = cache_to_config(c)
    finally:
        c.close()
    assert d["workdir"] == "~/project"


def test_sshcache_workdir_omitted_from_config_when_unset():
    from fleche.config import cache_to_config

    c = SshCache(host="user@example.com")
    try:
        d = cache_to_config(c)
    finally:
        c.close()
    assert "workdir" not in d


# ---------------------------------------------------------------------------
# Real subprocess lifecycle (covers _SshConnection._open / _diagnose / _close)
# ---------------------------------------------------------------------------


def test_sshconnection_surfaces_remote_exit_code_and_stderr_tail():
    """Real-subprocess failure surfaces exit code + stderr tail to the caller.

    All other tests stub the transport with in-process pipes, so the
    :class:`_SshConnection` lifecycle (spawn, stderr forwarder, diagnose,
    teardown) is otherwise unexercised. Here we substitute the SSH argv
    with a local Python one-liner that writes to stderr and exits
    non-zero, then drive a single RPC: the resulting
    :class:`RemoteConnectionError` must carry the exit code and stderr
    tail produced by :meth:`_SshConnection._diagnose`. This is the
    user-visible promise that a failed ``module load`` / missing remote
    venv shows up as a useful error instead of a bare ``EOFError``.
    """
    from fleche.remote import RemoteConnectionError, _SshConnection

    script = (
        "import sys\n"
        "sys.stderr.write('module: command not found\\n')\n"
        "sys.stderr.flush()\n"
        "sys.exit(7)\n"
    )

    class _LocalSubprocess(_SshConnection):
        def _build_command(self):
            return [sys.executable, "-c", script]

    conn = _LocalSubprocess(
        host="local.host",
        python=sys.executable,
        cache_name=None,
        ssh_options=(),
        setup_commands=(),
    )
    try:
        with pytest.raises(RemoteConnectionError) as excinfo:
            conn.call("contains", "deadbeef")
    finally:
        conn.close()
    msg = str(excinfo.value)
    assert "Remote cache connection lost during 'contains'" in msg
    assert "remote exit code: 7" in msg
    assert "module: command not found" in msg
    # _close() drops the proc and the stderr thread.
    assert conn._proc is None
    assert conn._stderr_thread is None


class _HungProc:
    """``Popen`` double for a remote that never exits on its own.

    Every ``wait()`` times out, so ``_close()`` has to walk its full
    escalation ladder instead of returning after the first wait.
    """

    def __init__(self, stdin=None):
        self.stdin = io.BytesIO() if stdin is None else stdin
        self.events: list[str] = []

    def wait(self, timeout=None):
        self.events.append(f"wait({timeout})")
        raise subprocess.TimeoutExpired(cmd="ssh", timeout=timeout)

    def terminate(self):
        self.events.append("terminate")

    def kill(self):
        self.events.append("kill")


def _hung_connection(proc):
    conn = _SshConnection(
        host="local.host",
        python=sys.executable,
        cache_name=None,
        ssh_options=(),
        setup_commands=(),
    )
    conn._proc = proc
    return conn


def test_close_escalates_to_terminate_then_kill_when_remote_ignores_shutdown():
    """A remote that ignores EOF *and* SIGTERM is still reaped by ``_close``.

    Closing the client's end of stdin is the polite shutdown signal: the
    server's ``_read_frame`` sees EOF and its ``serve()`` loop returns.  A
    wedged remote (a hung ``module load``, an SSH session whose child
    ignores SIGTERM) never gets there, so ``_close`` must not simply block
    on ``wait()`` — otherwise ``SshCache.close()`` and the ``atexit`` hook
    registered in ``_ensure_open`` would hang the interpreter at shutdown
    and leak the subprocess.  The promise is a bounded, escalating ladder:
    wait briefly, ``terminate()``, wait again, ``kill()`` — and drop the
    handle either way.

    Both waits are driven to ``TimeoutExpired`` with a ``Popen`` double
    rather than a real wedged child: the timeouts are hard-coded 5s and 2s,
    which a real subprocess would spend for every run of the suite.
    """
    proc = _HungProc()
    conn = _hung_connection(proc)

    conn._close()

    assert proc.events == ["wait(5)", "terminate", "wait(2)", "kill"]
    assert conn._proc is None


def test_close_reaps_remote_even_when_stdin_close_fails():
    """A broken stdin pipe does not abort the rest of the teardown.

    When the remote has already died, closing the pipe raises — most often
    ``BrokenPipeError``.  That is precisely the case where reaping matters,
    so the stdin close is best-effort: ``_close`` swallows it and still
    runs the wait/terminate/kill ladder to completion.
    """

    class _BrokenStdin:
        def close(self):
            raise BrokenPipeError("remote already gone")

    proc = _HungProc(stdin=_BrokenStdin())
    conn = _hung_connection(proc)

    conn._close()

    assert proc.events == ["wait(5)", "terminate", "wait(2)", "kill"]
    assert conn._proc is None


def test_cache_stack_with_ssh_layer():
    """A stack of [local, ssh] composes via the existing array-of-tables path."""
    from fleche.config import cache_from_config
    from fleche.caches import CacheStack

    c = cache_from_config(
        [
            {"values": {"type": "memory"}, "calls": {"type": "memory"}},
            {"type": "ssh", "host": "user@example.com"},
        ]
    )
    assert isinstance(c, CacheStack)
    assert isinstance(c.stack[1], SshCache)
    c.stack[1].close()


# ---------------------------------------------------------------------------
# `_run_server` — the `python -m fleche remote --serve` entry point
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("cache_name", [None, "memory"])
def test_run_server_serves_active_cache_over_stdio_until_eof(monkeypatch, cache_name):
    """``_run_server`` is the entry point invoked by ``python -m fleche
    remote --serve``: it activates the named cache (when given), runs
    :func:`serve` over ``sys.stdin.buffer`` / ``sys.stdout.buffer``, and
    returns ``0`` on clean stdin EOF.

    The integration tests exercise this through a real subprocess where
    coverage doesn't propagate to the parent run, so this drives the
    function in-process with stubbed binary stdio streams. The single
    ``info`` request preloaded into the fake stdin lets us verify two
    contracts in one round-trip: the served cache matches the one
    selected by ``cache_name`` (``None`` → the active cache as it stood
    on entry; ``"memory"`` → the named cache installed via
    :func:`fleche.state.cache`), and ``cache_name`` is echoed back so a
    server launched with ``--cache NAME`` is recognisable from the
    client's ``info()``.
    """
    fake_stdin = io.BytesIO()
    _write_frame(fake_stdin, ("info", (), {}))
    fake_stdin.seek(0)
    fake_stdout = io.BytesIO()
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(buffer=fake_stdin))
    monkeypatch.setattr(sys, "stdout", types.SimpleNamespace(buffer=fake_stdout))

    # Pin a freshly-constructed clean cache as active.  Two reasons:
    # (1) `_run_server(cache_name)` calls `cache(cache_name)` which mutates
    # the active-cache ContextVar stickily — without a token reset the change
    # leaks into subsequent tests; (2) ``cache_to_config`` recurses into a
    # ``MemoryBackend.storage`` dict via ``dataclasses.asdict``, so an active
    # cache left populated by earlier tests would make the round-trip
    # comparison below crash on unrelated state.
    clean_cache = Cache(ValueMemory({}), CallMemory({}))
    cache_token = _state._CACHE.set(clean_cache)
    try:
        assert _run_server(cache_name=cache_name) == 0
    finally:
        _state._CACHE.reset(cache_token)

    fake_stdout.seek(0)
    tag, info = _read_frame(fake_stdout)
    assert tag == "ok"
    assert info["cache_name"] == cache_name
    expected_cache = (
        load_cache_config(cache_name) if cache_name is not None else clean_cache
    )
    assert info["cache"] == cache_to_config(expected_cache)
    # Clean EOF: no second frame queued.
    assert fake_stdout.read() == b""


# ---------------------------------------------------------------------------
# Paths do not cross the wire
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class _Holder:
    payload: Any


@pytest.fixture
def a_file(tmp_path):
    f = tmp_path / "data.txt"
    f.write_text("client bytes")
    return f


def test_save_value_rejects_a_bare_path(remote, server_cache, a_file):
    """A Path would arrive as a bare string the server resolves itself."""
    with pytest.raises(RemotePathUnsupported) as excinfo:
        remote.save_value(a_file)
    assert str(a_file) in str(excinfo.value)
    # Refused before the RPC: nothing reached the server.
    assert not server_cache.values.storage


@pytest.mark.parametrize(
    "wrap",
    [
        pytest.param(lambda p: [1, p], id="list"),
        pytest.param(lambda p: (p,), id="tuple"),
        pytest.param(lambda p: {"a": {"b": p}}, id="nested-dict"),
        pytest.param(lambda p: _Holder(payload=[p]), id="dataclass"),
    ],
)
def test_save_value_rejects_a_nested_path(remote, server_cache, a_file, wrap):
    """Destructuring walks into containers, so the guard has to as well."""
    with pytest.raises(RemotePathUnsupported):
        remote.save_value(wrap(a_file))
    assert not server_cache.values.storage


def test_save_value_still_accepts_the_bytes_escape_hatch(remote, a_file):
    """Returning ``bytes`` is the documented way to ship content remotely."""
    key = remote.save_value(a_file.read_bytes())
    assert remote.load_value(key) == b"client bytes"


def test_rejection_is_a_save_error(a_file):
    """``SaveError`` is what the two-phase save protocol degrades on."""
    assert issubclass(RemotePathUnsupported, SaveError)


def test_prepare_degrades_a_path_argument_to_a_digest_only_reference(remote, a_file):
    """The sealed key must still be the one a later lookup computes.

    This is the regression the guard buys: letting the path through made the
    server digest *its* view of that name, so the record was filed under a
    key no client could reproduce.
    """
    call = Call(name="f", arguments={"p": a_file, "n": 3})
    prepared = remote.prepare(call)
    assert prepared.to_lookup_key() == call.to_lookup_key()
    # The argument survives as its (locally computed) digest, not as content.
    assert prepared.digested.arguments["p"] == digest(a_file)


def test_saving_a_live_call_carrying_a_path_is_rejected(remote, server_cache, a_file):
    """The one-shot form ships values too — the server would stash them."""
    with pytest.raises(Rejected):
        remote.save(Call(name="f", arguments={"p": a_file}, result=1))
    with pytest.raises(Rejected):
        remote.save(Call(name="f", arguments={"x": 1}, result=[a_file]))
    assert not server_cache.calls.storage


def test_load_value_refuses_a_path_materialized_on_the_server(
    remote, server_cache, a_file
):
    """A path stored remotely comes back pointing into the server's temp dir.

    Materialization happens on the server's filesystem and only the *name*
    travels back, so the client would be handed a dangling reference — one
    the server unlinks as soon as its own reference dies.
    """
    key = server_cache.values.save(a_file)  # stored server-side, by content
    with pytest.raises(RemotePathUnsupported) as excinfo:
        remote.load_value(key)
    assert key in str(excinfo.value)


def test_load_value_refuses_a_path_nested_in_a_container(
    remote, server_cache, a_file
):
    key = server_cache.values.save({"out": [a_file]})
    with pytest.raises(RemotePathUnsupported):
        remote.load_value(key)


def test_lazy_call_only_trips_on_the_path_value(remote, server_cache, a_file):
    """Records stay queryable; only touching the path value fails."""
    key = server_cache.save(Call(name="f", arguments={"x": 1}, result=a_file))
    lc = remote.load(key)
    assert dict(lc.arguments) == {"x": 1}
    with pytest.raises(RemotePathUnsupported):
        lc.result


# ---------------------------------------------------------------------------
# The two-phase protocol is a values-over-the-wire path too
# ---------------------------------------------------------------------------


_Bundle = collections.namedtuple("_Bundle", ["out", "score"])


def test_prepare_does_not_ship_a_call_carrying_a_path(remote, server_cache, a_file):
    """`prepare` is the one RPC that sends argument *values*, not digests.

    Shipping the live call would hand the server a path string to resolve
    against its own filesystem — the bug the guard exists to stop — so the
    arguments are stashed one at a time instead.
    """
    call = Call(name="f", arguments={"p": a_file, "n": 3})
    prepared = remote.prepare(call)
    # Sealed locally: the key is still the one a later lookup computes.
    assert prepared.to_lookup_key() == call.to_lookup_key()
    assert prepared.digested.arguments["p"] == digest(a_file)
    # Nothing about the path reached the server — not the record, not the
    # content bytes it would have been split into.
    assert digest(a_file) not in server_cache.values.storage
    assert a_file.read_bytes() not in server_cache.values.storage.values()


def test_prepare_degrades_only_the_path_argument_not_its_siblings(
    remote, server_cache, a_file
):
    """One unshippable argument must not take the whole call down with it.

    The fallback used to be a blanket `BaseCache.prepare`, which digests
    everything and stores nothing: `f(p: Path, payload)` lost `payload` too,
    and `load(key).arguments["payload"]` came back a bare digest for no
    reason.  Only the path cannot cross.
    """
    payload = {"rows": [1, 2, 3]}
    call = Call(name="f", arguments={"p": a_file, "payload": payload})
    prepared = remote.prepare(call)

    # The sibling was stored on the remote and reads back as a value...
    assert remote.load_value(prepared.digested.arguments["payload"]) == payload
    # ...while the path is a digest-only reference computed here.
    assert prepared.digested.arguments["p"] == digest(a_file)
    assert digest(a_file) not in server_cache.values.storage

    # End to end: the filed record hands back the sibling, not a digest.
    key = prepared.commit(1)
    loaded = remote.load(key)
    assert loaded.arguments["payload"] == payload
    # The path argument stays a digest, which is the documented degradation:
    # keyed correctly, content not retrievable from the remote.
    assert loaded.arguments["p"] == digest(a_file)


def test_prepare_still_uses_the_remote_when_no_path_is_involved(remote, server_cache):
    """The fallback must be narrow: ordinary calls keep the one-round-trip path."""
    prepared = remote.prepare(Call(name="f", arguments={"x": 1, "y": "two"}))
    assert (
        prepared.to_lookup_key()
        == Call(name="f", arguments={"x": 1, "y": "two"}).to_lookup_key()
    )
    assert server_cache.values.storage  # the remote stashed the arguments


def test_committing_a_path_result_is_rejected(remote, a_file):
    """`commit` ships the result through `save`; a path must not slip through."""
    prepared = remote.prepare(Call(name="f", arguments={"x": 1}))
    with pytest.raises(Rejected):
        prepared.commit(a_file)


@pytest.mark.parametrize(
    "wrap",
    [
        pytest.param(lambda p: _Bundle(p, 0.5), id="namedtuple"),
        pytest.param(lambda p: {p}, id="set"),
    ],
)
def test_paths_hidden_in_destructuring_opaque_containers_are_refused(
    remote, server_cache, a_file, wrap
):
    """Destructuring stores these verbatim, but `digest` reads the file anyway.

    So the far side would digest the same name against its own filesystem —
    the guard has to follow `digest`, not destructuring, or the seal breaks
    exactly as it did before.
    """
    with pytest.raises(RemotePathUnsupported):
        remote.save_value(wrap(a_file))
    assert not server_cache.values.storage
