"""Settings read from environment variables (see .env.example).

Each phase adds the fields it uses; unknown variables in the environment are ignored.
"""

from functools import cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Env var names are matched case-insensitively: DATABASE_URL -> database_url.
    database_url: str
    # Only the ingestion service calls TMDB, so it is optional here; the ingestion
    # code fails with a clear message when it is missing. SecretStr hides the value
    # in logs and error messages (it prints as '**********').
    tmdb_api_key: SecretStr | None = None
    # Changing the model means re-embedding every movie (vectors from different models
    # are not comparable). Rows store model_name, so old and new can coexist meanwhile.
    embedding_model: str = "intfloat/multilingual-e5-small"
    # Signs and verifies the access tokens, in api and recommender alike. Optional here
    # so services that never touch tokens (ingestion) start without it; common.auth
    # refuses a missing, short or example value when a token is made or checked.
    jwt_secret: SecretStr | None = None


@cache
def get_settings() -> Settings:
    # Cached so the environment is read once per process, and lazily so importing
    # this module (e.g. in tests) does not fail when a variable is missing.
    return Settings()
