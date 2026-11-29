import { defineConfig, devices } from "@playwright/test";

// End-to-end test against the real static build, with the backend MOCKED via page.route.
// The build points at a fake API host so a real backend can never be hit by accident.
const PORT = 3210;
export const MOCK_API = "http://api.test";

export default defineConfig({
  testDir: "tests/e2e",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  use: { baseURL: `http://localhost:${PORT}`, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
  webServer: {
    command: `NEXT_PUBLIC_API_URL=${MOCK_API} npm run build && npx serve out -l ${PORT} --no-clipboard`,
    url: `http://localhost:${PORT}`,
    reuseExistingServer: false,
    timeout: 180_000,
  },
});
