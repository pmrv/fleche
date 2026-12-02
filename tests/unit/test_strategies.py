"""Pins for the shared hypothesis strategies in ``tests/strategies.py``."""
import dataclasses as dc

from hypothesis import given
from hypothesis import strategies as st

from tests.strategies import dataclasses, namedtuples


@given(dataclasses(st.integers()))
def test_dataclasses_carry_drawn_values(value):
    """Fields hold the drawn values, not their own names (#899)."""
    assert all(isinstance(getattr(value, f.name), int) for f in dc.fields(value))


@given(namedtuples(st.integers()))
def test_namedtuples_carry_drawn_values(value):
    assert all(isinstance(v, int) for v in value)
