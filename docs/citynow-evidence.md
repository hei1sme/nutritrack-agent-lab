# Evidence note for Citynow

The role asks for a working AI agent or LLM app with tool calling. This page shows where that happens here.

| Question | Where to look |
|---|---|
| Where does the model emit the tool call? | `LiveProvider.complete` in [`provider.py`](../backend/app/provider.py) sends the four tool schemas to the Chat Completions API and reads `message.tool_calls`. No text is parsed to find a call. |
| Where does the backend execute it? | `run_turn` in [`agent.py`](../backend/app/agent.py) passes each call to `execute` in [`tools.py`](../backend/app/tools.py), which validates the arguments with Pydantic and runs the registered function. |
| How does the result reach the model? | `run_turn` appends it as a `tool` message with the same call id, then asks the model again. `test_tool_result_goes_back_to_the_model` in [`test_loop.py`](../backend/tests/test_loop.py) checks that second request. |
| Where can a user inspect it? | The Tool trace column: call id, arguments, status, elapsed time and returned data. |
| What stops an unapproved write? | No tool saves a plan. Only `approve` in [`plans.py`](../backend/app/plans.py) does, once per preview, in one transaction. |

## Artifacts from real runs

- [Raw event stream of a live run](evidence/live-trace.ndjson)
- [Live search with the trace open](screenshots/live-search.png) and [after approval](screenshots/live-approved.png)
- [Replay with an unsaved preview](screenshots/replay-preview.png)
- [Provider failure as the user sees it](screenshots/provider-failure.png)
- Evaluation reports: [deterministic](evidence/eval-deterministic.json) and [live](evidence/eval-live.json)

Live mode ran `google/gemma-4-e4b` locally in LM Studio. No hosted model was tested.

## What the evaluation changed

- One parameter for both "under 20" and "20 or less" made the model search with the wrong limit. Asking it to
  add one in the second case made it add one everywhere. Separate `under_*` and `at_most_*` parameters fixed
  most of these cases.
- Given the whole pantry list, the model said the user had spinach when they did not. `check_pantry` now accepts
  a recipe id, and the backend works out what is missing.
