// UI tests: `bench --site <site> run-ui-tests frappoint --headless`.
// bench passes BASE_URL and ADMIN_PASSWORD, and resolves @playwright/test from frappe's node_modules.
const os = require("os");
const path = require("path");
const { defineConfig } = require("@playwright/test");

const ci = Boolean(process.env.CI);

module.exports = defineConfig({
	testDir: "./playwright/tests",
	// The tests share the site's sample data, so they run one at a time.
	fullyParallel: false,
	workers: 1,
	forbidOnly: ci,
	retries: ci ? 1 : 0,
	timeout: 120000,
	expect: { timeout: 20000 },
	// Keep traces and screenshots out of the repository.
	outputDir: path.join(os.tmpdir(), "frappoint-playwright"),
	reporter: ci ? [["list"], ["github"]] : [["list"]],
	use: {
		baseURL: process.env.BASE_URL || "http://localhost:8000",
		viewport: { width: 1400, height: 960 },
		actionTimeout: 20000,
		navigationTimeout: 30000,
		trace: "on-first-retry",
		screenshot: "only-on-failure",
	},
});
