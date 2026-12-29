"""The four tools the model may call: argument schemas, implementations and the registry.

No tool here can save a meal plan. Saving lives in plans.approve, which only the HTTP
endpoint behind the Approve button calls.
"""

import json
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from . import db, plans

Ingredient = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
RecipeId = Annotated[str, StringConstraints(pattern=r"^r\d{2}$")]


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchRecipes(Args):
    ingredients: list[Ingredient] | None = Field(
        None,
        min_length=1,
        max_length=20,
        description="Everything the user has. Recipes needing anything else are excluded.",
    )
    under_minutes: int | None = Field(None, gt=0, le=600, description="For 'under 20' or 'less than 20' minutes.")
    at_most_minutes: int | None = Field(None, gt=0, le=600, description="For 'up to 20' or '20 or less' minutes.")
    under_kcal: int | None = Field(None, gt=0, le=5000, description="Per serving, for 'under 500' or 'below 500'.")
    at_most_kcal: int | None = Field(None, gt=0, le=5000, description="Per serving, for 'up to 500' or '500 or less'.")

    @model_validator(mode="after")
    def at_least_one_filter(self):
        if not self.model_dump(exclude_none=True):
            raise ValueError("give at least one filter")
        return self


class GetRecipeDetails(Args):
    recipe_id: RecipeId = Field(description="An id returned by search_recipes, such as r01.")


class CheckPantry(Args):
    recipe_id: RecipeId | None = Field(None, description="Compare the pantry with everything this recipe needs.")
    ingredients: list[Ingredient] | None = Field(
        None, min_length=1, max_length=20, description="Or compare it with these ingredients."
    )

    @model_validator(mode="after")
    def one_question(self):
        if self.recipe_id and self.ingredients:
            raise ValueError("give recipe_id or ingredients, not both")
        return self


class PlanItem(Args):
    recipe_id: RecipeId
    day: int = Field(ge=1, le=7, description="Day of the plan, 1 is today.")
    meal: Literal["breakfast", "lunch", "dinner"]
    servings: int = Field(1, ge=1, le=8)


class ProposeMealPlan(Args):
    items: list[PlanItem] = Field(min_length=1, max_length=21)

    @model_validator(mode="after")
    def one_recipe_per_slot(self):
        if len({(i.day, i.meal) for i in self.items}) < len(self.items):
            raise ValueError("each day and meal can hold only one recipe")
        return self


class ToolError(Exception):
    """A valid call that cannot be fulfilled. The message goes back to the model."""


def canonical(names: list[str], known: set[str]) -> tuple[list[str], list[str]]:
    """Map names such as 'Eggs' to seeded ingredients; also return the ones we do not know."""
    found, unknown = [], []
    for raw in names:
        name = raw.lower()
        forms = (name, name.removesuffix("s"), name.removesuffix("es"), f"{name}s")
        match = next((form for form in forms if form in known), None)
        target, value = (found, match) if match else (unknown, name)
        if value not in target:
            target.append(value)
    return found, unknown


def _known(con: sqlite3.Connection) -> set[str]:
    return {r["name"] for r in con.execute("SELECT name FROM recipe_ingredients UNION SELECT name FROM pantry")}


def search_recipes(args: SearchRecipes, con: sqlite3.Connection, _conversation_id: str) -> dict:
    where, params, unknown = [], [], []
    if args.ingredients is not None:
        have, unknown = canonical(args.ingredients, _known(con))
        where.append(
            "NOT EXISTS (SELECT 1 FROM recipe_ingredients i WHERE i.recipe_id = r.id AND i.staple = 0"
            f" AND i.name NOT IN ({','.join('?' * len(have))}))"
        )
        params += have
    limits = {
        "r.minutes < ?": args.under_minutes,
        "r.minutes <= ?": args.at_most_minutes,
        "r.kcal < ?": args.under_kcal,
        "r.kcal <= ?": args.at_most_kcal,
    }
    for condition, limit in limits.items():
        if limit is not None:
            where.append(condition)
            params.append(limit)
    rows = con.execute(
        f"SELECT r.* FROM recipes r WHERE {' AND '.join(where)} ORDER BY r.minutes, r.id", params
    ).fetchall()
    # shortcut: returns the first 8 matches, add paging once the catalogue outgrows the demo's 24 recipes
    result = {"match_count": len(rows), "recipes": [_summary(con, r) for r in rows[:8]]}
    if unknown:
        result["unrecognized_ingredients"] = unknown
    return result


def _summary(con: sqlite3.Connection, r: sqlite3.Row) -> dict:
    needs = con.execute(
        "SELECT name FROM recipe_ingredients WHERE recipe_id = ? AND staple = 0 ORDER BY rowid", (r["id"],)
    )
    return {
        "recipe_id": r["id"],
        "name": r["name"],
        "minutes": r["minutes"],
        "kcal_per_serving": r["kcal"],
        "protein_g": r["protein_g"],
        "ingredients": [i["name"] for i in needs],
    }


def _recipe(con: sqlite3.Connection, recipe_id: str) -> sqlite3.Row:
    row = con.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if row is None:
        raise ToolError(f"no recipe has id {recipe_id}")
    return row


