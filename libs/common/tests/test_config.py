"""Settings checks that protect money."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from common.config import Settings


def test_enabled_llm_with_a_zero_price_is_refused() -> None:
    with pytest.raises(ValidationError, match="PRICE"):
        Settings(database_url="postgresql://x", llm_enabled=True, llm_price_output_per_mtok=0)


def test_zero_prices_are_fine_while_the_llm_is_off() -> None:
    settings = Settings(database_url="x", llm_enabled=False, llm_price_input_per_mtok=0)
    assert settings.llm_price_input_per_mtok == Decimal(0)
