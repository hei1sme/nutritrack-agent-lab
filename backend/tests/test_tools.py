import json

import pytest

from app import db, plans, tools

RECIPES = db.SEED["recipes"]


def call(name, **arguments):
    return tools.execute(name, json.dumps(arguments), "c1")


def ids(outcome):
    return [r["recipe_id"] for r in outcome.result["recipes"]]


@pytest.mark.parametrize("have", [None, ["egg", "tomato"], ["egg", "tomato", "rice", "cheese"], ["chicken"]])
@pytest.mark.parametrize("minutes", [None, 10, 20, 21])
@pytest.mark.parametrize("kcal", [None, 200, 500, 501])
def test_search_applies_every_filter(have, minutes, kcal):
    if have is None and minutes is None and kcal is None:
        assert call("search_recipes").status == "rejected"
        return
    expected = [
        r["id"]
        for r in sorted(RECIPES, key=lambda r: (r["minutes"], r["id"]))
        if (have is None or set(r["ingredients"]) <= set(have))
        and (minutes is None or r["minutes"] < minutes)
        and (kcal is None or r["kcal"] < kcal)
    ]
    outcome = call("search_recipes", ingredients=have, under_minutes=minutes, under_kcal=kcal)
    assert outcome.result["match_count"] == len(expected)
    assert ids(outcome) == expected[:8]


def test_under_excludes_the_boundary_and_at_most_includes_it():
    found = ids(call("search_recipes", ingredients=["egg", "tomato"], under_minutes=20, under_kcal=500))
    assert found == ["r01", "r02"]  # r03 takes exactly 20 minutes, r04 is exactly 500 kcal
    found = ids(call("search_recipes", ingredients=["egg", "tomato"], at_most_minutes=20, at_most_kcal=500))
    assert found == ["r04", "r01", "r02", "r03"]


def test_ingredient_names_are_normalised_and_unknown_ones_reported():
    outcome = call(
        "search_recipes", ingredients=["Eggs", " TOMATOES ", "unobtainium"], under_minutes=13, under_kcal=400
    )
    assert ids(outcome) == ["r01"]
    assert outcome.result["unrecognized_ingredients"] == ["unobtainium"]


def test_details_include_provenance():
    result = call("get_recipe_details", recipe_id="r01").result
    assert result["provenance"]["source"] == "synthetic"
    assert result["steps"] and result["staples"]


def test_pantry_splits_have_and_missing():
    assert call("check_pantry", ingredients=["Eggs", "spinach", "saffron"]).result == {
        "have": ["egg"],
        "missing": ["spinach", "saffron"],
    }
    assert call("check_pantry", recipe_id="r09").result == {
        "have": ["tofu", "garlic", "soy sauce", "oil"],
        "missing": ["spinach"],
    }
    assert "missing" not in call("check_pantry").result


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("search_recipes", "{not json"),
        ("search_recipes", "{}"),
        ("search_recipes", '{"under_minutes": -5}'),
        ("search_recipes", '{"under_kcal": 500, "drop": "table"}'),
        ("get_recipe_details", '{"recipe_id": "1 OR 1=1"}'),
        ("propose_meal_plan", '{"items": []}'),
        ("propose_meal_plan", json.dumps({"items": [{"recipe_id": "r01", "day": 1, "meal": "lunch"}] * 2})),
        ("save_meal_plan", "{}"),
    ],
)
def test_bad_arguments_are_rejected(name, raw):
    outcome = tools.execute(name, raw, "c1")
    assert outcome.status == "rejected"
    assert "error" in outcome.result


def test_unknown_recipe_fails_without_a_preview():
    assert call("get_recipe_details", recipe_id="r99").status == "failed"
    assert call("propose_meal_plan", items=[{"recipe_id": "r99", "day": 1, "meal": "lunch"}]).status == "failed"
    assert plans.pending("c1") is None


def test_rejected_arguments_are_sanitised_for_display():
    outcome = tools.execute("search_recipes", '{"key": "sk-abcdefghijklmnop",\x00' + "x" * 999, "c1")
    assert "sk-abc" not in outcome.arguments and "\x00" not in outcome.arguments
    assert len(outcome.arguments) <= 300


def test_seed_macros_add_up():
    assert all(r["kcal"] == 4 * r["protein_g"] + 4 * r["carbs_g"] + 9 * r["fat_g"] for r in RECIPES)
