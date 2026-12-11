<template>
	<section class="space-y-4" aria-label="Lost and found">
		<div class="flex flex-wrap items-center justify-between gap-3">
			<div
				class="flex flex-wrap items-center gap-1.5"
				role="group"
				aria-label="Filter items"
			>
				<button
					v-for="option in FILTERS"
					:key="option.key"
					type="button"
					class="rounded-full border px-3 py-1 text-[12px] font-semibold"
					:class="
						status === option.key
							? 'border-primary bg-primary text-on-primary'
							: 'border-outline-variant bg-surface-container-lowest text-on-surface-variant hover:bg-surface-container'
					"
					:aria-pressed="status === option.key"
					@click="setStatus(option.key)"
				>
					{{ option.label }}
				</button>
				<input
					v-model="text"
					type="search"
					class="rounded-full border border-outline-variant bg-surface-container-lowest px-3 py-1 text-[12px]"
					placeholder="Search item, guest or claimant"
					aria-label="Search lost property"
					@input="searchSoon"
				/>
			</div>
			<button
				v-if="data?.can_log && !creating"
				type="button"
				class="rounded-lg bg-primary text-on-primary px-3 py-2 text-[13px] font-semibold"
				@click="startCreate"
			>
				Log a found item
			</button>
		</div>

		<ActionBanner :banner="banner" :busy="busy" @confirm="confirm" @cancel="cancel" />
		<p v-if="error" class="rounded-lg bg-error-container/40 px-4 py-3 text-[13px]">
			{{ error }}
		</p>

		<form
			v-if="creating"
			class="rounded-xl border border-primary bg-surface-container-lowest p-4 space-y-3"
			aria-label="Log a found item"
			@submit.prevent="create"
		>
			<div class="flex items-center justify-between">
				<h2 class="text-[15px] font-semibold">Log a found item</h2>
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
					What is it?
					<input
						v-model="form.description"
						required
						class="field"
						placeholder="Black Samsung phone in a blue case"
					/>
				</label>
				<label class="label">
					Category
					<select v-model="form.category" class="field">
						<option v-for="category in data?.categories || []" :key="category">
							{{ category }}
						</option>
					</select>
				</label>
				<label class="label">
					Value
					<select v-model="form.valueClass" class="field" :disabled="alwaysHighValue">
						<option value="Ordinary">Ordinary</option>
						<option value="High Value">High value</option>
					</select>
				</label>
				<label class="label">
					Found where
					<input
						v-model="form.foundLocation"
						class="field"
						placeholder="Room 204, pool"
					/>
				</label>
				<label class="label">
					Found by
					<input v-model="form.foundBy" class="field" />
				</label>
				<label class="label">
					Stored in
					<input
						v-model="form.storageLocation"
						required
						class="field"
						placeholder="Front office store, shelf B"
					/>
				</label>
				<label class="label">
					Left by (if known)
					<select v-model="form.stay" class="field">
						<option value="">Not known</option>
						<option v-for="stay in stays" :key="stay.name" :value="stay.name">
							{{ stay.room_number ? `Room ${stay.room_number}` : "No room" }} ·
							{{ stay.lead_guest_name }}
						</option>
					</select>
				</label>
			</div>
			<p v-if="isHighValue" class="text-[12px] text-on-tertiary-container">
				High value: moving or returning it needs a supervisor.
			</p>
			<div class="flex justify-end">
				<button
					type="submit"
					class="rounded-lg bg-primary text-on-primary px-4 py-2 text-[13px] font-semibold disabled:opacity-50"
					:disabled="busy || !form.description.trim() || !form.storageLocation.trim()"
				>
					Log it
				</button>
			</div>
		</form>

		<LoadFailed
			v-if="loadError"
			what="lost property"
			:reason="loadError"
			:busy="loading"
			@retry="load"
		/>
		<p v-else-if="loading && !data" class="text-[13px] text-on-surface-variant">Loading…</p>
		<p v-else-if="data && !data.items.length" class="text-[13px] text-on-surface-variant">
			Nothing here.
		</p>
		<ul v-else-if="data" class="grid gap-2 lg:grid-cols-2">
			<li
				v-for="item in data.items"
				:key="item.name"
				class="rounded-xl border bg-surface-container-lowest p-4 space-y-2"
				:class="item.due ? 'border-tertiary' : 'border-outline-variant'"
			>
				<div class="flex flex-wrap items-start justify-between gap-2">
					<div class="min-w-0">
						<p class="text-[14px] font-semibold">
							{{ item.description }}
							<span
								v-if="item.value_class === 'High Value'"
								class="ml-1 rounded bg-tertiary-container px-1.5 py-0.5 text-[10px] font-semibold text-on-tertiary-container"
								>High value</span
							>
						</p>
						<p class="text-[12px] text-on-surface-variant">
							{{ item.category }} · found {{ formatWhen(item.found_at) }}
							<template v-if="item.found_location">
								in {{ item.found_location }}</template
							>
							<template v-if="item.guest_name"> · {{ item.guest_name }}</template>
						</p>
						<p class="text-[12px]">
							<template v-if="['Stored', 'Claimed'].includes(item.status)">
								In {{ item.storage_location }} · kept until
								{{ formatNight(item.retain_until) }}
								<b v-if="item.due">: due for disposal</b>
							</template>
							<template v-else-if="item.returned_to">
								To {{ item.returned_to }}
								<template v-if="item.shipping_reference">
									({{ item.shipping_reference }})</template
								>
							</template>
							<template v-else>{{ item.closing_notes }}</template>
						</p>
						<p v-if="item.claimed_by && item.status === 'Claimed'" class="text-[12px]">
							Claimed by {{ item.claimed_by }}: {{ item.verification }}
						</p>
					</div>
					<HotelStatusBadge :status="item.status" />
				</div>

				<!-- Claim or hand back, inline -->
				<form
					v-if="acting?.item === item.name"
					class="grid gap-2 rounded-lg border border-outline-variant p-3 md:grid-cols-2"
					@submit.prevent="submitAction(item)"
				>
					<template v-if="acting.kind === 'claim'">
						<label class="label">
							Owner
							<input v-model="acting.claimedBy" required class="field" />
						</label>
						<label class="label">
							Contact
							<input v-model="acting.contact" class="field" />
						</label>
						<label class="label md:col-span-2">
							How did they prove it's theirs?
							<input
								v-model="acting.verification"
								required
								class="field"
								placeholder="Showed ID, unlocked the phone"
							/>
						</label>
					</template>
					<template v-else>
						<label class="label">
							Goes back by
							<select v-model="acting.method" class="field">
								<option value="Returned">Handed over</option>
								<option value="Shipped">Courier</option>
							</select>
						</label>
						<label class="label">
							Handed to
							<input
								v-model="acting.handedTo"
								class="field"
								:placeholder="item.claimed_by"
							/>
						</label>
						<label v-if="acting.method === 'Shipped'" class="label md:col-span-2">
							Courier and tracking number
							<input v-model="acting.shippingReference" required class="field" />
						</label>
					</template>
					<div class="flex justify-end gap-2 md:col-span-2">
						<button
							type="button"
							class="rounded-lg border border-outline-variant px-3 py-1 text-[12px] font-semibold"
							@click="acting = null"
						>
							Back
						</button>
						<button
							type="submit"
							class="rounded-lg bg-primary text-on-primary px-3 py-1 text-[12px] font-semibold disabled:opacity-50"
							:disabled="busy"
						>
							{{ acting.kind === "claim" ? "Record the claim" : "It's gone back" }}
						</button>
					</div>
				</form>

				<ol
					v-if="custody[item.name]"
					class="space-y-1 border-l-2 border-outline-variant pl-3 text-[11px] text-on-surface-variant"
				>
					<li v-for="(step, index) in custody[item.name]" :key="index">
						{{ formatWhen(step.moved_at) }} · {{ step.action }}
						<template v-if="step.to_location"> → {{ step.to_location }}</template>
						· {{ step.moved_by }}
						<template v-if="step.confirmed_by">
							(confirmed by {{ step.confirmed_by }})</template
						>
						<template v-if="step.notes"> · {{ step.notes }}</template>
					</li>
				</ol>

				<div class="flex flex-wrap justify-end gap-2 border-t border-outline-variant pt-2">
					<button type="button" class="link" @click="toggleCustody(item)">
						{{ custody[item.name] ? "Hide history" : "History" }}
					</button>
					<template v-if="['Stored', 'Claimed'].includes(item.status) && data.can_log">
						<button type="button" class="action" :disabled="busy" @click="move(item)">
							Move
						</button>
						<button
							v-if="item.status === 'Stored'"
							type="button"
							class="action"
							:disabled="busy"
							@click="startAction(item, 'claim')"
						>
							Owner came
						</button>
						<template v-else>
							<button
								type="button"
								class="action"
								:disabled="busy"
								@click="releaseClaim(item)"
							>
								Claim fell through
							</button>
							<button
								type="button"
								class="action primary"
								:disabled="busy"
								@click="startAction(item, 'return')"
							>
								Give it back
							</button>
						</template>
						<template v-if="item.due && data.can_supervise">
							<button
								type="button"
								class="action"
								:disabled="busy"
								@click="dispose(item, 'Donated')"
							>
								Donate
							</button>
							<button
								type="button"
								class="action"
								:disabled="busy"
								@click="dispose(item, 'Disposed')"
							>
								Dispose
							</button>
						</template>
					</template>
				</div>
			</li>
		</ul>
	</section>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import {
	claimLostItemApi,
	disposeLostItemApi,
	fetchFrontOfficeStaysApi,
	fetchLostAndFoundApi,
	fetchLostItemCustodyApi,
	handBackLostItemApi,
	hotelErrorMessage,
	logLostItemApi,
	moveLostItemApi,
	releaseLostItemClaimApi,
} from "@/api/hotel.api";
import ActionBanner from "@/components/hotel/ActionBanner.vue";
import HotelStatusBadge from "@/components/hotel/HotelStatusBadge.vue";
import LoadFailed from "@/components/hotel/LoadFailed.vue";
import { formatNight } from "@/utils/hotelFormat";
import { formatWhen, useWorkList } from "./useWorkList";

