<template>
	<section class="space-y-4" aria-label="Wake-up calls">
		<div class="flex flex-wrap items-center justify-between gap-3">
			<p class="text-[13px] text-on-surface-variant">
				Calls due now are highlighted. An unanswered call is tried
				{{ data?.max_attempts || 3 }} times, then someone goes to the room.
			</p>
			<button
				v-if="data?.can_manage && !creating"
				type="button"
				class="rounded-lg bg-primary text-on-primary px-3 py-2 text-[13px] font-semibold"
				@click="startCreate"
			>
				New wake-up call
			</button>
		</div>

		<ActionBanner :banner="banner" :busy="busy" @confirm="confirm" @cancel="cancel" />
		<p v-if="error" class="rounded-lg bg-error-container/40 px-4 py-3 text-[13px]">
			{{ error }}
		</p>

		<form
			v-if="creating"
			class="rounded-xl border border-primary bg-surface-container-lowest p-4 space-y-3"
			aria-label="New wake-up call"
			@submit.prevent="create"
		>
			<div class="flex items-center justify-between">
				<h2 class="text-[15px] font-semibold">New wake-up call</h2>
				<button
					type="button"
					class="text-[12px] font-semibold text-on-surface-variant"
					@click="creating = false"
				>
					Cancel
				</button>
			</div>
			<div class="grid gap-3 md:grid-cols-4">
				<label class="label md:col-span-2">
					Room and guest
					<select v-model="form.stay" required class="field">
						<option value="">Choose a stay…</option>
						<option v-for="stay in stays" :key="stay.name" :value="stay.name">
							{{ stay.room_number ? `Room ${stay.room_number}` : "No room yet" }} ·
							{{ stay.lead_guest_name }}
						</option>
					</select>
				</label>
				<label class="label">
					Call
					<select v-model="form.stayGuest" class="field" :disabled="!stayGuests.length">
						<option v-for="guest in stayGuests" :key="guest.name" :value="guest.name">
							{{ guest.guest_name }}
						</option>
					</select>
				</label>
				<label class="label">
					At
					<input v-model="form.callAt" type="datetime-local" required class="field" />
				</label>
				<label class="label">
					Repeat
					<select v-model="form.recurrence" class="field">
						<option value="Once">Once</option>
						<option value="Daily until departure">
							Every morning until departure
						</option>
					</select>
				</label>
				<label class="label md:col-span-3">
					Notes for the caller
					<input
						v-model="form.notes"
						class="field"
						placeholder="Call twice, coffee with the call"
					/>
				</label>
			</div>
			<div class="flex justify-end">
				<button
					type="submit"
					class="rounded-lg bg-primary text-on-primary px-4 py-2 text-[13px] font-semibold disabled:opacity-50"
					:disabled="busy || !form.stay || !form.callAt"
				>
					Book the call
				</button>
			</div>
		</form>

		<LoadFailed
			v-if="loadError"
			what="wake-up calls"
			:reason="loadError"
			:busy="loading"
			@retry="load"
		/>
		<p v-else-if="loading && !data" class="text-[13px] text-on-surface-variant">Loading…</p>
		<template v-else-if="data">
			<p v-if="!data.scheduled.length" class="text-[13px] text-on-surface-variant">
				No wake-up calls booked.
			</p>
			<ul v-else class="grid gap-2 lg:grid-cols-2">
				<li
					v-for="call in data.scheduled"
					:key="call.name"
					class="rounded-xl border bg-surface-container-lowest p-4 space-y-2"
					:class="call.due ? 'border-error' : 'border-outline-variant'"
				>
					<div class="flex flex-wrap items-start justify-between gap-2">
						<div>
							<p class="text-[14px] font-semibold">
								{{ formatWhen(call.call_at) }} ·
								{{ call.room_number ? `Room ${call.room_number}` : "No room" }}
							</p>
							<p class="text-[12px] text-on-surface-variant">
								<RouterLink
									:to="{
										name: 'HotelStay',
										params: { stayId: call.stay_reservation },
									}"
									class="text-primary"
									>{{ call.guest_name }}</RouterLink
								>
								<template v-if="call.recurrence !== 'Once'">
									· every morning</template
								>
								<template v-if="call.attempts">
									· tried {{ call.attempts }}×</template
								>
							</p>
							<p v-if="call.notes" class="text-[12px] whitespace-pre-line">
								{{ call.notes }}
							</p>
						</div>
						<span
							v-if="call.due"
							class="rounded-full bg-error-container px-3 py-1 text-[11px] font-semibold text-on-error-container"
							>Due now</span
						>
						<HotelStatusBadge v-else :status="call.status" />
					</div>
					<div
						v-if="data.can_manage"
						class="flex flex-wrap justify-end gap-2 border-t border-outline-variant pt-2"
					>
						<button
							type="button"
							class="rounded-lg bg-primary text-on-primary px-3 py-1 text-[12px] font-semibold disabled:opacity-50"
							:disabled="busy"
							@click="answered(call)"
						>
							Answered
						</button>
						<button
							type="button"
							class="rounded-lg border border-outline-variant px-3 py-1 text-[12px] font-semibold disabled:opacity-50"
							:disabled="busy"
							@click="noAnswer(call)"
						>
							No answer
						</button>
						<button
							type="button"
							class="rounded-lg border border-outline-variant px-3 py-1 text-[12px] font-semibold disabled:opacity-50"
							:disabled="busy"
							@click="cancelCall(call)"
						>
							Cancel
						</button>
					</div>
				</li>
			</ul>

			<div v-if="data.finished.length" class="space-y-2">
				<h3 class="text-[13px] font-semibold">Done today</h3>
				<ul
					class="divide-y divide-outline-variant rounded-xl border border-outline-variant"
				>
					<li
						v-for="call in data.finished"
						:key="call.name"
						class="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-[12px]"
					>
						<span>
							{{ formatWhen(call.call_at) }} ·
							{{ call.room_number ? `Room ${call.room_number}` : "No room" }} ·
							{{ call.guest_name }}
							<template v-if="call.cancellation_reason">
								· {{ call.cancellation_reason }}</template
							>
						</span>
						<HotelStatusBadge :status="call.status" />
					</li>
				</ul>
			</div>
		</template>
	</section>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import {
	cancelWakeUpCallApi,
	fetchFrontOfficeStaysApi,
	fetchWakeUpCallsApi,
	hotelErrorMessage,
	recordWakeUpCallApi,
	scheduleWakeUpCallApi,
} from "@/api/hotel.api";
import ActionBanner from "@/components/hotel/ActionBanner.vue";
import HotelStatusBadge from "@/components/hotel/HotelStatusBadge.vue";
import LoadFailed from "@/components/hotel/LoadFailed.vue";
import { formatWhen, localInputValue, useWorkList } from "./useWorkList";

