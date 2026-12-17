// Spa side of guest feedback: a customer rates a completed appointment from the one-time link
// sent after the visit, and from the customer portal; approved reviews show on the portal.
// Runs on the services sample (Frappoint Sample Company).
const { test, expect } = require("../support");
const {
	rate,
	visibleFields,
	openForm,
	submitForm,
	expectLinkExpired,
} = require("../support/feedback");

const SETTINGS = "Service Appointment Settings";
const FIELDS = [
	"name",
	"reference_doctype",
	"service_type",
	"service_provider",
	"source",
	"overall_rating",
	"provider_rating",
	"treatment_rating",
	"room_rating",
	"comments",
	"review_status",
];

test("a customer rates a completed appointment from the link, once", async ({
	admin,
	guestPage,
}) => {
	const fixture = await admin.helper("feedback_appointment_fixture");
	const comment = `E2E spa feedback ${Date.now()}`;
	try {
		// The form is about this appointment and asks the spa questions only.
		await openForm(guestPage, fixture.link);
		await expect(guestPage.locator('[data-fieldname="subject"]')).toContainText(
			`Your ${fixture.service_type} on`
		);
		const fields = await visibleFields(guestPage);
		expect(fields).toEqual(expect.arrayContaining(["provider_rating", "treatment_rating"]));
		expect(fields).not.toContain("room_rating");

		await rate(guestPage, "overall_rating", 5);
		await rate(guestPage, "provider_rating", 5);
		await rate(guestPage, "treatment_rating", 4);
		await guestPage.locator('[data-fieldname="comments"] textarea').fill(comment);
		await submitForm(guestPage);

		await expectLinkExpired(guestPage, fixture.link);

		const feedback = await admin.getValue("Guest Feedback", FIELDS, {
			reference_name: fixture.appointment,
		});
		expect(feedback).toMatchObject({
			reference_doctype: "Service Appointment",
			service_type: fixture.service_type,
			service_provider: fixture.service_provider,
			source: "SMS",
			overall_rating: 1,
			provider_rating: 1,
			treatment_rating: 0.8,
			room_rating: 0,
			comments: comment,
			// Not agreed to publishing, so it stays private.
			review_status: "Private",
		});
	} finally {
		await admin.helper("feedback_cleanup", { appointments: [fixture.appointment] });
	}
});

test("a portal customer rates their appointment, and the approved review shows on the portal", async ({
	admin,
	guestPage,
	loginPage,
}) => {
	const fixture = await admin.helper("feedback_appointment_fixture", { for_portal: 1 });
	const comment = `E2E portal review ${Date.now()}`;
	const reviewer = "E2E Reviewer";
	const shown = await admin.getSingle(SETTINGS, "show_reviews_on_portal");
	try {
		const customer = await loginPage(fixture.user, fixture.password);
		await customer.goto(`/portal/appointments/${fixture.appointment}`);
		const card = customer.locator("section", { hasText: "Rate this visit" });
		await expect(card).toBeVisible();

		await card
			.getByRole("radiogroup", { name: "Overall rating" })
			.getByRole("radio", { name: "4 stars" })
			.click();
		await card
			.getByRole("radiogroup", { name: "Service provider rating" })
			.getByRole("radio", { name: "5 stars" })
			.click();
		await card.locator("textarea").fill(comment);
		await card.getByRole("checkbox").check();
		await card.getByPlaceholder("For example, Jane D.").fill(reviewer);
		await card.getByRole("button", { name: "Send Feedback" }).click();

		const thanks = customer.locator("section", { hasText: "Thank you for your feedback" });
		await expect(thanks).toContainText("Waiting for approval to be published");
		await expect(thanks).toContainText(comment);
		// Rated once: the card stays rated after a reload.
		await customer.reload();
		await expect(
			customer.locator("section", { hasText: "Thank you for your feedback" })
		).toBeVisible();
		await expect(customer.getByText("Rate this visit")).toHaveCount(0);

		const feedback = await admin.getValue(
			"Guest Feedback",
			["name", "source", "review_status"],
			{
				reference_name: fixture.appointment,
			}
		);
		expect(feedback).toMatchObject({ source: "Portal", review_status: "Pending" });

		// Approved and published: the service page lists it for anyone.
		await admin.call(
			"frappoint.frappoint.doctype.guest_feedback.guest_feedback.set_review_status",
			{
				names: [feedback.name],
				status: "Approved",
			}
		);
		await admin.setSingle(SETTINGS, "show_reviews_on_portal", 1);
		await guestPage.goto(`/portal/services/${encodeURIComponent(fixture.service_type)}`);
		const reviews = guestPage.locator("section", {
			has: guestPage.getByRole("heading", { name: "Reviews" }),
		});
		await expect(reviews).toContainText(reviewer);
		await expect(reviews).toContainText(comment);

		// Unpublished again, the block goes away.
		await admin.setSingle(SETTINGS, "show_reviews_on_portal", 0);
		await guestPage.reload();
		await expect(guestPage.getByText(comment)).toHaveCount(0);
	} finally {
		await admin.setSingle(SETTINGS, "show_reviews_on_portal", shown || 0);
		await admin.helper("feedback_cleanup", { appointments: [fixture.appointment] });
	}
});
