<template>
	<section class="space-y-4" aria-label="Overbooking and walks">
		<div class="flex flex-wrap items-center justify-between gap-3">
			<p class="text-[13px] text-on-surface-variant">
				Nights in the next two weeks with more booked guests than rooms. Walk a guest to a
				partner hotel: the hotel pays, and the stay is cancelled as Relocated.
			</p>
			<button
				v-if="data?.can_relocate && !walking"
				type="button"
				class="rounded-lg bg-primary text-on-primary px-3 py-2 text-[13px] font-semibold"
				@click="startWalk()"
			>
				Walk a guest
			</button>
		</div>

		<ActionBanner :banner="banner" :busy="busy" @confirm="confirm" @cancel="cancel" />
		<p v-if="error" class="rounded-lg bg-error-container/40 px-4 py-3 text-[13px]">
			{{ error }}
		</p>

		<form
			v-if="walking"
			class="rounded-xl border border-primary bg-surface-container-lowest p-4 space-y-3"
			aria-label="Walk a guest"
			@submit.prevent="walk"
		>
			<div class="flex items-center justify-between">
				<h2 class="text-[15px] font-semibold">Walk a guest to a partner hotel</h2>
				<button
					type="button"
					class="text-[12px] font-semibold text-on-surface-variant"
					@click="walking = false"
				>
					Cancel
				</button>
			</div>
			<p v-if="!data.costs_configured" class="text-[12px] text-on-tertiary-container">
				The property has no Relocation House Account and Charge Code, so a cost can't be
				recorded. Set them on the Hotel Property to charge the hotel for walks.
			</p>
			<div class="grid gap-3 md:grid-cols-4">
				<label class="label md:col-span-2">
					Guest
					<select v-model="form.stay" required class="field">
						<option value="">Choose an arriving guest…</option>
						<option v-for="stay in data.stays" :key="stay.name" :value="stay.name">
							{{ formatNight(stay.arrival_date) }} · {{ stay.lead_guest_name }} ·
							{{ stay.name }}
						</option>
					</select>
				</label>
				<label class="label">
					Why
					<select v-model="form.reason" class="field">
						<option value="Overbooked">Overbooked</option>
						<option value="Room Out of Order">Room out of order</option>
						<option value="Other">Other</option>
					</select>
				</label>
				<label class="label">
					Nights there
					<input v-model.number="form.nights" type="number" min="1" class="field" />
				</label>
				<label class="label md:col-span-2">
					Partner hotel
					<input v-model="form.partnerProperty" required class="field" />
				</label>
				<label class="label">
					Their confirmation number
					<input v-model="form.partnerConfirmation" class="field" />
				</label>
				<label class="label">
					Contact
					<input v-model="form.partnerContact" class="field" />
				</label>
				<label class="label">
					Their charge to us
					<input
						v-model.number="form.roomCost"
						type="number"
						min="0"
						step="any"
						class="field"
						:disabled="!data.costs_configured"
					/>
				</label>
				<label class="label">
					Transport cost
					<input
						v-model.number="form.transportCost"
						type="number"
						min="0"
						step="any"
						class="field"
						:disabled="!data.costs_configured"
					/>
				</label>
				<label class="label md:col-span-2">
					Transport
					<input v-model="form.transport" class="field" placeholder="The hotel's car" />
				</label>
				<label class="label md:col-span-4">
					What the guest was told
					<textarea v-model="form.guestCommunication" rows="2" class="field" />
				</label>
				<label class="label md:col-span-4">
					Notes
					<input v-model="form.reasonNotes" class="field" />
				</label>
			</div>
			<div class="flex flex-wrap items-center justify-end gap-3">
				<span v-if="totalCost" class="text-[13px] text-on-surface-variant">
					Charged to the house account:
					<b class="tabular-nums">{{ formatMoney(totalCost, currency) }}</b>
				</span>
				<button
					type="submit"
					class="rounded-lg bg-primary text-on-primary px-4 py-2 text-[13px] font-semibold disabled:opacity-50"
					:disabled="busy || !form.stay || !form.partnerProperty.trim()"
				>
					Walk the guest
				</button>
			</div>
		</form>

		<LoadFailed
			v-if="loadError"
			what="overbooking"
			:reason="loadError"
			:busy="loading"
			@retry="load"
		/>
		<p v-else-if="loading && !data" class="text-[13px] text-on-surface-variant">Loading…</p>
		<template v-else-if="data">
			<p v-if="!data.overbooked.length" class="text-[13px] text-on-surface-variant">
				No night ahead has more guests than rooms.
			</p>
			<ul v-else class="space-y-2">
				<li
					v-for="night in data.overbooked"
					:key="`${night.night}-${night.room_type}`"
					class="rounded-xl border border-error bg-surface-container-lowest p-4 space-y-2"
				>
					<p class="text-[14px] font-semibold">
						{{ formatNight(night.night) }} · {{ night.room_type_name }}:
						{{ night.over }} {{ night.over === 1 ? "guest" : "guests" }} over
					</p>
					<ul v-if="night.arrivals.length" class="text-[12px]">
						<li
							v-for="stay in night.arrivals"
							:key="stay.name"
							class="flex flex-wrap items-center justify-between gap-2 py-1"
						>
							<span>
								<RouterLink
									:to="{
										name: 'HotelBooking',
										params: { bookingId: stay.hotel_booking },
									}"
									class="text-primary"
									>{{ stay.lead_guest_name }}</RouterLink
								>
								arriving, leaves {{ formatNight(stay.departure_date) }}
								<template v-if="stay.overbooking_reason">
									· overbooked: {{ stay.overbooking_reason }}</template
								>
							</span>
							<button
								v-if="data.can_relocate"
								type="button"
								class="rounded-lg border border-outline-variant px-3 py-1 text-[12px] font-semibold"
								@click="startWalk(stay.name)"
							>
								Walk
							</button>
						</li>
					</ul>
					<p v-else class="text-[12px] text-on-surface-variant">
						Guests already in house: move or extend someone, or take a room out of
						order back.
					</p>
				</li>
			</ul>

			<div v-if="data.relocations.length" class="space-y-2">
				<h3 class="text-[13px] font-semibold">Walked guests</h3>
				<ul
					class="divide-y divide-outline-variant rounded-xl border border-outline-variant"
				>
					<li
						v-for="row in data.relocations"
						:key="row.name"
						class="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-[12px]"
					>
						<span>
							{{ formatNight(row.from_date) }} · {{ row.guest_name }} →
							{{ row.partner_property }}
							<template v-if="row.partner_confirmation">
								({{ row.partner_confirmation }})</template
							>
							· {{ row.nights }} {{ row.nights === 1 ? "night" : "nights" }} ·
							{{ row.reason }}
						</span>
						<span class="tabular-nums">{{
							formatMoney(row.total_cost, row.currency)
						}}</span>
					</li>
				</ul>
			</div>
		</template>
	</section>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import { fetchRelocationsApi, relocateGuestApi } from "@/api/hotel.api";
