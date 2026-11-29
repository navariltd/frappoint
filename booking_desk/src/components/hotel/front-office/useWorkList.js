import { ref } from "vue";
import { hotelErrorMessage } from "@/api/hotel.api";
import { useActionBanner } from "@/composables/hotel/useActionBanner";

/**
 * The shared shape of a front-office tab: load a list, run a command, then reload it.
 *
 *   const { data, loading, loadError, busy, error, load, run, banner, ask } = useWorkList(fetch);
 *   run(() => recordWakeUpCallApi(call, true), "Call answered");
 */
export function useWorkList(fetch) {
	const data = ref(null);
	const loading = ref(false);
	const loadError = ref("");
	const busy = ref(false);
	const error = ref("");
	const actions = useActionBanner();

	async function load() {
		loading.value = true;
		try {
			data.value = await fetch();
			loadError.value = "";
		} catch (e) {
			loadError.value = hotelErrorMessage(e);
		} finally {
			loading.value = false;
		}
	}

	async function run(command, done) {
		busy.value = true;
		error.value = "";
		try {
			const result = await command();
			if (done) actions.notify({ title: done });
			await load();
			return result ?? true;
		} catch (e) {
			error.value = hotelErrorMessage(e);
			return false;
		} finally {
			busy.value = false;
		}
	}

	return { data, loading, loadError, busy, error, load, run, ...actions };
}

/** A datetime-local input's value for `date` (local time, to the minute). */
export function localInputValue(date) {
	const pad = (n) => String(n).padStart(2, "0");
	return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
		date.getHours()
	)}:${pad(date.getMinutes())}`;
}

/** "Tue 1 Dec, 06:30" for a server datetime ("2026-12-01 06:30:00"). */
export function formatWhen(value) {
	if (!value) return "";
	const date = new Date(String(value).replace(" ", "T"));
	if (Number.isNaN(date.getTime())) return value;
	return date.toLocaleString(undefined, {
		weekday: "short",
		day: "numeric",
		month: "short",
		hour: "2-digit",
		minute: "2-digit",
	});
}
