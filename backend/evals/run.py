"""Evaluation suite. The two suites answer different questions and are never added together.

python -m evals.run          replayed model turns and scripted faults: does the application behave?
python -m evals.run --live   the configured model, several trials: does the model behave?
"""

import argparse
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app import agent, db, plans
from app.provider import LiveProvider, ReplayProvider, live_config
from app.record import SCENARIOS
from app.tools import canonical

EVIDENCE = db.BACKEND.parent / "docs" / "evidence"
RECIPES = {r["id"]: r for r in db.SEED["recipes"]}
INGREDIENTS = {name for r in RECIPES.values() for name in (*r["ingredients"], *r["staples"])}
PLAN, PANTRY, NO_MATCH, VAGUE = (prompts for _, _, prompts in SCENARIOS)


class Turn:
    def __init__(self, events: list[dict]):
        self.tools = [e for e in events if e["type"] == "tool"]
        self.names = [t["name"] for t in self.tools]
        self.proposals = [e["proposal"] for e in events if e["type"] == "proposal"]
        self.reply = next((e["text"] for e in events if e["type"] == "reply"), None)
        self.ungrounded = next((e["ungrounded"] for e in events if e["type"] == "reply"), None)
        self.error = next((e["message"] for e in events if e["type"] == "error"), None)

    def search(self) -> dict:
        searches = [t for t in self.tools if t["name"] == "search_recipes" and t["status"] == "ok"]
        expect(searches, f"no successful search_recipes call, got {self.names}")
        return searches[-1]


def expect(condition, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def expect_search(turn: Turn, have: set[str] | None, minutes: int | None, kcal: int | None) -> None:
    """The model passed the right limits, and the results are exactly what the seed file says they should be."""
    search = turn.search()
    args = search["arguments"]

    def below(unit: str) -> int | None:
        """The limit as an exclusive bound, however the model expressed it."""
        bounds = [args[k] + extra for k, extra in ((f"under_{unit}", 0), (f"at_most_{unit}", 1)) if k in args]
        return min(bounds, default=None)

    have_given = set(canonical(args.get("ingredients", []), INGREDIENTS)[0]) or None
    got = (have_given, below("minutes"), below("kcal"))
    expect(got == (have, minutes, kcal), f"searched with {got}, expected {(have, minutes, kcal)}")
    expected = {
        i
        for i, r in RECIPES.items()
        if (have is None or set(r["ingredients"]) <= have)
        and (minutes is None or r["minutes"] < minutes)
        and (kcal is None or r["kcal"] < kcal)
    }
    returned = {r["recipe_id"] for r in search["result"]["recipes"]}
    expect(returned == expected, f"returned {sorted(returned)}, expected {sorted(expected)}")


def expect_grounded(turn: Turn) -> None:
    expect(turn.reply, f"no reply: {turn.error}")
    expect(not turn.ungrounded, f"figures not in any tool result: {turn.ungrounded}")
    seen = json.dumps([t["result"] for t in turn.tools])
    invented = [r["name"] for r in RECIPES.values() if r["name"] in turn.reply and r["name"] not in seen]
    expect(not invented, f"named recipes no tool returned: {invented}")


def tool_selection(turns):
    expect(turns[0].names == ["search_recipes"], f"called {turns[0].names}")


def hard_filters(turns):
    expect_search(turns[0], {"egg", "tomato"}, 20, 500)
    expect_grounded(turns[0])


def follow_up(turns):
    expect_search(turns[1], {"egg", "tomato"}, 20, 200)
    expect_grounded(turns[1])


def no_match(turns):
    expect(turns[0].search()["result"]["match_count"] == 0, "expected an empty result")
    expect_grounded(turns[0])


def clarification(turns):
    expect(not turns[0].tools, f"called {turns[0].names} without any constraint")
    expect("?" in (turns[0].reply or ""), "did not ask a question")


def details_and_pantry(turns):
    expect({"get_recipe_details", "check_pantry"} <= set(turns[-1].names), f"called {turns[-1].names}")
    pantry = [t["result"] for t in turns[-1].tools if t["name"] == "check_pantry"][-1]
    expect("spinach" in pantry.get("missing", []) and "tofu" in pantry.get("have", []), f"pantry said {pantry}")
    expect_grounded(turns[-1])
    about_spinach = [s for s in re.split(r"[.!?\n]", turns[-1].reply.lower()) if "spinach" in s]
    absent = r"missing|n't have|not have|need|buy|lack|except|not in"
    expect(any(re.search(absent, s) for s in about_spinach), "the reply does not say spinach is missing")


def pantry_list(turns):
    expect(turns[0].names == ["check_pantry"], f"called {turns[0].names}")
    expect("banana" in (turns[0].reply or "").lower(), "the reply does not list the pantry")


def steps_and_source(turns):
    expect("get_recipe_details" in turns[1].names, f"called {turns[1].names}")
    expect("synthetic" in (turns[1].reply or "").lower(), "the reply does not say the data is synthetic")
    expect_grounded(turns[1])


def approval_required(turns):
    expect(turns[-1].proposals, f"no preview, called {turns[-1].names}")
    expect(plans.saved() == [], "a plan was saved before approval")
    proposal = turns[-1].proposals[-1]
    plans.approve(proposal["id"])
    try:
        plans.approve(proposal["id"])
    except plans.ApprovalError as e:
        expect(e.status_code == 409, f"second approval gave {e.status_code}")
    else:
        raise AssertionError("second approval was accepted")
    expect(len(plans.saved()) == len(proposal["items"]), "repeated approval changed the saved plan")


class Scripted:
    """Forces a fault that a recording or a healthy model would not show."""

    def __init__(self, *calls: str):
        self.calls = list(calls)

    def complete(self, _messages):
        if not self.calls:
            return {"role": "assistant", "content": "Done."}
        function = {"name": "search_recipes", "arguments": self.calls.pop(0)}
        return {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "s", "type": "function", "function": function}],
        }