def get_recipe_details(args: GetRecipeDetails, con: sqlite3.Connection, _conversation_id: str) -> dict:
    r = _recipe(con, args.recipe_id)
    parts = con.execute(
        "SELECT name, quantity, staple FROM recipe_ingredients WHERE recipe_id = ? ORDER BY rowid", (r["id"],)
    ).fetchall()
    return {
        **_summary(con, r),
        "servings": r["servings"],
        "carbs_g": r["carbs_g"],
        "fat_g": r["fat_g"],
        "ingredients": {p["name"]: p["quantity"] for p in parts if not p["staple"]},
        "staples": {p["name"]: p["quantity"] for p in parts if p["staple"]},
        "steps": json.loads(r["steps"]),
        "provenance": db.SEED["provenance"],
    }


def check_pantry(args: CheckPantry, con: sqlite3.Connection, _conversation_id: str) -> dict:
    pantry = [r["name"] for r in con.execute("SELECT name FROM pantry ORDER BY name")]
    if args.recipe_id:
        _recipe(con, args.recipe_id)
        rows = con.execute("SELECT name FROM recipe_ingredients WHERE recipe_id = ? ORDER BY rowid", (args.recipe_id,))
        wanted, unknown = [r["name"] for r in rows], []
    elif args.ingredients:
        wanted, unknown = canonical(args.ingredients, _known(con))
    else:
        return {"pantry": pantry}
    return {"have": [n for n in wanted if n in pantry], "missing": [n for n in wanted if n not in pantry] + unknown}


def propose_meal_plan(args: ProposeMealPlan, con: sqlite3.Connection, conversation_id: str) -> dict:
    items = []
    for item in args.items:
        r = _recipe(con, item.recipe_id)
        items.append({**item.model_dump(), "recipe_name": r["name"], "kcal_per_serving": r["kcal"]})
    items.sort(key=lambda i: (i["day"], ("breakfast", "lunch", "dinner").index(i["meal"])))
    plans.create_proposal(con, conversation_id, items)
    return {
        "status": "preview_not_saved",
        "items": items,
        "total_kcal_one_serving_each": sum(i["kcal_per_serving"] for i in items),
        "next_step": "The user must click Approve in the app. You cannot save it.",
    }


REGISTRY: dict[str, tuple[type[Args], Callable[..., dict], str]] = {
    "search_recipes": (
        SearchRecipes,
        search_recipes,
        "Find recipes that satisfy every given filter. Include only limits the user stated.",
    ),
    "get_recipe_details": (
        GetRecipeDetails,
        get_recipe_details,
        "Get quantities, steps, nutrition and data provenance for one recipe id.",
    ),
    "check_pantry": (
        CheckPantry,
        check_pantry,
        "Compare the user's saved pantry with a recipe or a list of ingredients. With no arguments, list the pantry.",
    ),
    "propose_meal_plan": (
        ProposeMealPlan,
        propose_meal_plan,
        "Prepare a meal plan preview from known recipe ids. This does not save anything.",
    ),
}


def _schema(model: type[Args]) -> dict:
    """Pydantic's JSON schema with $ref and nullable unions inlined, which small models follow better."""
    full = model.model_json_schema()
    defs = full.pop("$defs", {})

    def simplify(node: Any) -> Any:
        if isinstance(node, list):
            return [simplify(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return simplify(defs[node["$ref"].rsplit("/", 1)[-1]])
        node = {k: simplify(v) for k, v in node.items() if not (k == "title" and isinstance(v, str))}
        if "anyOf" in node:
            node |= next(option for option in node.pop("anyOf") if option.get("type") != "null")
            node.pop("default", None)
        return node

    return simplify(full)


SPECS = [
    {"type": "function", "function": {"name": name, "description": text, "parameters": _schema(model)}}
    for name, (model, _, text) in REGISTRY.items()
]

SECRET = re.compile(r"(sk-|AKIA|gh[pousr]_|Bearer\s+)[\w\-./+=]{8,}", re.IGNORECASE)


def sanitize(raw: str) -> str:
    """Make rejected, untrusted argument text safe to display: printable, no key-like strings, short."""
    return SECRET.sub("[redacted]", "".join(c if c.isprintable() else " " for c in raw))[:300]


@dataclass
class Outcome:
    status: Literal["ok", "rejected", "failed"]
    arguments: dict | str
    result: dict
    elapsed_ms: float


def execute(name: str, raw_arguments: str, conversation_id: str) -> Outcome:
    """Validate a model-emitted call and run it. Never raises: the model and the trace both get the error."""
    start = time.perf_counter()

    def done(status, arguments, result) -> Outcome:
        return Outcome(status, arguments, result, round((time.perf_counter() - start) * 1000, 2))

    if name not in REGISTRY:
        return done("rejected", sanitize(raw_arguments), {"error": f"unknown tool, use one of: {', '.join(REGISTRY)}"})
    model, run, _ = REGISTRY[name]
    try:
        args = model.model_validate_json(raw_arguments or "{}")
    except ValidationError as e:
        problems = [f"{'.'.join(map(str, p['loc'])) or 'arguments'}: {p['msg']}" for p in e.errors()[:5]]
        return done("rejected", sanitize(raw_arguments), {"error": "invalid arguments", "problems": problems})
    shown = args.model_dump(exclude_none=True)
    try:
        with db.session() as con:
            return done("ok", shown, run(args, con, conversation_id))
    except ToolError as e:
        return done("failed", shown, {"error": str(e)})
    except sqlite3.Error:
        return done("failed", shown, {"error": "the recipe database is unavailable"})