const props = defineProps({ property: { type: String, required: true } });

const FILTERS = [
	{ key: "Open", label: "In store" },
	{ key: "Due", label: "Due for disposal" },
	{ key: "Returned", label: "Returned" },
	{ key: "Shipped", label: "Shipped" },
	{ key: "", label: "All" },
];

const status = ref("Open");
const text = ref("");
const { data, loading, loadError, busy, error, load, run, banner, ask, confirm, cancel } =
	useWorkList(() =>
		fetchLostAndFoundApi(props.property, { status: status.value, text: text.value })
	);

const creating = ref(false);
const stays = ref([]);
const form = reactive(emptyForm());
const acting = ref(null);
const custody = reactive({});

const alwaysHighValue = computed(() =>
	(data.value?.high_value_categories || []).includes(form.category)
);
const isHighValue = computed(() => alwaysHighValue.value || form.valueClass === "High Value");

function emptyForm() {
	return {
		description: "",
		category: "Other",
		valueClass: "Ordinary",
		foundLocation: "",
		foundBy: "",
		storageLocation: "",
		stay: "",
	};
}

let timer = null;
function searchSoon() {
	clearTimeout(timer);
	timer = setTimeout(load, 300);
}

function setStatus(value) {
	status.value = value;
	load();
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
			logLostItemApi(props.property, {
				...form,
				valueClass: isHighValue.value ? "High Value" : "Ordinary",
			}),
		"Item logged"
	);
	if (ok) creating.value = false;
}

