<template>
	<div class="px-6 py-5 max-w-[1600px] space-y-4">
		<HotelUnavailable v-if="blocked" :message="blocked" />
		<template v-else>
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div class="flex flex-wrap gap-1.5" role="group" aria-label="Filter by status">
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
						v-model="orderType"
						class="rounded-full border border-outline-variant bg-surface-container-lowest px-3 py-1 text-[12px]"
						aria-label="Filter by service"
						@change="load"
					>
						<option value="">Every service</option>
						<option v-for="type in data?.order_types || []" :key="type" :value="type">
							{{ type }}
						</option>
					</select>
				</div>
				<button
					v-if="data?.can_order && !creating"
					type="button"
					class="rounded-lg bg-primary text-on-primary px-3 py-2 text-[13px] font-semibold"
					@click="startCreate"
				>
					New order
				</button>
			</div>

			<ActionBanner
				:banner="banner"
				:busy="busy"
				@confirm="confirmBanner"
				@cancel="cancelBanner"
			/>
			<p v-if="error" class="rounded-lg bg-error-container/40 px-4 py-3 text-[13px]">
				{{ error }}
			</p>

			<!-- New order -->
			<form
				v-if="creating"
				class="rounded-xl border border-primary bg-surface-container-lowest p-4 space-y-4"
				aria-label="New service order"
				@submit.prevent="create"
			>
				<div class="flex items-center justify-between gap-2">
					<h2 class="text-[15px] font-semibold">New service order</h2>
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
							<option value="">Choose an in-house stay…</option>
							<option v-for="stay in stays" :key="stay.name" :value="stay.name">
								{{ stay.room_number ? `Room ${stay.room_number}` : "No room" }} ·
								{{ stay.lead_guest_name }}
							</option>
						</select>
					</label>
					<label class="label">
						Service
						<select v-model="form.orderType" required class="field">
							<option
								v-for="type in data?.order_types || []"
								:key="type"
								:value="type"
							>
								{{ type }}
							</option>
						</select>
					</label>
					<label class="label">
						Ordered by
						<select
							v-model="form.requestedBy"
							class="field"
							:disabled="!stayGuests.length"
						>
							<option
								v-for="guest in stayGuests"
								:key="guest.name"
								:value="guest.name"
							>
								{{ guest.guest_name }}
							</option>
						</select>
					</label>
				</div>

				<div class="space-y-2">
					<div
						v-for="(line, index) in form.lines"
						:key="index"
						class="grid items-end gap-2 rounded-lg border border-outline-variant p-3 md:grid-cols-[minmax(0,2fr)_80px_110px_minmax(0,1fr)_140px_32px]"
					>
						<label class="label">
							Item
							<input
								v-model="line.search"
								:list="`order-items-${index}`"
								class="field"
								placeholder="Search items"
								@input="searchItems(line)"
								@change="pickItem(line)"
							/>
							<datalist :id="`order-items-${index}`">
								<option
									v-for="item in line.options"
									:key="item.name"
									:value="item.item_name"
								/>
							</datalist>
						</label>
						<label class="label">
							Qty
							<input
								v-model.number="line.qty"
								type="number"
								min="0.01"
								step="any"
								class="field"
							/>
						</label>
						<label class="label">
							Rate
							<input
								v-model.number="line.rate"
								type="number"
								min="0"
								step="any"
								class="field"
							/>
						</label>
						<label class="label">
							For
							<select v-model="line.consumer" class="field">
								<option value="">The guest who ordered</option>
								<option
									v-for="guest in stayGuests"
									:key="guest.name"
									:value="guest.name"
								>
									{{ guest.guest_name }}
								</option>
							</select>
						</label>
						<label class="label">
							Billing
							<select v-model="line.billing" class="field">
								<option value="Chargeable">Charge the guest</option>
								<option v-if="data?.can_authorize" value="Complimentary">
									Complimentary
								</option>
								<option v-if="data?.can_authorize" value="House Use">
									House use
								</option>
							</select>
						</label>
						<button
							type="button"
							class="material-symbols-outlined pb-2 text-[18px] text-on-surface-variant"
							:aria-label="`Remove line ${index + 1}`"
							@click="form.lines.splice(index, 1)"
						>
							close
						</button>
					</div>
					<button
						type="button"
						class="rounded-lg border border-outline-variant px-3 py-1.5 text-[12px] font-semibold"
						@click="addLine"
					>
						Add an item
					</button>
				</div>

				<div class="grid gap-3 md:grid-cols-3">
					<label class="label">
						Stock from
						{{ needsWarehouse ? "(needed for stock items)" : "(stock items only)" }}
						<select v-model="form.warehouse" class="field" :required="needsWarehouse">
							<option value="">—</option>
							<option
								v-for="name in data?.warehouses || []"
								:key="name"
								:value="name"
							>
								{{ name }}
							</option>
						</select>
					</label>
					<label class="label">
						Docket or tag number
						<input v-model="form.externalReference" class="field" />
					</label>
					<label class="label">
						Notes
						<input v-model="form.notes" class="field" />
					</label>
					<label v-if="hasFreeLines" class="label md:col-span-3">
						Why are some items free?
						<input v-model="form.authorizationReason" required class="field" />
					</label>
				</div>
				<div class="flex flex-wrap items-center justify-between gap-3">
					<label class="flex items-center gap-2 text-[13px]">
						<input v-model="form.fulfilNow" type="checkbox" />
						Delivered already (charge it now)
					</label>
					<span class="text-[13px] text-on-surface-variant">
						Charged:
						<b class="tabular-nums">{{ formatMoney(chargeable, currency) }}</b>
					</span>
					<button
						type="submit"
						class="rounded-lg bg-primary text-on-primary px-4 py-2 text-[13px] font-semibold disabled:opacity-50"
						:disabled="busy || !formValid"
					>
						{{ form.fulfilNow ? "Take and deliver" : "Take the order" }}
					</button>
				</div>
			</form>

			<LoadFailed
				v-if="loadError"
				what="service orders"
				:reason="loadError"
				:busy="loading"
				@retry="load"
			/>
			<p v-else-if="loading && !data" class="text-[13px] text-on-surface-variant">
				Loading…
			</p>
			<p v-else-if="data && !data.orders.length" class="text-[13px] text-on-surface-variant">
				No orders here. Minibar, laundry, transport and room service orders appear once
				they are taken.
			</p>
			<ul v-else-if="data" class="grid gap-2 lg:grid-cols-2">
				<li
					v-for="order in data.orders"
					:key="order.name"
					class="rounded-xl border border-outline-variant bg-surface-container-lowest p-4 space-y-2"
				>
					<div class="flex flex-wrap items-start justify-between gap-2">
						<div class="min-w-0">
							<p class="text-[14px] font-semibold">
								{{ order.order_type }} ·
								{{ order.room_number ? `Room ${order.room_number}` : "No room" }}
							</p>
							<p class="text-[12px] text-on-surface-variant">
								<RouterLink
									:to="{
										name: 'HotelStay',
										params: { stayId: order.stay_reservation },
									}"
									class="text-primary"
									>{{ order.guest_name }}</RouterLink
								>
								· {{ order.name }}
								<template v-if="order.external_reference">
									· {{ order.external_reference }}</template
								>
							</p>
						</div>
						<HotelStatusBadge :status="order.status" />
					</div>
					<ul class="text-[12px]">
						<li
							v-for="(line, index) in order.lines"
							:key="index"
							class="flex justify-between gap-2"
						>
							<span>
								{{ line.qty }} × {{ line.description }}
								<span
									v-if="line.billing !== 'Chargeable'"
									class="ml-1 rounded bg-surface-container px-1.5 py-0.5 text-[10px] font-semibold"
									>{{ line.billing }}</span
								>
							</span>
							<span class="tabular-nums">{{
								line.billing === "Chargeable"
									? formatMoney(line.amount, order.currency)
									: "—"
							}}</span>
						</li>
					</ul>
					<div
						class="flex flex-wrap items-center justify-between gap-2 border-t border-outline-variant pt-2"
					>
						<span class="text-[12px] text-on-surface-variant">
							Charged {{ formatMoney(order.total, order.currency) }}
						</span>
						<span v-if="order.status !== 'Cancelled'" class="flex gap-2">
							<button
								v-if="order.status === 'Open'"
								type="button"
								class="rounded-lg bg-primary text-on-primary px-3 py-1 text-[12px] font-semibold disabled:opacity-50"
								:disabled="busy"
								@click="fulfil(order)"
							>
								Delivered
							</button>
							<button
								v-if="order.status === 'Open' || data.can_authorize"
								type="button"
								class="rounded-lg border border-outline-variant px-3 py-1 text-[12px] font-semibold disabled:opacity-50"
								:disabled="busy"
								@click="cancelOrder(order)"
							>
								Cancel
							</button>
						</span>
					</div>
				</li>
			</ul>
		</template>
	</div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute } from "vue-router";
