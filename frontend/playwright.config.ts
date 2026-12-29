import { defineConfig } from "@playwright/test";

const python = "../.venv/bin/python";

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  use: { baseURL: "http://127.0.0.1:8765", trace: "retain-on-failure" },
  webServer: {
    command: `cd ../backend && ${python} -m app.db --reset && ${python} -m uvicorn app.main:app --port 8765`,
    url: "http://127.0.0.1:8765/api/status",
    // Its own database, and no provider: the smoke test must pass without a model.
    env: { NUTRITRACK_DB: "/tmp/nutritrack-e2e.db", LLM_BASE_URL: "", LLM_MODEL: "" },
  },
});
