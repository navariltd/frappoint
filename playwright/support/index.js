// Shared fixtures for Frappoint's UI tests.
//
// - `admin`: an API client logged in as a System Manager: FRAPPOINT_E2E_USER and
//   FRAPPOINT_E2E_PASSWORD, or Administrator with ADMIN_PASSWORD (which bench passes from the
//   site config).
// - `deskPage`: a browser page logged in as that user, for the desk.
// - `guestPage`: a browser page that isn't logged in, as a guest opening a feedback link.
// - `loginPage(user, password)`: a browser page logged in as another user, such as a portal customer.
const { test: base, expect } = require("@playwright/test");

const ADMIN_USER = process.env.FRAPPOINT_E2E_USER || "Administrator";
const ADMIN_PASSWORD = process.env.FRAPPOINT_E2E_PASSWORD || process.env.ADMIN_PASSWORD || "admin";
const HELPERS = "frappoint.tests.ui_test_helpers";

async function login(request, usr, pwd) {
	const res = await request.post("/api/method/login", { data: { usr, pwd } });
	expect(res.status(), `log in as ${usr}: ${await res.text()}`).toBe(200);
}

class Api {
	constructor(request) {
		this.request = request;
	}

	async call(method, args = {}) {
		const res = await this.request.post(`/api/method/${method}`, { data: args });
		expect(res.status(), `${method}: ${await res.text()}`).toBe(200);
		return (await res.json()).message;
	}

	helper(name, args = {}) {
		return this.call(`${HELPERS}.${name}`, args);
	}

	async getValue(doctype, fieldname, filters) {
		const value = await this.call("frappe.client.get_value", { doctype, fieldname, filters });
		return value || {};
	}

	getSingle(doctype, field) {
		return this.call("frappe.client.get_single_value", { doctype, field });
	}

	setSingle(doctype, fieldname, value) {
		return this.call("frappe.client.set_value", { doctype, name: doctype, fieldname, value });
	}
}

const test = base.extend({
	admin: async ({ playwright, baseURL }, use) => {
		const request = await playwright.request.newContext({ baseURL });
		await login(request, ADMIN_USER, ADMIN_PASSWORD);
		await use(new Api(request));
		await request.dispose();
	},

	deskPage: async ({ browser, baseURL }, use) => {
		const context = await browser.newContext({ baseURL });
		await login(context.request, ADMIN_USER, ADMIN_PASSWORD);
		await use(await context.newPage());
		await context.close();
	},

	guestPage: async ({ browser, baseURL }, use) => {
		const context = await browser.newContext({
			baseURL,
			storageState: { cookies: [], origins: [] },
		});
		await use(await context.newPage());
		await context.close();
	},

	loginPage: async ({ browser, baseURL }, use) => {
		const contexts = [];
		await use(async (user, password) => {
			const context = await browser.newContext({ baseURL });
			contexts.push(context);
			await login(context.request, user, password);
			return context.newPage();
		});
		await Promise.all(contexts.map((context) => context.close()));
	},
});

module.exports = { test, expect };