import {
	cancelServiceOrderApi,
	createServiceOrderApi,
	fetchOrderableStaysApi,
	fetchOrderItemApi,
	fetchServiceOrdersApi,
	fulfilServiceOrderApi,
	hotelErrorMessage,
	searchOrderItemsApi,
} from "@/api/hotel.api";
import ActionBanner from "@/components/hotel/ActionBanner.vue";
import HotelStatusBadge from "@/components/hotel/HotelStatusBadge.vue";
import HotelUnavailable from "@/components/hotel/HotelUnavailable.vue";
import LoadFailed from "@/components/hotel/LoadFailed.vue";
import { useActionBanner } from "@/composables/hotel/useActionBanner";
import { useHotelStore } from "@/stores/hotel.store";
import { formatMoney } from "@/utils/hotelFormat";

// Guest Service Orders (R2-4): taken here, charged to the room's folio and issued from stock when
// they are delivered. The server checks the stay, the guests, the items and who may give items free.
const STATUSES = [
	{ key: "Open", label: "Open" },
	{ key: "Fulfilled", label: "Delivered" },
	{ key: "Cancelled", label: "Cancelled" },
	{ key: "", label: "All" },
];

const route = useRoute();
const hotel = useHotelStore();
const { banner, ask, notify, confirm: confirmBanner, cancel: cancelBanner } = useActionBanner();

