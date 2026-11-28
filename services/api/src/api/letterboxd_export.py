"""Read a Letterboxd export (the ZIP, or its ratings.csv / watched.csv) into one entry
per film (spec §9, decisions 007 and 024). Pure functions: no database, easy to test.

Format, observed in a real export (Nov 2026):
- watched.csv, ratings.csv, watchlist.csv, likes/films.csv: one row per *film*, keyed by
  the film's URI (https://boxd.it/hTha).
- diary.csv, reviews.csv: one row per *viewing*; their URI points to the diary entry, not
  the film, so they are joined to the films by (title, year).
- profile.csv and the rest are never read (profile.csv holds the user's email and name).
"""

import csv
import io
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
# A ZIP bomb is a small file that expands to gigabytes. A real export is ~30 KB per few
# hundred films, so 50 MB uncompressed is far above any real one.
MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024

FILM_COLUMNS = ("Name", "Year", "Letterboxd URI")
# The files we use, with the columns each one must have.
WANTED = {
    "watched.csv": FILM_COLUMNS,
    "ratings.csv": (*FILM_COLUMNS, "Rating"),
    "watchlist.csv": FILM_COLUMNS,
    "likes/films.csv": FILM_COLUMNS,
    "diary.csv": (*FILM_COLUMNS, "Rating", "Rewatch", "Watched Date"),
    "reviews.csv": (*FILM_COLUMNS, "Rating", "Rewatch", "Review", "Watched Date"),
}

HOW_TO_EXPORT = "Upload the .zip from Letterboxd (Settings → Data → Export your data)"


class ExportError(ValueError):
    """The upload is not a usable export. `message` is shown to the user as is."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Entry:
    uri: str
    name: str
    year: int | None
    watched: bool = False
    rating: float | None = None
    liked: bool = False
    in_watchlist: bool = False
    watched_date: date | None = None
    rewatch: bool = False
    review: str | None = None


def read_upload(filename: str, data: bytes) -> tuple[list[Entry], bool]:
    """Entries of the uploaded file, and whether it was a full export (the ZIP).

    A full export is the user's whole history, so the import can drop films that are no
    longer in it; a single CSV only adds to what is there.
    """
    if zipfile.is_zipfile(io.BytesIO(data)):
        return parse_export(_read_zip(data)), True
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
    # By name, not by columns: watchlist.csv has exactly the same columns as watched.csv.
    for wanted in ("ratings", "watched"):
        if basename.startswith(wanted) and basename.endswith(".csv"):
            return parse_export({f"{wanted}.csv": _decode(data, basename)}), False
    raise ExportError("unsupported_file", f"{HOW_TO_EXPORT}, or its ratings.csv or watched.csv.")


def _read_zip(data: bytes) -> dict[str, str]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            for info in infos:
                path = PurePosixPath(info.filename.replace("\\", "/"))
                # Path traversal: "../../etc/x" or "/etc/x" would write outside the target
                # folder if extracted. Nothing is extracted to disk here, but such a ZIP is
                # not a Letterboxd export, so refuse it outright.
                if path.is_absolute() or ".." in path.parts or ":" in info.filename:
                    raise ExportError("unsafe_zip", "This ZIP contains unsafe file paths.")
            # file_size is the size each file declares in the ZIP. zipfile never
            # decompresses more than that (a file that lies fails its checksum), so
            # summing the declared sizes is enough to stop a bomb before reading.
            if sum(info.file_size for info in infos) > MAX_UNCOMPRESSED_BYTES:
                raise ExportError("zip_too_large", "This ZIP expands to more than 50 MB.")
            return {
                info.filename: _decode(archive.read(info), info.filename)
                for info in infos
                if info.filename in WANTED
            }
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, EOFError) as error:
        raise ExportError("bad_zip", f"This ZIP could not be read ({error}).") from None


def _decode(raw: bytes, name: str) -> str:
    try:
        # utf-8-sig also strips the byte-order mark that Excel adds when it saves a CSV.
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ExportError("bad_encoding", f"{name} is not UTF-8 text.") from None


def _rows(files: dict[str, str], name: str) -> list[dict[str, str]]:
    if name not in files:
        return []
    # restval="": a short (truncated) row gets "" for its missing columns instead of None,
    # so the parsers below see an empty value, not a crash.
    reader = csv.DictReader(io.StringIO(files[name]), restval="")
    missing = [column for column in WANTED[name] if column not in (reader.fieldnames or [])]
    if missing:
        raise ExportError(
            "missing_columns", f"{name} is missing the columns: {', '.join(missing)}."
        )
    # A row without a URI cannot be merged with the other files: skip it.
    return [row for row in reader if row["Letterboxd URI"].strip()]


def title_key(name: str, year: int | None) -> tuple[str, int | None]:
    """Same film in diary.csv and watched.csv: compare titles ignoring case and accents."""
    plain = unicodedata.normalize("NFKD", name)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(plain.casefold().split()), year


def _year(value: str) -> int | None:
    return int(value) if value.strip().isdigit() else None


def _rating(value: str) -> float | None:
    try:
        rating = float(value)
    except ValueError:
        return None
    return rating if 0.5 <= rating <= 5 else None


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def parse_export(files: dict[str, str]) -> list[Entry]:
    """Merge the export's CSVs (file name -> text) into one Entry per film."""
    if "watched.csv" not in files and "ratings.csv" not in files:
        raise ExportError("no_films", f"No watched.csv or ratings.csv found. {HOW_TO_EXPORT}.")
    films: dict[str, Entry] = {}

    def film(row: dict[str, str]) -> Entry:
        uri = row["Letterboxd URI"].strip()
        if uri not in films:
            films[uri] = Entry(uri=uri, name=row["Name"].strip(), year=_year(row["Year"]))
        return films[uri]

    for row in _rows(files, "watched.csv"):
        film(row).watched = True
    for row in _rows(files, "ratings.csv"):
        entry = film(row)
        entry.watched = True
        entry.rating = _rating(row["Rating"])
    for row in _rows(files, "likes/films.csv"):
        entry = film(row)
        entry.liked = True
        # Letterboxd marks a film watched when it is liked; a liked film missing from
        # watched.csv (seen once in a real export) is still one the user has seen.
        entry.watched = True
    for row in _rows(files, "watchlist.csv"):
        film(row).in_watchlist = True

    # Diary and reviews: join by (title, year), oldest viewing first, so the latest
    # viewing's date and review win.
    by_title = {title_key(entry.name, entry.year): entry for entry in films.values()}
    viewings = _rows(files, "diary.csv") + _rows(files, "reviews.csv")
    viewings.sort(key=lambda row: _date(row["Watched Date"]) or date.min)
    for row in viewings:
        key = title_key(row["Name"].strip(), _year(row["Year"]))
        entry = by_title.get(key)
        if entry is None:
            # Not in watched.csv (not seen in real exports): keep it under the diary
            # entry's URI rather than lose the viewing.
            entry = by_title[key] = film(row)
        entry.watched = True
        entry.watched_date = _date(row["Watched Date"]) or entry.watched_date
        entry.rewatch = entry.rewatch or row["Rewatch"].strip() == "Yes"
        if entry.rating is None:
            entry.rating = _rating(row["Rating"])
        if row.get("Review", "").strip():
            entry.review = row["Review"]
    return list(films.values())