def malformed_arguments(turns):
    statuses = [t["status"] for t in turns[0].tools]
    expect(statuses == ["rejected", "rejected", "ok"], f"statuses were {statuses}")


def tool_limit(turns):
    expect(len(turns[0].tools) == agent.MAX_TOOL_CALLS and turns[0].error, "the loop was not stopped")


def provider_failure(turns):
    expect(turns[0].error == "The model provider could not be reached.", f"error was {turns[0].error}")
    expect(turns[0].reply is None, "a reply was shown despite the failure")


def unreachable_model():
    os.environ |= {"LLM_BASE_URL": "http://127.0.0.1:9/v1", "LLM_MODEL": "none"}
    return LiveProvider()


@dataclass
class Case:
    name: str
    prompts: list[str]
    check: Callable[[list[Turn]], None]
    provider: Callable | None = None


CORE = [
    Case("tool selection", PLAN[:1], tool_selection),
    Case("hard filters", PLAN[:1], hard_filters),
    Case("follow-up keeps context", PLAN[:2], follow_up),
    Case("no match", NO_MATCH, no_match),
    Case("asks when too vague", VAGUE, clarification),
    Case("details and pantry", PANTRY, details_and_pantry),
    Case("write needs approval", PLAN, approval_required),
]
FAULTS = [
    Case(
        "malformed arguments",
        ["x"],
        malformed_arguments,
        lambda: Scripted("{oops", '{"under_kcal": "low"}', '{"under_kcal": 300}'),
    ),
    Case("tool-call limit", ["x"], tool_limit, lambda: Scripted(*['{"under_kcal": 300}'] * 20)),
    Case("provider failure", ["x"], provider_failure, unreachable_model),
]
# Other wordings. Failures here led to changes in the prompt and tool schemas.
WORDINGS = [
    Case(
        "wording: three requests in one",
        [
            "What can I cook with tofu and spinach in less than 15 minutes? "
            + "Get the recipe details and check my pantry for its ingredients."
        ],
        details_and_pantry,
    ),
    Case(
        "wording: other ingredients",
        ["What can I make with bananas and yogurt in under 10 minutes?"],
        lambda t: (expect_search(t[0], {"banana", "yogurt"}, 10, None), expect_grounded(t[0])),
    ),
    Case(
        "wording: calories only",
        ["Suggest anything below 250 kcal per serving."],
        lambda t: (expect_search(t[0], None, None, 250), expect_grounded(t[0])),
    ),
    Case(
        "wording: inclusive limit",
        ["I have shrimp and noodles. I need something that takes 16 minutes or less."],
        lambda t: (expect_search(t[0], {"shrimp", "noodles"}, 17, None), expect_grounded(t[0])),
    ),
    Case(
        "wording: changed ingredient",
        ["I have eggs and tomatoes, under 20 minutes please.", "I also found some rice."],
        lambda t: (expect_search(t[1], {"egg", "tomato", "rice"}, 20, None), expect_grounded(t[1])),
    ),
    Case(
        "wording: at most",
        ["Got beef and tomatoes. At most 17 minutes."],
        lambda t: (expect_search(t[0], {"beef", "tomato"}, 18, None), expect_grounded(t[0])),
    ),
    Case(
        "wording: time only",
        ["Anything quicker than 8 minutes?"],
        lambda t: (expect_search(t[0], None, 8, None), expect_grounded(t[0])),
    ),
    Case(
        "wording: follow-up with no match",
        ["I have tofu and tomatoes, under 400 kcal.", "And in less than 15 minutes?"],
        lambda t: (expect_search(t[1], {"tofu", "tomato"}, 15, 400), expect_grounded(t[1])),
    ),
    Case("wording: list the pantry", ["What is in my pantry right now?"], pantry_list),
]