const data = ref(null);
const stays = ref([]);
const loading = ref(false);
const loadError = ref("");
const busy = ref(false);
const error = ref("");
const status = ref("Open");
const orderType = ref("");
const creating = ref(false);
const form = reactive(emptyForm());

const blocked = computed(() => {
	if (hotel.error) return hotel.error;
	if (!hotel.loaded) return "";
	if (!hotel.enabled) return "Hospitality is not enabled on this site.";
	if (!hotel.properties.length) return "You don't have access to any active hotel property.";
	return "";
});
const currency = computed(
	() => data.value?.orders?.[0]?.currency || hotel.currentProperty?.currency
);
const stayGuests = computed(
	() => stays.value.find((stay) => stay.name === form.stay)?.guests || []
);
const hasFreeLines = computed(() => form.lines.some((line) => line.billing !== "Chargeable"));
const needsWarehouse = computed(() => form.lines.some((line) => line.isStock));
const chargeable = computed(() =>
	form.lines
		.filter((line) => line.billing === "Chargeable")
		.reduce((sum, line) => sum + (Number(line.qty) || 0) * (Number(line.rate) || 0), 0)
);
const formValid = computed(
	() =>
		form.stay &&
		form.orderType &&
		form.lines.length &&
		form.lines.every((line) => line.item && Number(line.qty) > 0) &&
		(!hasFreeLines.value || form.authorizationReason.trim()) &&
		(!needsWarehouse.value || form.warehouse)
);

function emptyLine() {
	return {
		search: "",
		options: [],
		item: "",
		qty: 1,
		rate: 0,
		consumer: "",
		billing: "Chargeable",
		isStock: false,
	};
}

function emptyForm() {
	return {
		stay: "",
		orderType: "Minibar",
		requestedBy: "",
		lines: [emptyLine()],
		warehouse: "",
		externalReference: "",
		notes: "",
		authorizationReason: "",
		fulfilNow: false,
	};
}

