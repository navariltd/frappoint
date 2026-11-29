<template>
	<section class="space-y-4" aria-label="Incidents">
		<div class="flex flex-wrap items-center justify-between gap-3">
			<div
				class="flex flex-wrap items-center gap-1.5"
				role="group"
				aria-label="Filter incidents"
			>
				<button
					v-for="option in STATUSES"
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
				<select
					v-model="category"
					class="rounded-full border border-outline-variant bg-surface-container-lowest px-3 py-1 text-[12px]"
					aria-label="Filter by category"
					@change="load"
				>
					<option value="">Every category</option>
					<option v-for="name in data?.categories || []" :key="name">{{ name }}</option>
				</select>
			</div>
			<button
				v-if="data?.can_report && !creating"
				type="button"
				class="rounded-lg bg-primary text-on-primary px-3 py-2 text-[13px] font-semibold"
				@click="startCreate"
			>
				Report an incident
			</button>
		</div>
		<p v-if="data && !data.can_see_restricted" class="text-[12px] text-on-surface-variant">
			Injury and security incidents are restricted: only managers see them once reported.
		</p>

		<ActionBanner :banner="banner" :busy="busy" @confirm="confirm" @cancel="cancel" />
		<p v-if="error" class="rounded-lg bg-error-container/40 px-4 py-3 text-[13px]">
			{{ error }}
		</p>

		<form
			v-if="creating"
			class="rounded-xl border border-primary bg-surface-container-lowest p-4 space-y-3"
			aria-label="Report an incident"
			@submit.prevent="create"
		>
			<div class="flex items-center justify-between">
				<h2 class="text-[15px] font-semibold">Report an incident</h2>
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
					In a line
					<input
						v-model="form.title"
						required
						class="field"
						placeholder="Air conditioning broken in 204"
					/>
				</label>
				<label class="label">
					Category
					<select v-model="form.category" class="field">
						<option v-for="name in data?.categories || []" :key="name">
							{{ name }}
						</option>
					</select>
				</label>
				<label class="label">
					Severity
					<select v-model="form.severity" class="field">
						<option v-for="name in data?.severities || []" :key="name">
							{{ name }}
						</option>
					</select>
				</label>
				<label class="label md:col-span-2">
					Guest
					<select
						v-model="form.stay"
						class="field"
						:required="form.category === 'Damage by Guest'"
					>
						<option value="">No guest</option>
						<option v-for="stay in stays" :key="stay.name" :value="stay.name">
							{{ stay.room_number ? `Room ${stay.room_number}` : "No room" }} ·
							{{ stay.lead_guest_name }}
						</option>
					</select>
				</label>
				<label class="label md:col-span-2">
					Where
					<input v-model="form.location" class="field" placeholder="Pool deck" />
				</label>
				<label class="label md:col-span-4">
					What happened
					<textarea v-model="form.description" rows="3" class="field" />
				</label>
			</div>
			<label class="flex items-center gap-2 text-[13px]">
				<input v-model="form.restricted" type="checkbox" :disabled="restrictedCategory" />
				Restricted: only managers see it
				<span v-if="restrictedCategory" class="text-[12px] text-on-surface-variant">
					(always, for {{ form.category.toLowerCase() }})</span
				>
			</label>
			<div class="flex justify-end">
				<button
					type="submit"
					class="rounded-lg bg-primary text-on-primary px-4 py-2 text-[13px] font-semibold disabled:opacity-50"
					:disabled="busy || !form.title.trim()"
				>
					Report it
				</button>
			</div>
		</form>

		<LoadFailed
			v-if="loadError"
			what="incidents"
			:reason="loadError"
			:busy="loading"
			@retry="load"
		/>
		<p v-else-if="loading && !data" class="text-[13px] text-on-surface-variant">Loading…</p>
		<p v-else-if="data && !data.incidents.length" class="text-[13px] text-on-surface-variant">
			No incidents here.
		</p>
		<ul v-else-if="data" class="space-y-2">
			<li
				v-for="incident in data.incidents"
				:key="incident.name"
				class="rounded-xl border border-outline-variant bg-surface-container-lowest p-4 space-y-2"
			>
				<div class="flex flex-wrap items-start justify-between gap-2">
					<button type="button" class="min-w-0 text-left" @click="toggle(incident)">
						<p class="text-[14px] font-semibold">
							{{ incident.title }}
							<span
								v-if="incident.restricted"
								class="ml-1 rounded bg-error-container px-1.5 py-0.5 text-[10px] font-semibold text-on-error-container"
								>Restricted</span
							>
						</p>
						<p class="text-[12px] text-on-surface-variant">
							{{ incident.category }} · {{ incident.severity }} ·
							{{ formatWhen(incident.occurred_at) }}
							<template v-if="incident.guest_name">
								· {{ incident.guest_name }}
								<template v-if="incident.room_number">
									(room {{ incident.room_number }})</template
								>
							</template>
							<template v-if="incident.location">
								· {{ incident.location }}</template
							>
						</p>
						<p
							v-if="incident.compensation_total || incident.damage_total"
							class="text-[12px]"
						>
							<template v-if="incident.compensation_total">
								Compensated
								{{ formatMoney(incident.compensation_total, incident.currency) }}
							</template>
							<template v-if="incident.damage_total">
								Damage charged
								{{ formatMoney(incident.damage_total, incident.currency) }}
							</template>
						</p>
					</button>
					<HotelStatusBadge :status="incident.status" />
				</div>

				<div
					v-if="open === incident.name"
					class="space-y-3 border-t border-outline-variant pt-2"
				>
					<p v-if="incident.description" class="text-[13px] whitespace-pre-line">
						{{ incident.description }}
					</p>
					<p
						v-if="incident.actions_taken"
						class="rounded-lg bg-surface-container px-3 py-2 text-[12px] whitespace-pre-line"
					>
						{{ incident.actions_taken }}
					</p>
					<p v-if="incident.resolution" class="text-[13px]">
						<b>Resolved:</b> {{ incident.resolution }}
					</p>
					<ul v-if="details?.postings?.length" class="text-[12px]">
						<li
							v-for="line in details.postings"
							:key="line.name"
							class="flex justify-between gap-2"
						>
							<span>{{ line.description_snapshot }}</span>
							<span class="tabular-nums">
								{{ line.direction === "Credit" ? "−" : ""
								}}{{ formatMoney(line.gross_amount, line.currency) }}
							</span>
						</li>
					</ul>

					<!-- Compensation -->
					<form
						v-if="acting === 'compensate'"
						class="grid gap-2 rounded-lg border border-outline-variant p-3 md:grid-cols-3"
						@submit.prevent="compensate(incident)"
					>
						<label class="label md:col-span-3">
							Credit which charge?
							<select v-model="money.transaction" required class="field">
								<option value="">Choose a charge…</option>
								<option
									v-for="line in details?.charges || []"
									:key="line.name"
									:value="line.name"
								>
									{{ formatNight(line.business_date) }} ·
									{{ line.description_snapshot }} · up to
									{{ formatMoney(line.left, line.currency) }}
								</option>
							</select>
						</label>
						<label class="label">
							Amount
							<input
								v-model.number="money.amount"
								type="number"
								min="0.01"
								step="any"
								required
								class="field"
							/>
						</label>
						<label class="label md:col-span-2">
							Why
							<input v-model="money.reason" required class="field" />
						</label>
						<div class="flex justify-end gap-2 md:col-span-3">
							<button type="button" class="action" @click="acting = ''">Back</button>
							<button type="submit" class="action primary" :disabled="busy">
								Credit the guest
							</button>
						</div>
					</form>

					<!-- Damage -->
					<form
						v-if="acting === 'damage'"
						class="grid gap-2 rounded-lg border border-outline-variant p-3 md:grid-cols-3"
						@submit.prevent="chargeDamage(incident)"
					>
						<label class="label">
							Charge as
							<input
								v-model="money.search"
								list="damage-items"
								class="field"
								placeholder="Search items"
								@input="searchItems"
								@change="pickItem"
							/>
							<datalist id="damage-items">
								<option
									v-for="item in itemOptions"
									:key="item.name"
									:value="item.item_name"
								/>
							</datalist>
						</label>
						<label class="label">
							Amount
							<input
								v-model.number="money.amount"
								type="number"
								min="0.01"
								step="any"
								required
								class="field"
							/>
						</label>
						<label class="label">
							What was damaged
							<input
								v-model="money.reason"
								class="field"
								placeholder="Bedside lamp"
							/>
						</label>
						<div class="flex justify-end gap-2 md:col-span-3">
							<button type="button" class="action" @click="acting = ''">Back</button>
							<button
								type="submit"
								class="action primary"
								:disabled="busy || !money.item"
							>
								Charge the guest
							</button>
						</div>
					</form>

					<div class="flex flex-wrap justify-end gap-2">
						<template v-if="incident.status === 'Open'">
							<button
								type="button"
								class="action"
								:disabled="busy"
								@click="addUpdate(incident)"
							>
								Add an update
							</button>
							<button
								v-if="data.can_compensate && incident.stay_reservation"
								type="button"
								class="action"
								:disabled="busy"
								@click="startMoney('compensate')"
							>
								Compensate
							</button>
							<button
								v-if="data.can_charge && incident.category === 'Damage by Guest'"
								type="button"
								class="action"
								:disabled="busy"
								@click="startMoney('damage')"
							>
								Charge for damage
							</button>
							<button
								type="button"
								class="action primary"
								:disabled="busy"
								@click="resolve(incident)"
							>
								Resolve
							</button>
						</template>
						<button
							v-else
							type="button"
							class="action"
							:disabled="busy"
							@click="reopen(incident)"
						>
							Reopen
						</button>
					</div>
				</div>
			</li>
		</ul>
	</section>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import {
	chargeIncidentDamageApi,
	compensateIncidentApi,
	fetchFrontOfficeStaysApi,
	fetchIncidentApi,
	fetchIncidentsApi,
	hotelErrorMessage,
	reopenIncidentApi,
	reportIncidentApi,
	resolveIncidentApi,
	searchOrderItemsApi,
	updateIncidentApi,
} from "@/api/hotel.api";
import ActionBanner from "@/components/hotel/ActionBanner.vue";
import HotelStatusBadge from "@/components/hotel/HotelStatusBadge.vue";
import LoadFailed from "@/components/hotel/LoadFailed.vue";
import { formatMoney, formatNight } from "@/utils/hotelFormat";
import { formatWhen, useWorkList } from "./useWorkList";

