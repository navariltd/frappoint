// Sample data buttons for Booking Desk Settings and Hospitality Settings
// (frappoint/sample_data). Each form calls frappoint.sample_data.setup(frm, scope).

frappe.provide("frappoint.sample_data");

frappoint.sample_data.METHOD = "frappoint.sample_data.api";

frappoint.sample_data.setup = function (frm, scope) {
	frappe.call(`${frappoint.sample_data.METHOD}.get_status`).then(({ message: state }) => {
		if (!state) return;
		frappoint.sample_data.show(frm, scope, state);
	});
};

frappoint.sample_data.show = function (frm, scope, state) {
	const group = __("Sample Data");
	const running = ["Generating", "Removing"].includes(state.status);
	const describe = {
		"":
			scope === "Hotel and Services"
				? __(
						"No sample data. Generate it to try the desk with a ready-made spa and a 20-room hotel with two weeks of history."
				  )
				: __("No sample data. Generate it to try the desk with a ready-made spa."),
		Generating: __("Generating sample data: {0}", [state.message || ""]),
		Removing: __("Removing sample data: {0}", [state.message || ""]),
		Ready: state.property
			? __("Sample data is in {0}, with the hotel {1}. Remove it before going live.", [
					state.company,
					state.property,
			  ])
			: __("Sample data is in {0}. Remove it before going live.", [state.company]),
		Failed: __("{0} Remove the sample data to clear what was made.", [state.message || ""]),
	};
	frm.set_intro(
		describe[state.status || ""] || "",
		running ? "orange" : state.status === "Failed" ? "red" : "blue"
	);
	if (!state.status && state.message) {
		frm.set_intro(state.message, "green");
	}
	if (!state.can_manage) return;

	const addHotel =
		scope === "Hotel and Services" && state.status === "Ready" && state.scope === "Services";
	if (!state.status || addHotel) {
		frm.add_custom_button(
			scope === "Hotel and Services"
				? __("Generate Sample Hotel")
				: __("Generate Sample Services"),
			() => frappoint.sample_data.generate(frm, scope, state),
			group
		);
	}
	if (["Ready", "Failed"].includes(state.status)) {
		frm.add_custom_button(
			__("Remove Sample Data"),
			() => frappoint.sample_data.remove(frm),
			group
		);
	}
	if (running) {
		// Refresh while the job runs.
		clearTimeout(frm._sample_data_timer);
		frm._sample_data_timer = setTimeout(() => frm.reload_doc(), 5000);
	}
};

frappoint.sample_data.generate = function (frm, scope, state) {
	if (scope === "Hotel and Services" && !state.hospitality_enabled) {
		frappe.msgprint(__("Enable hospitality on this form and save it first."));
		return;
	}
	const what =
		scope === "Hotel and Services"
			? __(
					"a sample spa (treatments, therapists, rooms and a week of bookings) and a 20-room hotel with two weeks of stays, folios, payments and night audits"
			  )
			: __("a sample spa: treatments, therapists, treatment rooms and a week of bookings");
	frappe.confirm(
		__(
			"This creates {0}, all in a new company, Frappoint Sample Company. It runs in the background and takes a few minutes. Continue?",
			[what]
		),
		() =>
			frappe
				.call({
					method: `${frappoint.sample_data.METHOD}.generate`,
					args: { scope },
					freeze: true,
				})
				.then(() => frm.reload_doc())
	);
};

frappoint.sample_data.remove = function (frm) {
	frappe.confirm(
		__(
			"This deletes all the sample data and Frappoint Sample Company, including any bookings, invoices or payments you made in it. Your own company's records are not touched. Continue?"
		),
		() =>
			frappe
				.call({ method: `${frappoint.sample_data.METHOD}.remove`, freeze: true })
				.then(() => frm.reload_doc())
	);
};
