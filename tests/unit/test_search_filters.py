import pytest
from pydantic import ValidationError

from app.schemas.commerce import SearchFilters


def test_all_filters_are_optional():
    assert SearchFilters().model_dump(exclude_none=True) == {}


@pytest.mark.parametrize(
    "values",
    [
        {"cuisine": "  "},
        {"veg": "yes"},
        {"max_price": 0},
        {"max_price": -5},
        {"max_price": "100"},
        {"min_rating": 5.1},
        {"min_rating": float("nan")},
        {"max_eta_minutes": 0},
        {"city": "Delhi"},
        {"price_band": 4},
    ],
)
def test_invalid_filter_values_are_rejected(values):
    with pytest.raises(ValidationError):
        SearchFilters(**values)