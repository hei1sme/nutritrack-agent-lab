import { expect, test } from "@playwright/test";

test("find a meal, refine it, preview a plan, and save only on approval", async ({ page, request }) => {
  const problems: string[] = [];
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  page.on("pageerror", (e) => problems.push(e.message));
  const savedPlan = async () => (await request.get("/api/plan")).json();

  await page.goto("/");
  await expect(page.getByTestId("mode-banner")).toContainText("REPLAY");
  await expect(page.getByRole("radio", { name: /Live/ })).toBeDisabled();

  await page.getByRole("button", { name: /I have eggs and tomatoes/ }).click();
  await expect(page.getByRole("article")).toHaveCount(2);
  await expect(page.getByRole("log")).toContainText("I recommend");

  const call = page.locator(".call").first();
  await call.locator("summary").click();
  await expect(call).toContainText("search_recipes");
  await expect(call).toContainText('"ingredients"');
  await expect(call).toContainText('"match_count": 2');

  await page.getByRole("button", { name: /under 200 kcal/ }).click();
  await expect(page.getByRole("article")).toHaveCount(1);
  await page.getByRole("button", { name: /Plan that/ }).click();
  await expect(page.getByRole("heading", { name: "Meal plan preview, not saved" })).toBeVisible();
  await expect(page.getByTestId("saved-plan")).toContainText("Nothing saved");
  expect(await savedPlan()).toEqual([]);

  const approval = page.waitForRequest(/approve$/);
  await page.getByRole("button", { name: "Approve and save" }).click();
  await expect(page.getByTestId("saved-plan")).toContainText("Tomato Egg Drop Soup");
  await expect(page.getByRole("button", { name: "Approve and save" })).toHaveCount(0);
  expect(await savedPlan()).toHaveLength(1);

  expect((await request.post((await approval).url())).status()).toBe(409);
  expect(await savedPlan()).toHaveLength(1);
  expect(problems).toEqual([]);
});
