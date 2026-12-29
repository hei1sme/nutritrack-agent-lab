import { useEffect, useRef } from "react";
import type { Turn } from "./App";
import type { Mode, ToolEvent } from "./api";

export function Trace({ turns, mode, limit }: { turns: Turn[]; mode: Mode; limit: number }) {
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [turns]);
  return (
    <section className="trace" aria-labelledby="trace-title">
      <h2 id="trace-title">Tool trace</h2>
      {turns.length === 0 && (
        <p className="empty">Every tool call shows up here with its arguments, status, time and result. Limit: {limit} per message.</p>
      )}
      <div className="turns" ref={list}>
        {turns.map((turn, i) => (
          <div key={i}>
            <h3>{turn.prompt}</h3>
            <ol>
              {turn.events.map((e, n) => {
                if (e.type === "tool") return <ToolCall key={n} call={e} mode={mode} />;
                if (e.type === "error") return <li key={n} className="turn failed">{e.message}</li>;
                if (e.type !== "model") return null;
                return (
                  <li key={n} className="turn">
                    <span>{e.emitted.length ? `Model asked for ${e.emitted.join(", ")}` : "Model wrote the reply"}</span>
                    <span>{mode === "live" ? `${(e.elapsed_ms / 1000).toFixed(1)} s` : "recorded"}</span>
                  </li>
                );
              })}
            </ol>
          </div>
        ))}
      </div>
    </section>
  );
}

function ToolCall({ call, mode }: { call: ToolEvent; mode: Mode }) {
  return (
    <li>
      <details className="call" data-status={call.status}>
        <summary>
          <code>{call.name}</code>
          <span className="status">{call.status}</span>
          <span>{call.elapsed_ms} ms</span>
        </summary>
        <h4>1. {mode === "live" ? "Model emitted a native tool call" : "Recorded native tool call"}</h4>
        <code className="id">{call.call_id}</code>
        <h4>2. Backend {call.status === "rejected" ? "rejected" : "validated"} the arguments</h4>
        <pre tabIndex={0}>{typeof call.arguments === "string" ? call.arguments : JSON.stringify(call.arguments, null, 2)}</pre>
        <h4>3. Returned to the model after {call.elapsed_ms} ms</h4>
        <pre tabIndex={0}>{JSON.stringify(call.result, null, 2)}</pre>
      </details>
    </li>
  );
}
