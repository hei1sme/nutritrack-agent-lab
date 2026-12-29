import type { PlanItem, Proposal } from "./api";

function Items({ items }: { items: PlanItem[] }) {
  return (
    <ul className="items">
      {items.map((item, i) => (
        <li key={i}>
          <span>
            Day {item.day}, {item.meal}
          </span>
          <strong>{item.recipe_name}</strong>
          <span>
            {item.servings} {item.servings === 1 ? "serving" : "servings"}, {item.kcal_per_serving} kcal each
          </span>
        </li>
      ))}
    </ul>
  );
}

interface PreviewProps {
  proposal: Proposal | undefined;
  approval: { ok: boolean; message: string } | null;
  busy: boolean;
  onApprove: (id: string) => void;
}

export function PlanPreview({ proposal, approval, busy, onApprove }: PreviewProps) {
  if (!proposal) return null;
  return (
    <section className="preview" data-saved={approval?.ok ?? false} aria-labelledby="preview-title">
      <h2 id="preview-title">{approval?.ok ? "Meal plan approved" : "Meal plan preview, not saved"}</h2>
      <Items items={proposal.items} />
      {!approval && (
        <button type="button" className="approve" disabled={busy} onClick={() => onApprove(proposal.id)}>
          Approve and save
        </button>
      )}
      <p role="status" className={approval && !approval.ok ? "error" : undefined}>
        {approval?.message}
      </p>
    </section>
  );
}

export function SavedPlan({ items }: { items: PlanItem[] }) {
  return (
    <section aria-labelledby="saved-title" data-testid="saved-plan">
      <h2 id="saved-title">Saved meal plan</h2>
      {items.length ? <Items items={items} /> : <p className="empty">Nothing saved. A plan is stored only after you approve it.</p>}
    </section>
  );
}
