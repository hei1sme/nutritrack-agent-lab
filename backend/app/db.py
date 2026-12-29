"""SQLite storage. Run `python -m app.db --reset` to recreate and reseed it."""

import json
import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
SEED = json.loads((BACKEND / "app" / "seed.json").read_text(encoding="utf-8"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS recipes (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, minutes INTEGER NOT NULL, servings INTEGER NOT NULL,
  kcal INTEGER NOT NULL, protein_g INTEGER NOT NULL, carbs_g INTEGER NOT NULL, fat_g INTEGER NOT NULL,
  steps TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recipe_ingredients (
  recipe_id TEXT NOT NULL REFERENCES recipes(id), name TEXT NOT NULL, quantity TEXT NOT NULL,
  staple INTEGER NOT NULL, PRIMARY KEY (recipe_id, name));
CREATE TABLE IF NOT EXISTS pantry (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY, mode TEXT NOT NULL, messages TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS proposals (
  id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'superseded')),
  items TEXT NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS plan_entries (
  id INTEGER PRIMARY KEY, proposal_id TEXT NOT NULL REFERENCES proposals(id), position INTEGER NOT NULL,
  day INTEGER NOT NULL, meal TEXT NOT NULL, recipe_id TEXT NOT NULL, recipe_name TEXT NOT NULL,
  servings INTEGER NOT NULL, kcal_per_serving INTEGER NOT NULL, UNIQUE (proposal_id, position));
"""


def path() -> Path:
    return Path(os.environ.get("NUTRITRACK_DB") or BACKEND / "data" / "nutritrack.db")


@contextmanager
def session() -> Iterator[sqlite3.Connection]:
    """One short-lived connection holding one transaction: commit on success, roll back on error."""
    db = sqlite3.connect(path(), timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def init() -> None:
    path().parent.mkdir(parents=True, exist_ok=True)
    with session() as db:
        db.executescript(SCHEMA)
        if db.execute("SELECT 1 FROM recipes").fetchone():
            return
        for r in SEED["recipes"]:
            db.execute(
                "INSERT INTO recipes VALUES (:id,:name,:minutes,:servings,:kcal,:protein_g,:carbs_g,:fat_g,:steps)",
                {**r, "steps": json.dumps(r["steps"])},
            )
            for staple, group in ((0, r["ingredients"]), (1, r["staples"])):
                db.executemany(
                    "INSERT INTO recipe_ingredients VALUES (?,?,?,?)",
                    [(r["id"], name, quantity, staple) for name, quantity in group.items()],
                )
        db.executemany("INSERT INTO pantry VALUES (?)", [(name,) for name in SEED["pantry"]])


def reset() -> None:
    for suffix in ("", "-journal"):
        Path(f"{path()}{suffix}").unlink(missing_ok=True)
    init()


if __name__ == "__main__":
    if "--reset" in sys.argv:
        reset()
    else:
        init()
    print(f"{len(SEED['recipes'])} synthetic recipes ready in {path()}")
