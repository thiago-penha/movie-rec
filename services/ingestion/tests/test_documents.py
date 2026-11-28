import json
from pathlib import Path

from common.models import Movie
from ingestion import documents
from ingestion.documents import build_document, document_hash
from ingestion.mapper import details_to_row

FIXTURE = Path(__file__).parent / "fixtures" / "interstellar_details.json"


def interstellar() -> Movie:
    return Movie(**details_to_row(json.loads(FIXTURE.read_text(encoding="utf-8"))))


def test_document_follows_the_v3_template() -> None:
    document = build_document(interstellar())

    assert document.startswith(
        "Genres: Adventure, Drama, Science Fiction. "
        "Directed by Christopher Nolan. "
        "Keywords: spacecraft, race against time,"
    )
    assert "Mankind was born on Earth. It was never meant to die here. The adventures" in document
    assert not document.startswith("passage:")  # the prefix belongs to common.embeddings


def test_title_and_year_are_left_out_when_there_is_an_overview() -> None:
    document = build_document(interstellar())

    # They pulled in same-year movies and movies with similar titles (experiment 01).
    assert "Interstellar" not in document
    assert "2014" not in document


def test_cast_is_left_out() -> None:
    # Names that only look alike clustered movies by country (experiment 02).
    assert "McConaughey" not in build_document(interstellar())


def test_missing_parts_are_left_out_and_the_title_is_the_fallback() -> None:
    movie = Movie(title="Untitled", genres=["Drama"], directors=[], top_cast=[], keywords=[])
    movie.overview = ""

    # No overview: the title is the only hint of what the movie is about.
    assert build_document(movie) == "Untitled. Genres: Drama."


def test_hash_changes_with_the_text_and_with_the_template_version(monkeypatch) -> None:
    movie = interstellar()
    original = document_hash(build_document(movie))

    movie.overview = "A new overview."
    assert document_hash(build_document(movie)) != original

    movie.overview = interstellar().overview
    assert document_hash(build_document(movie)) == original
    monkeypatch.setattr(documents, "TEXT_VERSION", "v-test")
    assert document_hash(build_document(movie)) != original
