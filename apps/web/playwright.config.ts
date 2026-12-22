import path from "node:path";
import { defineConfig } from "@playwright/test";

// The API gets its own data folder so the smoke test never touches your working database.
// It is seeded with the sample data on first start (see the API lifespan hook).
const E2E_DATA = path.resolve(__dirname, ".e2e-data");

// The web app runs on its own port (3100) so the production build's long-cached files never land in the
// browser cache for localhost:3000, where you run the dev app.
const WEB = "http://localhost:3100";

// Smoke test of the demo path. Run `pnpm build` first. The LLM is faked with NOONGUARD_FAKE_LLM=1.
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  use: { baseURL: WEB, trace: "retain-on-failure" },
  reporter: [["list"], ["html", { open: "never" }]],
  webServer: [
    {
      command: "uv run uvicorn app.main:app --port 8000",
      cwd: "../../services/api",
      url: "http://localhost:8000/api/health",
      env: {
        NOONGUARD_FAKE_LLM: "1", NOONGUARD_DATA_DIR: E2E_DATA, NOONGUARD_DB: path.join(E2E_DATA, "e2e.duckdb"),
        NOONGUARD_CORS_ORIGINS: WEB,
      },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    { command: "pnpm start -p 3100", url: WEB, reuseExistingServer: false, timeout: 120_000 },
  ],
});
