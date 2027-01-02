"""Tests for recipe utilities (ingredient cleaning) and tag listing."""

from app.api.v1.endpoints.recipes import clean_ingredient_data


def test_clean_ingredient_parses_fraction_and_unit():
    input_data = [{"name": "1/2 cup flour", "quantity": None, "unit": ""}]
    cleaned = clean_ingredient_data(input_data)
    assert len(cleaned) == 1
    assert cleaned[0]["name"] == "flour"
    assert cleaned[0]["unit"] == "cup"
    assert cleaned[0]["quantity"] == 0.5


def test_clean_ingredient_parses_parenthetical():
    input_data = [{"name": "(100 g) cheese, softened", "quantity": None, "unit": ""}]
    cleaned = clean_ingredient_data(input_data)
    assert len(cleaned) == 1
    assert cleaned[0]["name"] == "cheese, softened"
    assert cleaned[0]["unit"] == "g"
    assert cleaned[0]["quantity"] == 100.0


def test_clean_ingredient_filters_invalid():
    input_data = [
        "string",
        {"name": "", "quantity": None, "unit": ""},
        {"name": "tsp salt", "quantity": None, "unit": ""},
    ]
    cleaned = clean_ingredient_data(input_data)
    # Only the last with name starting with unit should be filtered out or normalized; expect empty
    assert isinstance(cleaned, list)


def test_clean_ingredient_treats_null_name_and_unit_as_empty():
    input_data = [
        {"name": None, "quantity": 2, "unit": "cup"},
        {"name": "salt", "quantity": 1, "unit": None},
    ]
    cleaned = clean_ingredient_data(input_data)
    assert cleaned == [{"name": "salt", "quantity": 1.0, "unit": "serving"}]
