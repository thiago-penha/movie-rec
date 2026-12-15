"""Settings read from environment variables (see .env.example).

Each phase adds the fields it uses; unknown variables in the environment are ignored.
"""

from decimal import Decimal
from functools import cache

from pydantic import SecretStr, model_validator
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

    # --- LLM explanations (Phase 10, spec §10.2). Only the recommender calls Claude. ---
    # Off unless the environment turns it on, so tests and CI never call the API.
    llm_enabled: bool = False
    anthropic_api_key: SecretStr | None = None
    llm_model: str = "claude-haiku-5-5"
    llm_daily_requests_per_user: int = 20
    llm_global_daily_budget_usd: Decimal = Decimal("1.00")
    # USD per million tokens, from Anthropic's pricing page (defaults: Claude Haiku 5.5).
    # They price each call for the daily budget; the Console spend limit is the hard stop.
    llm_price_input_per_mtok: Decimal = Decimal("0.10")
    llm_price_output_per_mtok: Decimal = Decimal("0.50")

    @model_validator(mode="after")
    def _llm_prices_set(self) -> "Settings":
        # A zero price makes every call "free", so the daily budget would never stop
        # anything. Fail at startup instead of discovering it on the bill.
        if self.llm_enabled and (
            self.llm_price_input_per_mtok <= 0 or self.llm_price_output_per_mtok <= 0
        ):
            raise ValueError("LLM_ENABLED=true needs LLM_PRICE_INPUT/OUTPUT_PER_MTOK above 0")
        return self


@cache
def get_settings() -> Settings:
    # Cached so the environment is read once per process, and lazily so importing
    # this module (e.g. in tests) does not fail when a variable is missing.
    return Settings()
