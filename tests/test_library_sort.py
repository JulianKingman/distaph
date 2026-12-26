"""The order of the Library: engine/library.py SORTS."""

import sqlite3
import sys
import time

import pytest

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from engine import library  # noqa: E402
from engine.media import local_day  # noqa: E402

CLIPS = [  # id, name, filmed, added; listed in the order they were filmed
    ("a", "4.mov", "2026-10-19T23:30:00-05:00", "2026-12-02T00:00:00+00:00"),
    ("b", "2.mov", "2026-10-20", "2026-12-01T00:00:00+00:00"),  # only a day
    ("c", "5.mov", "2026-10-20T13:00:00-05:00", "2026-12-01T00:00:00+00:00"),
    ("d", "1.mov", "2026-10-20T18:30:00+00:00", "2026-12-03T00:00:00+00:00"),
    ("e", "3.mov", "2026-10-21T02:00:00+00:00", "2026-12-02T00:00:00+00:00"),  # still the 20th
    ("f", "6.mov", None, "2026-12-01T00:00:00+00:00"),
]


@pytest.fixture
def order(monkeypatch):
    monkeypatch.setenv("TZ", "America/Chicago")
    time.tzset()
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE clip (id, source_name, capture_date, ingested_at)")
    conn.executemany("INSERT INTO clip VALUES (?, ?, ?, ?)", CLIPS[::-1])
    yield lambda sort: "".join(r[0] for r in conn.execute(
        f"SELECT c.id FROM clip c ORDER BY {library.SORTS[sort]}"))
    monkeypatch.undo()
    time.tzset()


def test_date_filmed_goes_both_ways_with_undated_last(order):
    assert order("date") == "abcdef"
    assert order("date_desc") == "edcbaf"
    days = [local_day(c[2]) for c in CLIPS[:5]]
    assert days == sorted(days)  # the days shown never go backwards


def test_name_and_added_go_both_ways(order):
    assert order("name") == "dbeacf"
    assert order("name_desc") == "fcaebd"
    assert order("added") == "deabcf"
    assert order("added_asc") == "bcfead"