const props = defineProps({ property: { type: String, required: true } });

const STATUSES = [
	{ key: "Open", label: "Open" },
	{ key: "Resolved", label: "Resolved" },
	{ key: "", label: "All" },
];

const status = ref("Open");
const category = ref("");
const { data, loading, loadError, busy, error, load, run, banner, ask, confirm, cancel } =
	useWorkList(() =>
		fetchIncidentsApi(props.property, { status: status.value, category: category.value })
	);

const creating = ref(false);
const stays = ref([]);
const form = reactive(emptyForm());
const open = ref("");
const details = ref(null);
const acting = ref("");
const money = reactive({ transaction: "", amount: null, reason: "", search: "", item: "" });
const itemOptions = ref([]);

const restrictedCategory = computed(() =>
	(data.value?.restricted_categories || []).includes(form.category)
);

function emptyForm() {
	return {
		title: "",
		category: "Complaint",
		severity: "Medium",
		stay: "",
		location: "",
		description: "",
		restricted: false,
	};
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
	const result = await run(
		() =>
			reportIncidentApi(props.property, {
				...form,
				restricted: form.restricted || restrictedCategory.value,
			}),
		"Incident reported"
	);
	if (result) creating.value = false;
}

async function loadDetails(incident) {
	try {
		details.value = await fetchIncidentApi(incident.name);
	} catch (e) {
		error.value = hotelErrorMessage(e);
	}
}