const props = defineProps({ property: { type: String, required: true } });

const { data, loading, loadError, busy, error, load, run, banner, ask, confirm, cancel } =
	useWorkList(() => fetchWakeUpCallsApi(props.property));

const creating = ref(false);
const stays = ref([]);
const form = reactive(emptyForm());

const stayGuests = computed(
	() => stays.value.find((stay) => stay.name === form.stay)?.guests || []
);

function emptyForm() {
	const tomorrow = new Date();
	tomorrow.setDate(tomorrow.getDate() + 1);
	tomorrow.setHours(6, 30, 0, 0);
	return {
		stay: "",
		stayGuest: "",
		callAt: localInputValue(tomorrow),
		recurrence: "Once",
		notes: "",
	};
}

async function startCreate() {
	Object.assign(form, emptyForm());
	creating.value = true;
	try {
		stays.value = (await fetchFrontOfficeStaysApi(props.property)) || [];
	} catch (e) {
		error.value = hotelErrorMessage(e);
	}
}

async function create() {
	const ok = await run(
		() =>
			scheduleWakeUpCallApi({
				stay: form.stay,
				callAt: form.callAt.replace("T", " ") + ":00",
				recurrence: form.recurrence,
				stayGuest: form.stayGuest,
				notes: form.notes.trim(),
			}),
		"Wake-up call booked"
	);
	if (ok) creating.value = false;
}

function answered(call) {
	run(() => recordWakeUpCallApi(call.name, true), `Room ${call.room_number || "-"} is awake`);
}

async function noAnswer(call) {
	const last = (call.attempts || 0) + 1 >= (data.value?.max_attempts || 3);
	const answer = await ask({
		title: last ? "Last try: no answer?" : "No answer?",
		message: last
			? "The call is given up. Send someone to the room."
			: "It stays on the list to try again.",
		confirmLabel: "No answer",
		tone: last ? "warning" : "info",
	});
	if (answer) run(() => recordWakeUpCallApi(call.name, false));
}

async function cancelCall(call) {
	const answer = await ask({
		title: `Cancel the ${formatWhen(call.call_at)} call?`,
		message: call.recurrence === "Once" ? "" : "The calls on the mornings after it stop too.",
		reasonLabel: "Why is it cancelled?",
		confirmLabel: "Cancel call",
	});
	if (answer) run(() => cancelWakeUpCallApi(call.name, answer.reason), "Call cancelled");
}

watch(
	() => form.stay,
	() => {
		form.stayGuest = stayGuests.value.find((guest) => guest.role === "Primary")?.name || "";
	}
);
watch(() => props.property, load);
onMounted(load);
</script>

<style scoped>
.label {
	@apply block text-[12px] text-on-surface-variant;
}
.field {
	@apply mt-1 block w-full rounded-lg border border-outline-variant bg-surface-container-lowest px-3 py-2 text-[13px] text-on-surface;
}
</style>
