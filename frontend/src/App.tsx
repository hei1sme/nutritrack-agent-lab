import { type FormEvent, useEffect, useRef, useState } from "react";
import { type AgentEvent, approve, chat, getPlan, getStatus, type Mode, type PlanItem, type Status, type ToolEvent } from "./api";
import { PlanPreview, SavedPlan } from "./Plan";
import { Recipes } from "./Recipes";
import { Trace } from "./Trace";

export interface Turn {
  prompt: string;
  events: AgentEvent[];
  done: boolean;
}

const LIVE_EXAMPLES = [
  "I have eggs and tomatoes. Find a meal under 500 kcal that takes less than 20 minutes.",
  "What do I have in my pantry?",
];

export function App() {
  const [status, setStatus] = useState<Status | null>(null);
  const [loadError, setLoadError] = useState("");
  const [mode, setMode] = useState<Mode>("replay");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [saved, setSaved] = useState<PlanItem[]>([]);
  const [approval, setApproval] = useState<{ id: string; ok: boolean; message: string } | null>(null);
  const [approving, setApproving] = useState(false);
  const conversation = useRef<string | null>(null);
  const log = useRef<HTMLDivElement>(null);

  useEffect(() => {
    Promise.all([getStatus(), getPlan()]).then(
      ([s, p]) => {
        setStatus(s);
        setSaved(p);
      },
      (e: Error) => setLoadError(e.message),
    );
  }, []);

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [turns]);

  const busy = turns.some((t) => !t.done);
  const events = turns.flatMap((t) => t.events);
  const tools = events.filter((e): e is ToolEvent => e.type === "tool" && e.status === "ok");
  const proposal = events.findLast((e) => e.type === "proposal")?.proposal;

  function restart(next: Mode) {
    conversation.current = null;
    setMode(next);
    setTurns([]);
    setApproval(null);
  }

  async function send(prompt: string) {
    const update = (change: (turn: Turn) => Turn) => setTurns((all) => [...all.slice(0, -1), change(all.at(-1)!)]);
    setTurns((all) => [...all, { prompt, events: [], done: false }]);
    try {
      let finished = false;
      for await (const event of chat(mode, prompt, conversation.current)) {
        if (event.type === "start") conversation.current = event.conversation_id;
        finished = event.type === "reply" || event.type === "error";
        update((t) => ({ ...t, events: [...t.events, event] }));
      }
      if (!finished) throw new Error("The connection closed before the reply was complete.");
    } catch (e) {
      update((t) => ({ ...t, events: [...t.events, { type: "error", message: (e as Error).message }] }));
    }
    update((t) => ({ ...t, done: true }));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!draft.trim() || busy) return;
    send(draft.trim());
    setDraft("");
  }

  async function onApprove(id: string) {
    setApproving(true);
    try {
      setSaved(await approve(id));
      setApproval({ id, ok: true, message: "Saved to your meal plan." });
    } catch (e) {
      setApproval({ id, ok: false, message: (e as Error).message });
    }
    setApproving(false);
  }

  if (loadError) return <p className="fatal" role="alert">{loadError}</p>;
  if (!status) return <p className="fatal">Loading…</p>;

  const prompts = turns.map((t) => t.prompt);
  const failed = turns.at(-1)?.events.some((e) => e.type === "error") ?? false;
  const replay = turns.length ? status.replays.find((r) => prompts.every((p, i) => r.prompts[i] === p)) : undefined;
  const nextPrompt = failed ? undefined : replay?.prompts[turns.length];
  const recorded = status.replays[0]?.recorded;

  return (
    <div className="app" data-mode={mode}>
      <header>
        <h1>
          NutriTrack <span>Agent Lab</span>
        </h1>
        <fieldset className="modes" disabled={busy}>
          <legend>Model</legend>
          <label>
            <input type="radio" name="mode" checked={mode === "replay"} onChange={() => restart("replay")} />
            Replay
          </label>
          <label title={status.live_model ? undefined : "Set LLM_BASE_URL and LLM_MODEL in .env"}>
            <input
              type="radio"
              name="mode"
              checked={mode === "live"}
              disabled={!status.live_model}
              onChange={() => restart("live")}
            />
            {status.live_model ? "Live" : "Live (not configured)"}
          </label>
        </fieldset>
      </header>
      <p className="banner" data-testid="mode-banner">
        {mode === "live" ? (
          <>
            <strong>LIVE MODEL</strong> {status.live_model} decides each tool call now.
          </>
        ) : (
          <>
            <strong>REPLAY</strong> Model turns were recorded from {recorded?.model} on {recorded?.date}. The tools run for real.
          </>
        )}
      </p>

      <main>
        <section className="chat" aria-labelledby="chat-title">
          <div className="bar">
            <h2 id="chat-title">Chat</h2>
            {turns.length > 0 && (
              <button type="button" className="quiet" disabled={busy} onClick={() => restart(mode)}>
                Start over
              </button>
            )}
          </div>
          <div className="log" ref={log} role="log" aria-label="Conversation" tabIndex={0}>
            {turns.length === 0 && (
              <p className="hint">
                {mode === "live"
                  ? "Say what you have, how long you have and any calorie limit."
                  : "Pick a recorded conversation. Each prompt runs the real tools against the local database."}
              </p>
            )}
            {turns.map((turn, i) => (
              <Exchange key={i} turn={turn} />
            ))}
          </div>
          <div className="composer">
            {mode === "live" ? (
              <>
                {turns.length === 0 && LIVE_EXAMPLES.map((p) => <Prompt key={p} text={p} busy={busy} onSend={send} />)}
                <form onSubmit={submit}>
                  <label htmlFor="message">Message</label>
                  <textarea
                    id="message"
                    rows={3}
                    maxLength={500}
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
                    }}
                  />
                  <button type="submit" disabled={busy || !draft.trim()}>
                    {busy ? "Working…" : "Send"}
                  </button>
                </form>
              </>
            ) : turns.length === 0 ? (
              status.replays.map((r) => <Prompt key={r.id} label={r.title} text={r.prompts[0]!} busy={busy} onSend={send} />)
            ) : nextPrompt ? (
              <Prompt label="Next recorded message" text={nextPrompt} busy={busy} onSend={send} />
            ) : (
              !busy && <p className="hint">End of this recording. Start over to pick another.</p>
            )}
          </div>
        </section>

        <section className="board" aria-label="Recipes and plan">
          <Recipes tools={tools} />
          <PlanPreview
            proposal={proposal}
            approval={approval?.id === proposal?.id ? approval : null}
            busy={approving}
            onApprove={onApprove}
          />
          <SavedPlan items={saved} />
        </section>

        <Trace turns={turns} mode={mode} limit={status.max_tool_calls} />
      </main>
    </div>
  );
}

function Prompt(props: { label?: string; text: string; busy: boolean; onSend: (text: string) => void }) {
  return (
    <button type="button" className="prompt" disabled={props.busy} onClick={() => props.onSend(props.text)}>
      {props.label && <small>{props.label}</small>}
      {props.text}
    </button>
  );
}

function Exchange({ turn }: { turn: Turn }) {
  const end = turn.events.find((e) => e.type === "reply" || e.type === "error");
  return (
    <>
      <p className="user">{turn.prompt}</p>
      {!end && <p className="pending">Working…</p>}
      {end?.type === "error" && (
        <p className="error" role="alert">
          {end.message}
        </p>
      )}
      {end?.type === "reply" && (
        <div className="agent">
          <p>{end.text}</p>
          {end.ungrounded.length > 0 && (
            <p className="warn">Not found in any tool result: {end.ungrounded.join(", ")}. Check the trace before relying on it.</p>
          )}
        </div>
      )}
    </>
  );
}
