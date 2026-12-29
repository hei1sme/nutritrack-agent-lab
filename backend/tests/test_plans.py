import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import plans, tools


def preview(conversation="c1", recipe="r01"):
    items = [{"recipe_id": recipe, "day": 1, "meal": "dinner", "servings": 2}]
    assert tools.execute("propose_meal_plan", json.dumps({"items": items}), conversation).status == "ok"
    return plans.pending(conversation)["id"]


def refused(proposal_id):
    with pytest.raises(plans.ApprovalError) as e:
        plans.approve(proposal_id)
    return e.value.status_code


def test_nothing_is_saved_until_approval():
    proposal_id = preview()
    assert plans.saved() == []
    assert [e["recipe_id"] for e in plans.approve(proposal_id)] == ["r01"]


def test_repeated_approval_saves_nothing_more():
    proposal_id = preview()
    plans.approve(proposal_id)
    assert refused(proposal_id) == 409
    assert len(plans.saved()) == 1


def test_simultaneous_approvals_save_once():
    proposal_id = preview()

    def attempt(_):
        try:
            plans.approve(proposal_id)
            return 200
        except plans.ApprovalError as e:
            return e.status_code

    with ThreadPoolExecutor(8) as pool:
        assert sorted(pool.map(attempt, range(8))) == [200] + [409] * 7
    assert len(plans.saved()) == 1


def test_superseded_preview_is_stale():
    old, new = preview(), preview(recipe="r02")
    assert refused(old) == 409
    assert [e["recipe_id"] for e in plans.approve(new)] == ["r02"]


def test_another_conversation_does_not_supersede():
    first = preview("c1")
    preview("c2")
    assert len(plans.approve(first)) == 1


def test_expired_preview_is_stale(monkeypatch):
    monkeypatch.setattr(plans, "PREVIEW_TTL_SECONDS", -1)
    assert refused(preview()) == 409
    assert plans.saved() == []


def test_unknown_preview():
    assert refused("nope") == 404
