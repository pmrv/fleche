"""Regression tests for races in Sql.save: threads (#218) and processes (#1047)."""

from dataclasses import replace

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError

from fleche.call import Call
from fleche.storage.sql import Sql

from tests.fixtures import run_workers


def test_sql_concurrent_save_no_integrity_error(tmp_path):
    """Multiple threads saving calls with overlapping keys must not raise IntegrityError.

    Threads save calls whose lookup keys collide (only 3 distinct inputs) so the
    check-evict-insert path in save() is exercised under genuine data races.
    """
    sql = Sql(str(tmp_path / "cache.db"))

    def save_call(worker):
        call = Call(name="compute", arguments={"x": worker % 3}, result=None)
        sql.save(call)

    errors = run_workers(save_call, 24)

    assert not errors, f"Concurrent saves raised errors: {errors}"
    stored_keys = list(sql.list())
    assert len(stored_keys) == 3, f"Expected 3 unique keys, got {len(stored_keys)}"


def test_save_keeps_record_inserted_by_other_process(tmp_path):
    """Losing the insert race to another process counts as saved (#1047).

    A second ``Sql`` on the same file stands in for the other process, since
    the per-key lock is per instance.  It writes right before the first flush
    of ours, i.e. after ``save`` has looked for an existing row.
    """
    ours, theirs = Sql(str(tmp_path / "cache.db")), Sql(str(tmp_path / "cache.db"))
    call = Call(name="compute", arguments={"x": 1}, result=None)
    winner = replace(call, metadata={"worker": {"id": "theirs"}})
    loser = replace(call, metadata={"worker": {"id": "ours"}})

    def save_winner(session, flush_context, instances):
        theirs.save(winner)

    event.listen(ours.session, "before_flush", save_winner, once=True)
    key = ours.save(loser)

    assert list(ours.list()) == [key]
    assert ours.load(key).metadata == winner.metadata


def test_save_raises_other_integrity_errors(tmp_path):
    """Only a key collision counts as saved, not a row the schema rejects."""
    sql = Sql(str(tmp_path / "cache.db"))
    with pytest.raises(IntegrityError, match="NOT NULL"):
        sql.save(Call(name=None, arguments={"x": 1}, result=None))
    assert list(sql.list()) == []
