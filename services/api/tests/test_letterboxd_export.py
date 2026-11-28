"""The export parser: no database, only files in and entries out."""

import struct
from datetime import date

import pytest

from api.letterboxd_export import (
    MAX_UNCOMPRESSED_BYTES,
    Entry,
    ExportError,
    read_upload,
    title_key,
)


def by_name(entries: list[Entry]) -> dict[str, Entry]:
    return {entry.name: entry for entry in entries}


def error_code(filename: str, data: bytes) -> str:
    with pytest.raises(ExportError) as error:
        read_upload(filename, data)
    assert error.value.message  # always something to show the user
    return error.value.code


def test_the_zip_becomes_one_entry_per_film(export) -> None:
    entries, full_export = read_upload("letterboxd-export.zip", export.zip())

    assert full_export
    films = by_name(entries)
    # 18 watched + 2 only on the watchlist + 1 liked but missing from watched.csv.
    assert len(entries) == 21
    assert len({entry.uri for entry in entries}) == 21
    assert films["Parasite"].year == 2020  # kept as Letterboxd has it; matching copes
    assert films["Paddington 2"].watched and films["Paddington 2"].rating is None


def test_diary_and_reviews_join_by_title_and_year_latest_viewing_wins(export) -> None:
    films = by_name(read_upload("export.zip", export.zip())[0])

    interstellar = films["Interstellar"]
    # Two diary entries (the second a rewatch) and one review: still one film.
    assert interstellar.rating == 5
    assert interstellar.rewatch
    assert interstellar.watched_date == date(2025, 6, 9)
    assert interstellar.review.startswith("Second time.\n<blockquote>")  # multi-line, kept raw
    assert interstellar.liked
    assert interstellar.uri == "https://boxd.it/aa01"  # the film's URI, not a diary entry's

    # The diary writes "amelie"; watched.csv writes "Amélie": same film.
    assert films["Amélie"].watched_date == date(2024, 3, 4)


def test_watchlist_likes_and_watched_flags(export) -> None:
    films = by_name(read_upload("export.zip", export.zip())[0])

    assert not films["Perfect Days"].watched and films["Perfect Days"].in_watchlist
    assert films["Toy Story"].watched and films["Toy Story"].in_watchlist
    assert films["Moonlight"].liked and films["Moonlight"].watched


def test_personal_files_are_never_read(export) -> None:
    entries, _ = read_upload("export.zip", export.zip())

    assert not any("fake@example.com" in str(vars(entry)) for entry in entries)


def test_a_single_ratings_or_watched_csv_is_accepted_and_merges_only(export) -> None:
    files = export.files()

    ratings, full_export = read_upload("ratings.csv", files["ratings.csv"].encode())
    watched, _ = read_upload("watched (1).csv", files["watched.csv"].encode())

    assert not full_export
    assert len(ratings) == 17 and len(watched) == 18


def test_a_truncated_row_is_skipped_not_a_crash() -> None:
    data = b"Date,Name,Year,Letterboxd URI,Rating\n2026-01-01,Heat,1995,https://boxd.it/x,4\n"
    data += b"2026-01-02,Alien\n"  # cut short, e.g. by hand editing

    entries, _ = read_upload("ratings.csv", data)

    assert [(entry.name, entry.rating) for entry in entries] == [("Heat", 4.0)]


def test_title_key_ignores_case_accents_and_spacing() -> None:
    assert title_key("Amélie", 2001) == title_key("  amelie ", 2001)
    assert title_key("Amélie", 2001) != title_key("Amélie", 2002)


@pytest.mark.parametrize(
    ("filename", "data", "code"),
    [
        ("export.zip", b"this is not a zip file", "unsupported_file"),
        ("watchlist.csv", b"Date,Name,Year,Letterboxd URI\n", "unsupported_file"),
        ("ratings.csv", b"Date,Name,Year\n2024-01-01,Up,2009\n", "missing_columns"),
        ("ratings.csv", "Date,Name,Year,Letterboxd URI,Rating\n".encode("utf-16"), "bad_encoding"),
        # Dicts are zipped inside the test (the `export` fixture is not available here).
        ("export.zip", {"profile.csv": "x"}, "no_films"),
        ("export.zip", {"../../etc/watched.csv": "x"}, "unsafe_zip"),
        ("export.zip", {"/abs/watched.csv": "x"}, "unsafe_zip"),
    ],
)
def test_bad_uploads_are_refused_with_a_reason(export, filename, data, code) -> None:
    if isinstance(data, dict):
        data = export.make_zip(data)
    assert error_code(filename, data) == code


def test_missing_columns_in_a_zip_name_the_file(export) -> None:
    data = export.zip(**{"diary.csv": "Date,Name,Year\n"})

    with pytest.raises(ExportError, match="diary.csv is missing the columns"):
        read_upload("export.zip", data)


def test_zip_bombs_are_refused(export) -> None:
    # 60 MB of zeros compresses to ~60 KB: small upload, huge once expanded.
    huge = b"0" * (MAX_UNCOMPRESSED_BYTES + 10_000_000)
    bomb = export.make_zip({**export.files(), "watched.csv": huge})

    assert len(bomb) < 1_000_000
    assert error_code("export.zip", bomb) == "zip_too_large"


def test_a_zip_that_lies_about_its_sizes_is_refused(export) -> None:
    # A bomb could declare tiny sizes to pass the 50 MB check. zipfile stops at the
    # declared size and the checksum then fails, so it is refused without expanding.
    data = bytearray(export.make_zip({"watched.csv": b"0" * 5_000_000}))
    struct.pack_into("<I", data, 22, 100)  # local file header: uncompressed size
    struct.pack_into("<I", data, data.rfind(b"PK\x01\x02") + 24, 100)  # central directory

    assert error_code("export.zip", bytes(data)) == "bad_zip"
