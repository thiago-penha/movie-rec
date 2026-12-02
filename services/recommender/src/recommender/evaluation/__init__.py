"""Retrieval evaluation (Phase 9, spec §7.6): `make eval`.

- metrics.py: Hit@10, Recall@k, MRR and the hold-out split.
- rank.py: the recommender's rankings in memory (exact search over the whole catalog).
- embedding.py: the models and document templates compared, with a vector cache.
- datasets.py: the catalog, real histories, TMDB lists and collections, text queries.
- __main__.py: runs every comparison and writes docs/eval-results.md.
"""
