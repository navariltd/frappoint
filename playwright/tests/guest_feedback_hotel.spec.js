// Hotel side of guest feedback: a guest rates their stay from the one-time link, and a manager
// approves the review in the desk. Runs on the sample hotel (Sample Lakeside Hotel).
const { test, expect } = require("../support");
const {
	rate,
	visibleFields,
	openForm,
	submitForm,
	expectLinkExpired,
} = require("../support/feedback");

const FIELDS = [
	"name",
	"reference_doctype",
	"guest_name",
	"source",
	"overall_rating",
	"room_rating",
	"staff_rating",
	"provider_rating",
	"comments",
	"publish_consent",
	"review_status",
	"reviewed_by",
];

test("a guest rates their stay from the link, once, and a manager approves it", async ({
	admin,
	guestPage,
	deskPage,
}) => {
	const fixture = await admin.helper("feedback_stay_fixture");
	const comment = `E2E stay feedback ${Date.now()}`;
	try {
		// The form is about this stay and asks the hotel questions only.
		await openForm(guestPage, fixture.link);
		await expect(guestPage.locator('[data-fieldname="subject"]')).toContainText(
			`Your stay at ${fixture.property_name}`
		);
		const fields = await visibleFields(guestPage);
		expect(fields).toEqual(
			expect.arrayContaining([
				"room_rating",
				"cleanliness_rating",
				"staff_rating",
				"value_rating",
			])
		);
		expect(fields).not.toContain("provider_rating");
		expect(fields).not.toContain("treatment_rating");

		await rate(guestPage, "overall_rating", 4);
		await rate(guestPage, "room_rating", 5);
		await rate(guestPage, "staff_rating", 5);
		await guestPage.locator('[data-fieldname="comments"] textarea').fill(comment);
		await guestPage.getByRole("checkbox", { name: "You may show my review publicly" }).check();
		await submitForm(guestPage);

		// The link works once.
		await expectLinkExpired(guestPage, fixture.link);

		const feedback = await admin.getValue("Guest Feedback", FIELDS, {
			reference_name: fixture.stay,
		});
		expect(feedback).toMatchObject({
			reference_doctype: "Stay Reservation",
			guest_name: fixture.guest_name,
			source: "Email",
			overall_rating: 0.8,
			room_rating: 1,
			staff_rating: 1,
			provider_rating: 0,
			comments: comment,
			publish_consent: 1,
			review_status: "Pending",
		});

		// A manager approves it from the form.
		await deskPage.goto(`/app/guest-feedback/${feedback.name}`);
		await deskPage.getByRole("button", { name: "Approve" }).click();
		await expect
			.poll(
				async () =>
					(
						await admin.getValue("Guest Feedback", ["review_status"], {
							name: feedback.name,
						})
					).review_status
			)
			.toBe("Approved");
	} finally {
		await admin.helper("feedback_cleanup", { references: [fixture.stay] });
	}
});
