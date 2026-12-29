# NutriTrack Agent Lab

A small recipe agent you can inspect. You say what you have; the model calls a search tool, reads the
returned recipes and explains a recommendation. Every tool call is visible, and nothing is saved until
you click Approve.

This is an independent follow-on demo by Le Nguyen Gia Hung. The original
[NutriTrack](https://heiisme.me/projects/nutritrack-ai-workflows) was a team on-the-job training project,
where I worked on the recipe and coaching workflows with Amazon Bedrock and Lambda. This repository shares
no code or data with it. All recipes, nutrition figures and pantry contents here are synthetic and not
suitable for dietary advice.

![A live run: chat, recipe cards and the expanded tool trace](docs/screenshots/live-search.png)

## Run it

Needs Python 3.12 and Node 22, on Linux, macOS or WSL. No API key is needed for replay mode.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements.lock
(cd frontend && npm ci && npm run build)

cd backend
../.venv/bin/python -m app.db --reset                       # create and seed the database
../.venv/bin/python -m uvicorn app.main:app --port 8010     # open http://localhost:8010
```

`--reset` also deletes any saved meal plans. For frontend work, keep the backend running and use
`npm run dev` in `frontend/`.

### Live mode

Copy `.env.example` to `.env`, set `LLM_BASE_URL` and `LLM_MODEL`, then restart the backend. The key stays
on the server. The adapter uses the OpenAI Chat Completions tool-calling API. It has been tested with one
setup: `google/gemma-4-e4b` in LM Studio with an 8192-token context. Other servers and models may need
prompt changes.

If the backend runs in WSL and LM Studio runs on Windows, WSL cannot reach Windows' `127.0.0.1` with the
default NAT networking. Bind LM Studio to the WSL adapter (`ip route show default` prints its address),
then use that address in `LLM_BASE_URL`:

```bash
lms load google/gemma-4-e4b -c 8192
lms server start --bind <address>
```

## How it works

```mermaid
flowchart LR
  UI[React screen] -- message --> Loop[Agent loop]
  Loop -- messages + tool schemas --> P{Provider}
  P -- live --> M[Model API]
  P -- replay --> R[Recorded model turns]
  P -- native tool call --> Loop
  Loop -- validated arguments --> T[Tool registry]
  T -- fixed SQL --> DB[(SQLite)]
  T -- result --> Loop
  Loop -- trace events, reply --> UI
  UI -- Approve click --> A[Approval endpoint]
  A -- saves once --> DB
```

| Part | File |
|---|---|
| Tool schemas, validation, SQL filters | [`backend/app/tools.py`](backend/app/tools.py) |
| Tool-call loop and limits | [`backend/app/agent.py`](backend/app/agent.py) |
| Live and replay providers | [`backend/app/provider.py`](backend/app/provider.py) |
| Previews and approval | [`backend/app/plans.py`](backend/app/plans.py) |

- **Filters are SQL, not model judgement.** A recipe matches only if every non-staple ingredient is one you
  listed and it is within each limit. `under_*` and `at_most_*` are separate parameters.
- **The model cannot save.** No registered tool writes to the meal plan. `propose_meal_plan` stores a preview;
  only the approval endpoint saves it. Repeated, replaced and expired (15 minutes) previews get HTTP 409.
- **The loop is bounded** to 6 tool calls per message. Invalid arguments go back to the model as an error and
  show as `rejected` in the trace.
- **Cards come from tool results**, never from the model's text. Numbers of 10 or more and recipe ids in a
  reply that match no tool result are flagged under the message. This does not catch every wrong sentence.
- **Replay** plays back model turns recorded from a real run. Validation, tools, database and approval still
  run. If the tool results differ from the recording, replay stops with an error.

## Two-minute demo

1. Start in **Replay** (amber banner). Click **Find a meal, then plan it**. Two cards appear.
2. Open `search_recipes` in the trace: the call id, the validated arguments and the returned data. The seed
   data also has a 20-minute and a 500 kcal egg-and-tomato recipe. Neither appears, because the request said
   "less than" and "under".
3. Click **Make it under 200 kcal instead**. The second search keeps the ingredients and the time limit.
4. Click **Plan that for dinner today**. The preview says "not saved" and Saved meal plan is empty.
5. Click **Approve and save**. The entry appears once.
6. **Start over**, then try **Nothing matches** and **Too vague to search**.
7. If a model is configured, switch to **Live** (green banner) and type your own request.

## Checks

```bash
cd backend
../.venv/bin/python -m ruff check .
../.venv/bin/python -m pytest                 # unit tests, and the loop against a stub model server
../.venv/bin/python -m evals.run              # deterministic suite, no model
../.venv/bin/python -m evals.run --live       # configured model, 3 trials per case
../.venv/bin/python -m app.record             # re-record the replays from the live model

cd ../frontend
npx playwright install chromium-headless-shell   # once
npm run e2e                                       # type check, build, browser smoke test
```

### Results

Run on 2026-12-29 in Ubuntu 24.04 (WSL).

**Without a model:** 96 of 96 pytest tests, 10 of 10 deterministic evaluation cases, 1 of 1 browser test. These
show that the application behaves, not that a model does.

**With a live model** (`google/gemma-4-e4b` in LM Studio, temperature 0, 3 trials per case): 54 of 60 trials.

| Live group | Passed | Notes |
|---|---|---|
| Core behaviour, 7 cases | 21/21 | Same prompts as the recordings |
| Other wordings, 9 cases | 21/27 | Used while improving the prompt and schemas |
| Held-out wordings, 4 cases | 12/12 | Nothing was changed in response to these |

Two wording cases failed all three trials: "16 minutes or less" was searched as under 16, and one follow-up
dropped the earlier calorie limit. A single-trial run just before, with the same prompt and schemas, scored
17 of 20 and also failed one held-out case ("below 300 kcal and under 15 minutes"), so results vary slightly
between runs even at temperature 0. Full reports are in [`docs/evidence`](docs/evidence).

## Limits

- One local user and no login. Do not expose it to a network as it is.
- 24 synthetic recipes, English names, and simple plural matching for ingredients.
- Live behaviour was measured on one small local model only.