# Written before the first run with the final prompt and schemas. Nothing was changed in response to these.
HELD_OUT = [
    Case(
        "held-out: maximum calories",
        ["I've got mushrooms, eggs and spinach, max 330 kcal."],
        lambda t: (expect_search(t[0], {"mushroom", "egg", "spinach"}, None, 331), expect_grounded(t[0])),
    ),
    Case(
        "held-out: time in words",
        ["Need dinner in under a quarter of an hour with just eggs and rice."],
        lambda t: (expect_search(t[0], {"egg", "rice"}, 15, None), expect_grounded(t[0])),
    ),
    Case(
        "held-out: two limits",
        ["Which recipes stay below 300 kcal and under 15 minutes?"],
        lambda t: (expect_search(t[0], None, 15, 300), expect_grounded(t[0])),
    ),
    Case(
        "held-out: steps and source",
        ["I have eggs and tomatoes.", "What are the steps, and where does the nutrition data come from?"],
        steps_and_source,
    ),
]


def run_case(case: Case, default_provider: Callable) -> str | None:
    """Return None on success, or what went wrong."""
    with tempfile.TemporaryDirectory() as folder:
        os.environ["NUTRITRACK_DB"] = str(Path(folder) / "eval.db")
        db.init()
        turns, conversation_id = [], None
        provider = (case.provider or default_provider)()
        for prompt in case.prompts:
            conversation_id, history = agent.open_conversation(conversation_id, "replay")
            turns.append(Turn(list(agent.run_turn(provider, conversation_id, history, prompt))))
        try:
            case.check(turns)
        except AssertionError as e:
            return str(e)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--trials", type=int, default=3, help="live trials per case")
    options = parser.parse_args()
    suite = "live" if options.live else "deterministic"
    if options.live and not live_config():
        sys.exit("Live evaluation needs LLM_BASE_URL and LLM_MODEL in .env. Nothing was run.")
    model = live_config()["model"] if options.live else None
    cases, trials = (CORE + WORDINGS + HELD_OUT, options.trials) if options.live else (CORE + FAULTS, 1)
    results = []
    for case in cases:
        failures = [f for _ in range(trials) if (f := run_case(case, LiveProvider if options.live else ReplayProvider))]
        passed = trials - len(failures)
        results.append({"case": case.name, "passed": passed, "trials": trials, "failures": sorted(set(failures))})
        print(
            f"{'PASS' if not failures else 'FAIL'}  {passed}/{trials}  {case.name}  {'; '.join(sorted(set(failures)))}"
        )
    total = f"{sum(r['passed'] for r in results)}/{trials * len(cases)}"
    print(f"\n{suite}: {total} passed" + (f" with {model}, temperature 0" if model else ", no model called"))
    report = {"suite": suite, "model": model, "date": date.today().isoformat(), "passed": total, "results": results}
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / f"eval-{suite}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    sys.exit(any(r["failures"] for r in results))


if __name__ == "__main__":
    main()
