"""Compute movie embeddings and store them in movie_embeddings."""

import logging
from dataclasses import dataclass

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from common.config import get_settings
from common.embeddings import embed_passages
from common.models import Movie, MovieEmbedding
from ingestion.documents import TEXT_VERSION, build_document, document_hash

logger = logging.getLogger(__name__)

# Movies per model call + commit. Big enough to keep the model busy, small enough
# that progress shows up in the log and a crash loses little work.
COMMIT_BATCH_SIZE = 512


@dataclass
class EmbedReport:
    embedded: int = 0
    unchanged: int = 0


def embed_movies(session: Session, movie_ids: list[int] | None = None) -> EmbedReport:
    """Embed the given movies (all if None), skipping those whose text did not change."""
    model_name = get_settings().embedding_model
    # Outer join: movies without a vector for this model come back with hash None.
    query = select(Movie, MovieEmbedding.embedded_text_hash).outerjoin(
        MovieEmbedding,
        and_(MovieEmbedding.movie_id == Movie.id, MovieEmbedding.model_name == model_name),
    )
    if movie_ids is not None:
        query = query.where(Movie.id.in_(movie_ids))

    report = EmbedReport()
    todo: list[tuple[int, str, str]] = []  # (movie_id, document, hash)
    for movie, stored_hash in session.execute(query):
        document = build_document(movie)
        new_hash = document_hash(document)
        if new_hash == stored_hash:
            report.unchanged += 1
        else:
            todo.append((movie.id, document, new_hash))
    logger.info("%d to embed, %d unchanged (model %s)", len(todo), report.unchanged, model_name)

    for start in range(0, len(todo), COMMIT_BATCH_SIZE):
        batch = todo[start : start + COMMIT_BATCH_SIZE]
        vectors = embed_passages([document for _, document, _ in batch])
        rows = [
            {
                "movie_id": movie_id,
                "model_name": model_name,
                "text_version": TEXT_VERSION,
                "embedding": vector,
                "embedded_text_hash": new_hash,
            }
            for (movie_id, _, new_hash), vector in zip(batch, vectors, strict=True)
        ]
        statement = insert(MovieEmbedding).values(rows)
        statement = statement.on_conflict_do_update(
            index_elements=[MovieEmbedding.movie_id, MovieEmbedding.model_name],
            set_={
                name: statement.excluded[name]
                for name in ("text_version", "embedding", "embedded_text_hash")
            },
        )
        session.execute(statement)
        session.commit()
        report.embedded += len(batch)
        logger.info("embedded %d / %d", report.embedded, len(todo))
    return report