function addLine() {
	form.lines.push(emptyLine());
}

let searchTimer = null;
function searchItems(line) {
	clearTimeout(searchTimer);
	line.item = "";
	searchTimer = setTimeout(async () => {
		try {
			line.options = (await searchOrderItemsApi(line.search)) || [];
		} catch (e) {
			error.value = hotelErrorMessage(e);
		}
	}, 250);
}

async function pickItem(line) {
	const match = line.options.find(
		(item) => item.item_name === line.search || item.name === line.search
	);
	if (!match) return;
	line.item = match.name;
	try {
		const details = await fetchOrderItemApi(hotel.property, match.name);
		line.rate = details.rate || 0;
		line.isStock = details.is_stock_item;
	} catch (e) {
		error.value = hotelErrorMessage(e);
	}
}

async function startCreate() {
	Object.assign(form, emptyForm());
	creating.value = true;
	error.value = "";
	try {
		stays.value = (await fetchOrderableStaysApi(hotel.property)) || [];
		if (route.query.stay && stays.value.some((stay) => stay.name === route.query.stay)) {
			form.stay = route.query.stay;
		}
	} catch (e) {
		error.value = hotelErrorMessage(e);
	}
}

async function load() {
	if (!hotel.property) return;
	loading.value = true;
	try {
		data.value = await fetchServiceOrdersApi(hotel.property, {
			status: status.value,
			orderType: orderType.value,
			stay: route.query.stay || null,
		});
		loadError.value = "";
	} catch (e) {
		loadError.value = hotelErrorMessage(e);
	} finally {
		loading.value = false;
	}
}

function setStatus(value) {
	status.value = value;
	load();
}

async function run(command, done) {
	busy.value = true;
	error.value = "";
	try {
		await command();
		if (done) notify({ title: done });
		await load();
		return true;
	} catch (e) {
		error.value = hotelErrorMessage(e);
		return false;
	} finally {
		busy.value = false;
	}
}

async function create() {
	const ok = await run(
		() =>
			createServiceOrderApi({
				stay: form.stay,
				orderType: form.orderType,
				requestedBy: form.requestedBy,
				lines: form.lines.map((line) => ({
					item: line.item,
					qty: line.qty,
					rate: line.rate,
					consumer: line.consumer || null,
					billing: line.billing,
				})),
				warehouse: form.warehouse,
				externalReference: form.externalReference.trim(),
				notes: form.notes.trim(),
				authorizationReason: form.authorizationReason.trim(),
				fulfilNow: form.fulfilNow,
			}),
		form.fulfilNow ? "Order delivered and charged" : "Order taken"
	);
	if (ok) creating.value = false;
}

async function fulfil(order) {
	const answer = await ask({
		title: `${order.order_type} for room ${order.room_number || "-"} delivered?`,
		message: `${formatMoney(order.total, order.currency)} goes on ${
			order.guest_name
		}'s folio, and stock items are issued.`,
		confirmLabel: "Delivered",
		tone: "info",
	});
	if (answer) run(() => fulfilServiceOrderApi(order.name), "Order delivered and charged");
}

async function cancelOrder(order) {
	const answer = await ask({
		title: `Cancel ${order.name}?`,
		message:
			order.status === "Fulfilled"
				? "Its charges come off the folio and its stock goes back."
				: "Nothing has been charged yet.",
		reasonLabel: "Why is it cancelled?",
		confirmLabel: "Cancel order",
		tone: "warning",
	});
	if (answer) run(() => cancelServiceOrderApi(order.name, answer.reason), "Order cancelled");
}

watch(
	() => form.stay,
	() => {
		form.requestedBy = stayGuests.value.find((guest) => guest.role === "Primary")?.name || "";
	}
);
watch(
	() => hotel.property,
	() => load()
);
onMounted(async () => {
	await hotel.load();
	load();
	if (route.query.stay) startCreate();
});
</script>

<style scoped>
.label {
	@apply block text-[12px] text-on-surface-variant;
}
.field {
	@apply mt-1 block w-full rounded-lg border border-outline-variant bg-surface-container-lowest px-3 py-2 text-[13px] text-on-surface;
}
</style>
