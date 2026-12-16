// Helpers for the public feedback form (/feedback), a Frappe web form.
const { expect } = require("@playwright/test");

/** Click the nth star (1-5) of a Rating field on the web form. */
async function rate(page, fieldname, stars) {
	await page
		.locator(`[data-fieldname="${fieldname}"] .rating svg`)
		.nth(stars - 1)
		.click();
}

/** The fieldnames of the controls the form shows. */
async function visibleFields(page) {
	return page.$$eval(".frappe-control", (controls) =>
		controls
			.filter((control) => control.offsetParent)
			.map((control) => control.dataset.fieldname)
	);
}

async function openForm(page, link) {
	const response = await page.goto(link);
	expect(response.status()).toBe(200);
	await expect(page.getByText("Rate Your Visit").first()).toBeVisible();
}

async function submitForm(page) {
	await page.getByRole("button", { name: "Send Feedback" }).click();
	await expect(page.getByText("Thank you for your feedback.")).toBeVisible();
}

/** A spent or expired link answers 410 "The link has expired". */
async function expectLinkExpired(page, link) {
	const response = await page.goto(link);
	expect(response.status()).toBe(410);
	await expect(page.getByText(/expired/i).first()).toBeVisible();
}

module.exports = { rate, visibleFields, openForm, submitForm, expectLinkExpired };