async function toggleCustody(item) {
	if (custody[item.name]) {
		delete custody[item.name];
		return;
	}
	try {
		custody[item.name] = await fetchLostItemCustodyApi(item.name);
	} catch (e) {
		error.value = hotelErrorMessage(e);
	}
}

function refreshCustody(item) {
	if (custody[item.name]) delete custody[item.name];
}

async function move(item) {
	const answer = await ask({
		title: `Move ${item.description}?`,
		message:
			item.value_class === "High Value" ? "High value: a supervisor confirms the move." : "",
		reasonLabel: "Where to?",
		confirmLabel: "Move",
		tone: "info",
	});
	if (answer) {
		refreshCustody(item);
		run(() => moveLostItemApi(item.name, answer.reason), "Item moved");
	}
}

function startAction(item, kind) {
	acting.value = {
		item: item.name,
		kind,
		claimedBy: item.guest_name || "",
		contact: "",
		verification: "",
		method: "Returned",
		handedTo: "",
		shippingReference: "",
	};
}

async function submitAction(item) {
	const action = acting.value;
	refreshCustody(item);
	const ok =
		action.kind === "claim"
			? await run(() => claimLostItemApi(item.name, action), "Claim recorded")
			: await run(
					() => handBackLostItemApi(item.name, action),
					action.method === "Shipped" ? "Item shipped" : "Item handed back"
			  );
	if (ok) acting.value = null;
}

async function releaseClaim(item) {
	const answer = await ask({
		title: "The claim fell through?",
		message: "The item goes back to waiting for its owner.",
		reasonLabel: "Why?",
		confirmLabel: "Back in store",
	});
	if (answer) {
		refreshCustody(item);
		run(() => releaseLostItemClaimApi(item.name, answer.reason), "Back in store");
	}
}

async function dispose(item, outcome) {
	const answer = await ask({
		title: `${outcome === "Donated" ? "Donate" : "Dispose of"} ${item.description}?`,
		message: "Its retention period has passed. Your approval is recorded.",
		reasonLabel: outcome === "Donated" ? "Who received it?" : "How was it disposed of?",
		confirmLabel: outcome === "Donated" ? "Donated" : "Disposed",
	});
	if (answer)
		run(
			() => disposeLostItemApi(item.name, outcome, answer.reason),
			`Item ${outcome.toLowerCase()}`
		);
}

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
.action {
	@apply rounded-lg border border-outline-variant px-3 py-1 text-[12px] font-semibold disabled:opacity-50;
}
.action.primary {
	@apply border-primary bg-primary text-on-primary;
}
.link {
	@apply mr-auto text-[12px] font-semibold text-primary;
}
</style>
