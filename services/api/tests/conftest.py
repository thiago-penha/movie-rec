"""Fixtures for the api tests: Letterboxd export ZIPs built from fixtures/letterboxd_export."""

import io
import zipfile
from pathlib import Path

import pytest

EXPORT_DIR = Path(__file__).parent / "fixtures" / "letterboxd_export"


def export_files() -> dict[str, str]:
    """The fake export as {path inside the ZIP: text}, e.g. 'likes/films.csv'."""
    return {
        path.relative_to(EXPORT_DIR).as_posix(): path.read_text(encoding="utf-8")
        for path in EXPORT_DIR.rglob("*.csv")
    }


def make_zip(files: dict[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def export_zip(**changes: str | bytes | None) -> bytes:
    """The fake export zipped; keyword args replace (or, with None, drop) one file.
    Use dict(...) syntax for names with dots: export_zip(**{"watched.csv": None})."""
    files: dict[str, str | bytes] = dict(export_files())
    for name, content in changes.items():
        if content is None:
            files.pop(name, None)
        else:
            files[name] = content
    return make_zip(files)


class Export:
    """The helpers above, handed to tests as the `export` fixture."""

    files = staticmethod(export_files)
    make_zip = staticmethod(make_zip)
    zip = staticmethod(export_zip)


@pytest.fixture
def export() -> type[Export]:
    return Export