function toggle(incident) {
	acting.value = "";
	details.value = null;
	open.value = open.value === incident.name ? "" : incident.name;
	if (open.value) loadDetails(incident);
}

function startMoney(kind) {
	Object.assign(money, { transaction: "", amount: null, reason: "", search: "", item: "" });
	acting.value = kind;
}

async function afterMoney(incident, ok) {
	if (!ok) return;
	acting.value = "";
	await loadDetails(incident);
}

async function compensate(incident) {
	const ok = await run(
		() => compensateIncidentApi(incident.name, money.transaction, money.amount, money.reason),
		"Compensation credited to the folio"
	);
	afterMoney(incident, ok);
}

let searchTimer = null;
function searchItems() {
	clearTimeout(searchTimer);
	money.item = "";
	searchTimer = setTimeout(async () => {
		try {
			itemOptions.value = (await searchOrderItemsApi(money.search)) || [];
		} catch (e) {
			error.value = hotelErrorMessage(e);
		}
	}, 250);
}

function pickItem() {
	const match = itemOptions.value.find(
		(item) => item.item_name === money.search || item.name === money.search
	);
	money.item = match?.name || "";
}

async function chargeDamage(incident) {
	const ok = await run(
		() => chargeIncidentDamageApi(incident.name, money.item, money.amount, money.reason),
		"Damage charged to the folio"
	);
	afterMoney(incident, ok);
}

async function addUpdate(incident) {
	const answer = await ask({
		title: "Add an update",
		reasonLabel: "What was done?",
		confirmLabel: "Add",
		tone: "info",
	});
	if (answer) run(() => updateIncidentApi(incident.name, answer.reason), "Update added");
}

async function resolve(incident) {
	const answer = await ask({
		title: `Resolve "${incident.title}"?`,
		reasonLabel: "How was it resolved?",
		confirmLabel: "Resolve",
		tone: "info",
	});
	if (answer) run(() => resolveIncidentApi(incident.name, answer.reason), "Incident resolved");
}

async function reopen(incident) {
	const answer = await ask({
		title: `Reopen "${incident.title}"?`,
		reasonLabel: "Why?",
		confirmLabel: "Reopen",
	});
	if (answer) run(() => reopenIncidentApi(incident.name, answer.reason), "Incident reopened");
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
</style>