import ActionBanner from "@/components/hotel/ActionBanner.vue";
import LoadFailed from "@/components/hotel/LoadFailed.vue";
import { useHotelStore } from "@/stores/hotel.store";
import { formatMoney, formatNight } from "@/utils/hotelFormat";
import { useWorkList } from "./useWorkList";

const props = defineProps({ property: { type: String, required: true } });

const hotel = useHotelStore();
const { data, loading, loadError, busy, error, load, run, banner, ask, confirm, cancel } =
	useWorkList(() => fetchRelocationsApi(props.property));

const walking = ref(false);
const form = reactive(emptyForm());

const currency = computed(() => hotel.currentProperty?.currency);
const totalCost = computed(() => (Number(form.roomCost) || 0) + (Number(form.transportCost) || 0));

function emptyForm() {
	return {
		stay: "",
		reason: "Overbooked",
		nights: null,
		partnerProperty: "",
		partnerConfirmation: "",
		partnerContact: "",
		roomCost: 0,
		transportCost: 0,
		transport: "",
		guestCommunication: "",
		reasonNotes: "",
	};
}

function startWalk(stay = "") {
	Object.assign(form, emptyForm(), { stay });
	walking.value = true;
}

async function walk() {
	const stay = data.value.stays.find((row) => row.name === form.stay);
	const answer = await ask({
		title: `Walk ${stay?.lead_guest_name || form.stay} to ${form.partnerProperty}?`,
		message: `The stay is cancelled as Relocated, with no fee and no cancellation message.${
			totalCost.value
				? ` ${formatMoney(
						totalCost.value,
						currency.value
				  )} goes on the relocation house account.`
				: ""
		}`,
		confirmLabel: "Walk the guest",
	});
	if (!answer) return;
	const ok = await run(() => relocateGuestApi(form), "Guest relocated");
	if (ok) walking.value = false;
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
</style>
