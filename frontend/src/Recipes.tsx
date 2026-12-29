import type { RecipeDetails, RecipeSummary, ToolEvent } from "./api";

/** Cards are built from tool results only, never from the model's text. */
export function Recipes({ tools }: { tools: ToolEvent[] }) {
  const search = tools.findLast((t) => t.name === "search_recipes");
  const details = tools
    .filter((t) => t.name === "get_recipe_details")
    .map((t) => t.result as unknown as RecipeDetails);
  const recipes = (search?.result.recipes ?? []) as RecipeSummary[];
  const filters = (search?.arguments ?? {}) as { ingredients?: string[]; under_minutes?: number; at_most_minutes?: number; under_kcal?: number; at_most_kcal?: number };

  return (
    <section aria-labelledby="recipes-title">
      <h2 id="recipes-title">Recipes</h2>
      {!search && <p className="empty">Matches from the recipe search appear here.</p>}
      {search && (
        <ul className="filters" aria-label="Filters applied">
          {filters.ingredients && <li>only {filters.ingredients.join(", ")} and staples</li>}
          {filters.under_minutes && <li>under {filters.under_minutes} min</li>}
          {filters.at_most_minutes && <li>at most {filters.at_most_minutes} min</li>}
          {filters.under_kcal && <li>under {filters.under_kcal} kcal</li>}
          {filters.at_most_kcal && <li>at most {filters.at_most_kcal} kcal</li>}
        </ul>
      )}
      {search && recipes.length === 0 && <p className="empty">No recipe passes every filter.</p>}
      <div className="tickets">
        {recipes.map((r) => {
          const full = details.find((d) => d.recipe_id === r.recipe_id);
          return (
            <article className="ticket" key={r.recipe_id}>
              <h3>{r.name}</h3>
              <dl>
                <div>
                  <dd>{r.minutes}</dd>
                  <dt>min</dt>
                </div>
                <div>
                  <dd>{r.kcal_per_serving}</dd>
                  <dt>kcal / serving</dt>
                </div>
                <div>
                  <dd>{r.protein_g} g</dd>
                  <dt>protein</dt>
                </div>
              </dl>
              <p>{r.ingredients.join(", ")}</p>
              {full && (
                <details>
                  <summary>Quantities, steps and source</summary>
                  <p>
                    {Object.entries({ ...full.ingredients, ...full.staples })
                      .map(([name, quantity]) => `${name}: ${quantity}`)
                      .join(" · ")}
                  </p>
                  <ol>
                    {full.steps.map((s) => (
                      <li key={s}>{s}</li>
                    ))}
                  </ol>
                  <p>
                    {full.provenance.dataset}. {full.provenance.method}
                  </p>
                </details>
              )}
              <footer>
                {r.recipe_id} · synthetic data
              </footer>
            </article>
          );
        })}
      </div>
    </section>
  );
}
