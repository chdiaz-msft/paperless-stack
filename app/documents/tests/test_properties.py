"""Property-based tests for the pure parsing/serialisation helpers."""

from datetime import date

from hypothesis import given
from hypothesis import strategies as st

from documents.extraction import PLACEHOLDERS, _po_numbers, placeholder, valid_date, valid_identifier
from documents.search import _spreadsheet_text

identifiers = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_-]{0,20}", fullmatch=True).filter(lambda v: not placeholder(v))


@given(st.dates())
def test_iso_dates_are_valid(day: date) -> None:
    assert valid_date(day.isoformat())


@given(st.text(max_size=12))
def test_valid_dates_are_canonical_iso(value: str) -> None:
    if valid_date(value):
        assert date.fromisoformat(value).isoformat() == value


@given(st.sampled_from(sorted(PLACEHOLDERS)), st.sampled_from([str.lower, str.upper, str.title]), st.integers(0, 3))
def test_placeholders_ignore_case_and_padding(word: str, case: object, pad: int) -> None:
    assert callable(case)
    assert placeholder(" " * pad + case(word) + " " * pad)
    assert not valid_identifier(word)


@given(st.lists(identifiers, min_size=1, max_size=6))
def test_po_numbers_deduplicate_in_order(numbers: list[str]) -> None:
    issues: list[str] = []
    result = _po_numbers(", ".join(numbers), issues)
    assert issues == []
    assert result == list(dict.fromkeys(numbers))


@given(st.text(max_size=40))
def test_po_numbers_either_parse_cleanly_or_report(value: str) -> None:
    issues: list[str] = []
    result = _po_numbers(value, issues)
    assert bool(result) != bool(issues)
    assert all(valid_identifier(item) for item in result)
    assert len(result) == len(set(result))


@given(st.one_of(st.text(min_size=1), st.integers(), st.decimals(allow_nan=False), st.booleans()))
def test_spreadsheet_cells_can_never_start_a_formula(value: object) -> None:
    cell = _spreadsheet_text(value)
    assert cell == "" or cell.startswith("'")
