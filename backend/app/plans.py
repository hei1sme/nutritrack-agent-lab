"""Meal-plan previews and the only code path that saves one."""

import json
import sqlite3
import time
import uuid

from . import db

PREVIEW_TTL_SECONDS = 15 * 60


class ApprovalError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


def create_proposal(con: sqlite3.Connection, conversation_id: str, items: list[dict]) -> None:
    con.execute(
        "UPDATE proposals SET status = 'superseded' WHERE conversation_id = ? AND status = 'pending'",
        (conversation_id,),
    )
    con.execute(
        "INSERT INTO proposals VALUES (?, ?, 'pending', ?, ?)",
        (uuid.uuid4().hex, conversation_id, json.dumps(items), time.time() + PREVIEW_TTL_SECONDS),
    )


def pending(conversation_id: str) -> dict | None:
    with db.session() as con:
        row = con.execute(
            "SELECT * FROM proposals WHERE conversation_id = ? AND status = 'pending'", (conversation_id,)
        ).fetchone()
    return row and {"id": row["id"], "items": json.loads(row["items"]), "expires_at": row["expires_at"]}


def approve(proposal_id: str) -> list[dict]:
    """Save a preview exactly once. The status change and the inserts share one transaction."""
    with db.session() as con:
        claimed = con.execute(
            "UPDATE proposals SET status = 'approved' WHERE id = ? AND status = 'pending' AND expires_at > ?",
            (proposal_id, time.time()),
        ).rowcount
        row = con.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        if row is None:
            raise ApprovalError(404, "This preview does not exist.")
        if not claimed:
            reason = {
                "approved": "This plan was already approved. Nothing was saved twice.",
                "superseded": "A newer preview replaced this one. Nothing was saved.",
                "pending": "This preview has expired. Ask for a new one. Nothing was saved.",
            }[row["status"]]
            raise ApprovalError(409, reason)
        con.executemany(
            "INSERT INTO plan_entries (proposal_id, position, day, meal, recipe_id, recipe_name, servings, kcal_per_serving)"
            " VALUES (:proposal_id, :position, :day, :meal, :recipe_id, :recipe_name, :servings, :kcal_per_serving)",
            [{**item, "proposal_id": proposal_id, "position": n} for n, item in enumerate(json.loads(row["items"]))],
        )
    return saved()


def saved() -> list[dict]:
    with db.session() as con:
        return [dict(r) for r in con.execute("SELECT * FROM plan_entries ORDER BY id")]
