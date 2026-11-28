<template>
	<div class="px-6 py-5 max-w-[1600px]">
		<HotelUnavailable v-if="blocked" :message="blocked" />
		<div
			v-else
			class="grid gap-5 lg:grid-cols-[minmax(300px,380px)_minmax(0,1fr)] lg:items-start"
		>
			<!-- Blocks list. On small screens it gives way to the selected block. -->
			<section
				class="space-y-3 lg:sticky lg:top-4"
				:class="{ 'hidden lg:block': selectedId || creating }"
				aria-label="Group blocks"
			>
				<div class="flex items-center gap-2">
					<label class="relative block flex-1">
						<span
							class="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[18px] text-on-surface-variant"
							aria-hidden="true"
							>search</span
						>
						<input
							v-model="search"
							type="search"
							class="w-full rounded-lg border border-outline-variant bg-surface-container-lowest py-2 pl-9 pr-3 text-[13px] text-on-surface"
							placeholder="Search groups"
							aria-label="Search group blocks"
						/>
					</label>
					<button
						v-if="list?.can_manage"
						type="button"
						class="shrink-0 rounded-lg bg-primary text-on-primary px-3 py-2 text-[13px] font-semibold"
						@click="startCreate"
					>
						New block
					</button>
				</div>
				<div class="flex flex-wrap gap-1.5" role="group" aria-label="Filter by status">
					<button
						v-for="option in FILTERS"
						:key="option.key"
						type="button"
						class="rounded-full border px-3 py-1 text-[12px] font-semibold"
						:class="
							filter === option.key
								? 'border-primary bg-primary text-on-primary'
								: 'border-outline-variant bg-surface-container-lowest text-on-surface-variant hover:bg-surface-container'
						"
						:aria-pressed="filter === option.key"
						@click="filter = option.key"
					>
						{{ option.label }}
						<span class="ml-1 opacity-80">{{ list ? counts[option.key] : "–" }}</span>
					</button>
				</div>

				<LoadFailed
					v-if="loadError"
					what="group blocks"
					:reason="loadError"
					:busy="loading"
					@retry="loadList"
				/>
				<p v-else-if="loading && !list" class="text-[13px] text-on-surface-variant">
					Loading…
				</p>
				<p
					v-else-if="list && !list.blocks.length"
					class="text-[13px] text-on-surface-variant"
				>
					No group blocks yet. Open one to hold rooms for a wedding, a conference or a
					tour at an agreed rate until a cutoff date.
				</p>
				<p v-else-if="list && !visible.length" class="text-[13px] text-on-surface-variant">
					No blocks match.
				</p>
				<ul v-else-if="list" class="space-y-2">
					<li v-for="row in visible" :key="row.name">
						<RouterLink
							:to="{ name: 'HotelGroup', params: { blockId: row.name } }"
							class="block rounded-xl border bg-surface-container-lowest px-4 py-3 hover:bg-surface-container"
							:class="
								row.name === selectedId
									? 'border-primary'
									: 'border-outline-variant'
							"
						>
							<span class="flex items-center justify-between gap-2">
								<b class="truncate text-[14px]">{{ row.block_name }}</b>
								<HotelStatusBadge :status="row.status" />
							</span>
							<span class="mt-0.5 block text-[12px] text-on-surface-variant">
								{{ formatNight(row.start_date) }} to
								{{ formatNight(row.end_date) }} · cutoff
								{{ formatNight(row.cutoff_date) }}
							</span>
							<span class="mt-2 flex items-center gap-2 text-[11px]">
								<span
									class="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-container"
									role="progressbar"
									:aria-valuenow="row.pickup_percent"
									aria-valuemin="0"
									aria-valuemax="100"
									:aria-label="`${row.pickup_percent}% picked up`"
								>
									<span
										class="block h-full rounded-full bg-primary"
										:style="{ width: `${Math.min(row.pickup_percent, 100)}%` }"
									/>
								</span>
								<span class="tabular-nums text-on-surface-variant">
									{{ row.picked_up_total }}/{{ row.allotted_total }} room nights
								</span>
							</span>
						</RouterLink>
					</li>
				</ul>
			</section>

			<!-- New block -->
			<section
				v-if="creating"
				class="rounded-xl border border-outline-variant bg-surface-container-lowest p-5 space-y-4"
				aria-label="New group block"
			>
				<div class="flex items-center justify-between gap-2">
					<h2 class="text-[16px] font-semibold">New group block</h2>
					<button
						type="button"
						class="text-[12px] font-semibold text-on-surface-variant"
						@click="creating = false"
					>
						Cancel
					</button>
				</div>
				<p class="text-[12px] text-on-surface-variant">
					It starts as an Inquiry, which holds no rooms. Make it Definite to keep its
					rooms off general sale until the cutoff.
				</p>
				<p v-if="error" class="rounded-lg bg-error-container/40 px-3 py-2 text-[12px]">
					{{ error }}
				</p>
				<form class="space-y-4" @submit.prevent="create">
					<div class="grid gap-3 md:grid-cols-2">
						<label class="label">
							Group name
							<input
								v-model="form.blockName"
								required
								class="field"
								placeholder="Kamau wedding, Leadership Summit…"
							/>
						</label>
						<label class="label">
							Group account (Customer ID)
							<input
								v-model="form.customer"
								class="field"
								placeholder="Needed for a master folio"
							/>
						</label>
						<label class="label">
							First night
							<input
								v-model="form.startDate"
								required
								type="date"
								:min="businessDate"
								class="field"
							/>
						</label>
						<label class="label">
							Departure (morning after the last night)
							<input
								v-model="form.endDate"
								required
								type="date"
								:min="form.startDate"
								class="field"
							/>
						</label>
						<label class="label">
							Group rate plan
							<select v-model="form.ratePlan" required class="field">
								<option
									v-for="plan in list?.rate_plans || []"
									:key="plan.name"
									:value="plan.name"
								>
									{{ plan.rate_plan_name }}
								</option>
							</select>
						</label>
						<label class="label">
							Booking source
							<select v-model="form.bookingSource" required class="field">
								<option
									v-for="source in list?.booking_sources || []"
									:key="source"
									:value="source"
								>
									{{ source }}
								</option>
							</select>
						</label>
						<label class="label">
							Cutoff date
							<input
								v-model="form.cutoffDate"
								required
								type="date"
								:max="form.endDate"
								class="field"
							/>
						</label>
						<label class="label">
							Release policy
							<select v-model="form.releasePolicy" class="field">
								<option value="On Cutoff Date">
									Release everything on the cutoff date
								</option>
								<option value="Rolling">
									Release each night a set time before
								</option>
							</select>
						</label>
						<label v-if="form.releasePolicy === 'Rolling'" class="label">
							Days before each night
							<input
								v-model.number="form.releaseDays"
								type="number"
								min="0"
								class="field"
							/>
						</label>
						<label class="label">
							Charges to the master folio
							<select v-model="form.masterCharges" class="field">
								<option
									v-for="option in MASTER_CHARGES"
									:key="option.value"
									:value="option.value"
								>
									{{ option.label }}
								</option>
							</select>
						</label>
					</div>
					<fieldset class="space-y-2">
						<legend class="text-[12px] text-on-surface-variant">
							Rooms each night, by room type
						</legend>
						<div class="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
							<label
								v-for="type in list?.room_types || []"
								:key="type.name"
								class="flex items-center justify-between gap-3 rounded-lg border border-outline-variant px-3 py-2 text-[13px]"
							>
								<span>{{ type.room_type_name }}</span>
								<input
									v-model.number="form.allotment[type.name]"
									type="number"
									min="0"
									class="w-20 rounded-lg border border-outline-variant px-2 py-1 text-right"
									:aria-label="`${type.room_type_name} rooms each night`"
								/>
							</label>
						</div>
					</fieldset>
					<label class="flex items-start gap-2 text-[13px]">
						<input v-model="form.deductsInventory" type="checkbox" class="mt-0.5" />
						<span>
							A Tentative block already holds its rooms
							<span class="block text-[12px] text-on-surface-variant">
								Otherwise only a Definite block keeps its rooms off general sale.
							</span>
						</span>
					</label>
					<div class="flex justify-end">
						<button
							type="submit"
							class="rounded-lg bg-primary text-on-primary px-4 py-2 text-[13px] font-semibold disabled:opacity-50"
							:disabled="busy || !formValid"
						>
							Create block
						</button>
					</div>
				</form>
			</section>

			<!-- The selected block -->
			<section
				v-else-if="selectedId"
				class="space-y-4"
				:aria-label="detail ? detail.block.block_name : 'Group block'"
			>
				<RouterLink
					:to="{ name: 'HotelGroups' }"
					class="text-[12px] font-semibold text-primary lg:hidden"
					>← All groups</RouterLink
				>
				<LoadFailed
					v-if="detailError"
					what="this group block"
					:reason="detailError"
					:busy="loadingDetail"
					@retry="loadDetail"
				/>
				<p v-else-if="!detail" class="text-[13px] text-on-surface-variant">Loading…</p>
				<template v-else>
					<header
						class="rounded-xl border border-outline-variant bg-surface-container-lowest p-4 space-y-3"
					>
						<div class="flex flex-wrap items-start justify-between gap-3">
							<div class="min-w-0">
								<div class="flex items-center gap-3">
									<h1 class="truncate text-[20px] font-semibold">
										{{ block.block_name }}
									</h1>
									<HotelStatusBadge :status="block.status" />
								</div>
								<p class="text-[13px] text-on-surface-variant">
									{{ block.name }} · {{ formatNight(block.start_date) }} to
									{{ formatNight(block.end_date) }} · {{ detail.rate_plan_name }}
									<template v-if="detail.customer_name">
										· {{ detail.customer_name }}</template
									>
								</p>
								<p class="text-[12px] text-on-surface-variant">
									Cutoff {{ formatNight(block.cutoff_date) }} ·
									{{
										block.release_policy === "Rolling"
											? `each night released ${block.release_days} day(s) before`
											: "everything unpicked released on the cutoff date"
									}}
									<template v-if="!detail.holds_rooms">
										· holds no rooms yet</template
									>
								</p>
							</div>
							<div class="flex flex-wrap gap-2">
								<button
									v-for="status in actions.statuses"
									:key="status"
									type="button"
									class="rounded-lg px-3 py-1.5 text-[12px] font-semibold disabled:opacity-50"
									:class="
										status === 'Definite'
											? 'bg-primary text-on-primary'
											: 'border border-outline-variant'
									"
									:disabled="busy"
									@click="changeStatus(status)"
								>
									{{ STATUS_LABELS[status] }}
								</button>
								<button
									v-if="actions.can_release"
									type="button"
									class="rounded-lg border border-outline-variant px-3 py-1.5 text-[12px] font-semibold disabled:opacity-50"
									:disabled="busy"
									@click="releaseNow"
								>
									Release unpicked rooms
								</button>
								<button
									v-if="actions.can_cancel"
									type="button"
									class="rounded-lg border border-error px-3 py-1.5 text-[12px] font-semibold text-error disabled:opacity-50"
									:disabled="busy"
									@click="cancelBlock"
								>
									Cancel block
								</button>
							</div>
						</div>
						<dl class="grid grid-cols-2 gap-3 sm:grid-cols-4">
							<div class="rounded-lg bg-surface-container px-3 py-2">
								<dt class="text-[11px] text-on-surface-variant">Allotted</dt>
								<dd class="text-[16px] font-semibold tabular-nums">
									{{ block.allotted_total }} room nights
								</dd>
							</div>
							<div class="rounded-lg bg-surface-container px-3 py-2">
								<dt class="text-[11px] text-on-surface-variant">Picked up</dt>
								<dd class="text-[16px] font-semibold tabular-nums">
									{{ block.picked_up_total }} · {{ detail.pickup_percent }}%
								</dd>
							</div>
							<div class="rounded-lg bg-surface-container px-3 py-2">
								<dt class="text-[11px] text-on-surface-variant">Released</dt>
								<dd class="text-[16px] font-semibold tabular-nums">
									{{ block.released_total }}
								</dd>
							</div>
							<div class="rounded-lg bg-surface-container px-3 py-2">
								<dt class="text-[11px] text-on-surface-variant">Stays</dt>
								<dd class="text-[16px] font-semibold tabular-nums">
									{{ activeStays.length }}
								</dd>
							</div>
						</dl>
					</header>

					<ActionBanner
						:banner="banner"
						:busy="busy"
						@confirm="confirmBanner"
						@cancel="cancelBanner"
					/>
					<p v-if="error" class="rounded-lg bg-error-container/40 px-4 py-3 text-[13px]">
						{{ error }}
					</p>

					<div class="flex gap-1 border-b border-outline-variant" role="tablist">
						<button
							v-for="option in TABS"
							:key="option.key"
							type="button"
							role="tab"
							class="-mb-px border-b-2 px-3 py-2 text-[13px] font-semibold"
							:class="
								tab === option.key
									? 'border-primary text-primary'
									: 'border-transparent text-on-surface-variant'
							"
							:aria-selected="tab === option.key"
							@click="tab = option.key"
						>
							{{ option.label }}
						</button>
					</div>

					<!-- Allotment and pickup per night -->
					<section v-if="tab === 'allotment'" class="space-y-3" aria-label="Allotment">
						<div class="flex flex-wrap items-center justify-between gap-2">
							<p class="text-[12px] text-on-surface-variant">
								Each night shows rooms picked up out of those allotted. Unpicked
								rooms stay off general sale until they are released.
							</p>
							<button
								v-if="actions.can_edit && !editing"
								type="button"
								class="rounded-lg border border-outline-variant px-3 py-1.5 text-[12px] font-semibold"
								@click="startEditing"
							>
								Change allotment
							</button>
						</div>
						<p v-if="!detail.grid.length" class="text-[13px] text-on-surface-variant">
							No rooms allotted yet.
						</p>
						<div
							v-else
							class="overflow-x-auto rounded-xl border border-outline-variant bg-surface-container-lowest"
						>
							<table class="w-full text-[12px]">
								<thead>
									<tr
										class="border-b border-outline-variant text-on-surface-variant"
									>
										<th
											class="sticky left-0 bg-surface-container-lowest px-3 py-2 text-left font-semibold"
										>
											Room type
										</th>
										<th
											v-for="night in nights"
											:key="night"
											class="whitespace-nowrap px-2 py-2 text-center font-semibold"
										>
											{{ shortNight(night) }}
										</th>
									</tr>
								</thead>
								<tbody>
									<tr
										v-for="row in detail.grid"
										:key="row.room_type"
										class="border-b border-outline-variant last:border-0"
									>
										<th
											class="sticky left-0 bg-surface-container-lowest px-3 py-2 text-left font-semibold"
											scope="row"
										>
											{{ row.room_type_name }}
										</th>
										<td
											v-for="night in nights"
											:key="night"
											class="px-2 py-2 text-center tabular-nums"
											:class="{
												'bg-surface-container': cell(row, night)
													?.release_done,
											}"
										>
											<template v-if="editing">
												<input
													v-model.number="
														edits[`${row.room_type}|${night}`]
													"
													type="number"
													min="0"
													class="w-14 rounded border border-outline-variant px-1 py-0.5 text-right"
													:disabled="cell(row, night)?.release_done"
													:aria-label="`${
														row.room_type_name
													} on ${formatNight(night)}`"
												/>
											</template>
											<template v-else-if="cell(row, night)">
												<span class="block font-semibold">
													{{ cell(row, night).picked_up }}/{{
														cell(row, night).allotted
													}}
												</span>
												<span
													class="block text-[10px] text-on-surface-variant"
												>
													<template v-if="cell(row, night).release_done">
														released {{ cell(row, night).released }}
													</template>
													<template v-else
														>{{
															cell(row, night).unpicked
														}}
														left</template
													>
												</span>
											</template>
											<span v-else class="text-on-surface-variant">–</span>
										</td>
									</tr>
								</tbody>
							</table>
						</div>
						<div v-if="editing" class="space-y-3 rounded-xl border border-primary p-4">
							<div class="flex flex-wrap items-end gap-3">
								<label class="label">
									Add a room type
									<select v-model="addType.roomType" class="field">
										<option value="">Choose…</option>
										<option
											v-for="type in missingTypes"
											:key="type.name"
											:value="type.name"
										>
											{{ type.room_type_name }}
										</option>
									</select>
								</label>
								<label class="label">
									Rooms each night
									<input
										v-model.number="addType.rooms"
										type="number"
										min="0"
										class="field w-24"
									/>
								</label>
							</div>
							<div class="flex justify-end gap-2">
								<button
									type="button"
									class="px-3 py-1.5 text-[12px] font-semibold text-on-surface-variant"
									@click="editing = false"
								>
									Discard
								</button>
								<button
									type="button"
									class="rounded-lg bg-primary text-on-primary px-3 py-1.5 text-[12px] font-semibold disabled:opacity-50"
									:disabled="busy"
									@click="saveAllotment"
								>
									Save allotment
								</button>
							</div>
						</div>
					</section>

					<!-- Stays booked from the block -->
					<section v-if="tab === 'stays'" class="space-y-3" aria-label="Stays">
						<form
							v-if="actions.can_book"
							class="space-y-3 rounded-xl border border-outline-variant bg-surface-container-lowest p-4"
							@submit.prevent="bookStay"
						>
							<h2 class="text-[14px] font-semibold">Book a stay from the block</h2>
							<GuestPicker v-model="booking.guest" />
							<div class="grid gap-3 grid-cols-2 sm:grid-cols-4">
								<label class="label">
									Room type
									<select v-model="booking.roomType" required class="field">
										<option
											v-for="row in detail.grid"
											:key="row.room_type"
											:value="row.room_type"
										>
											{{ row.room_type_name }}
										</option>
									</select>
								</label>
								<label class="label">
									Arrives
									<input
										v-model="booking.arrival"
										required
										type="date"
										class="field"
									/>
								</label>
								<label class="label">
									Leaves
									<input
										v-model="booking.departure"
										required
										type="date"
										:min="booking.arrival"
										class="field"
									/>
								</label>
								<label class="label">
									Adults
									<input
										v-model.number="booking.adults"
										type="number"
										min="1"
										class="field"
									/>
								</label>
							</div>
							<label v-if="actions.can_book_beyond" class="label block">
								Beyond the allotment (manager): why the block's rooms aren't enough
								<input
									v-model="booking.overrideReason"
									class="field"
									placeholder="Leave empty to book only from the block's rooms"
								/>
							</label>
							<div class="flex justify-end">
								<button
									type="submit"
									class="rounded-lg bg-primary text-on-primary px-4 py-2 text-[13px] font-semibold disabled:opacity-50"
									:disabled="busy || !bookingValid"
								>
									Hold the stay
								</button>
							</div>
						</form>
						<p
							v-else-if="block.status !== 'Definite'"
							class="text-[12px] text-on-surface-variant"
						>
							Stays are booked from a Definite block.
						</p>

						<p v-if="!detail.stays.length" class="text-[13px] text-on-surface-variant">
							No stays booked from the block yet.
						</p>
						<ul v-else class="space-y-1">
							<li v-for="stay in detail.stays" :key="stay.name">
								<RouterLink
									:to="{ name: 'HotelStay', params: { stayId: stay.name } }"
									class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-outline-variant bg-surface-container-lowest px-3 py-2 text-[13px] hover:bg-surface-container"
								>
									<span class="min-w-0">
										<b>{{ stay.lead_guest_name }}</b>
										<span class="text-on-surface-variant">
											· {{ stay.room_type_name }} ·
											{{ formatNight(stay.arrival_date) }} to
											{{ formatNight(stay.departure_date) }}</span
										>
										<span
											v-if="stay.block_overflow_reason"
											class="ml-1 rounded bg-tertiary-container px-1.5 py-0.5 text-[10px] font-semibold text-on-tertiary-container"
											:title="stay.block_overflow_reason"
											>beyond the block</span
										>
									</span>
									<span class="flex items-center gap-3">
										<span class="tabular-nums">{{
											formatMoney(stay.total_amount, stay.currency)
										}}</span>
										<HotelStatusBadge :status="stay.status" />
									</span>
								</RouterLink>
							</li>
						</ul>
					</section>

					<!-- The group's guest list, loaded in one go -->
					<RoomingListPanel
						v-if="tab === 'rooming'"
						:block="block.name"
						:can-book="actions.can_book"
						:can-book-beyond="actions.can_book_beyond"
						@loaded="onRoomingLoaded"
					/>

					<!-- The group's master folio -->
					<section v-if="tab === 'folio'" class="space-y-3" aria-label="Master folio">
						<div
							class="flex flex-wrap items-end justify-between gap-3 rounded-xl border border-outline-variant bg-surface-container-lowest p-4"
						>
							<label class="label">
								Each stay sends to the master folio
								<select
									:value="block.master_charges"
									class="field"
									:disabled="!actions.can_edit || busy"
									@change="setMasterCharges($event.target.value)"
								>
									<option
										v-for="option in MASTER_CHARGES"
										:key="option.value"
										:value="option.value"
									>
										{{ option.label }}
									</option>
								</select>
							</label>
							<button
								v-if="actions.can_open_master_folio"
								type="button"
								class="rounded-lg bg-primary text-on-primary px-4 py-2 text-[13px] font-semibold disabled:opacity-50"
								:disabled="busy"
								@click="openMasterFolio"
							>
								Open the master folio
							</button>
						</div>
						<p v-if="!block.master_folio" class="text-[13px] text-on-surface-variant">
							No master folio yet. Open one to bill the group's account for the
							charges its stays send to it; everything else stays on each guest's own
							folio.
						</p>
						<FolioWorkspace
							v-else
							:key="block.master_folio"
							embedded
							@changed="loadDetail"
						/>
					</section>
				</template>
			</section>

			<section
				v-else
				class="hidden min-h-[320px] flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-outline-variant text-center lg:flex"
			>
				<span class="material-symbols-outlined text-[32px] text-on-surface-variant"
					>groups</span
				>
				<p class="text-[13px] text-on-surface-variant">
					Pick a group to see its rooms, pickup and stays.
				</p>
			</section>
		</div>
	</div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
	bookFromGroupBlockApi,
	createGroupBlockApi,
	fetchGroupBlockApi,
	fetchGroupBlocksApi,
	hotelErrorMessage,
	openGroupMasterFolioApi,
	releaseGroupBlockApi,
	setGroupBlockAllotmentApi,
	setGroupBlockStatusApi,
	updateGroupBlockApi,
} from "@/api/hotel.api";
import ActionBanner from "@/components/hotel/ActionBanner.vue";
import GuestPicker from "@/components/hotel/GuestPicker.vue";
import HotelStatusBadge from "@/components/hotel/HotelStatusBadge.vue";
import HotelUnavailable from "@/components/hotel/HotelUnavailable.vue";
import LoadFailed from "@/components/hotel/LoadFailed.vue";
import RoomingListPanel from "@/components/hotel/RoomingListPanel.vue";
import { useActionBanner } from "@/composables/hotel/useActionBanner";
import FolioWorkspace from "@/pages/hotel/FolioWorkspace.vue";
import { useHotelStore } from "@/stores/hotel.store";
import { addDays, formatMoney, formatNight } from "@/utils/hotelFormat";

// Group blocks (R2-2): rooms held for a group at an agreed rate until a cutoff. The server checks
// everything again and moves rooms between the block and general sale under the inventory lock.
const FILTERS = [
	{ key: "active", label: "Active", statuses: ["Inquiry", "Tentative", "Definite"] },
	{ key: "past", label: "Released and past", statuses: ["Released", "Actualized"] },
	{ key: "cancelled", label: "Cancelled", statuses: ["Cancelled"] },
	{ key: "all", label: "All", statuses: null },
];
const TABS = [
	{ key: "allotment", label: "Allotment" },
	{ key: "stays", label: "Stays" },
	{ key: "rooming", label: "Rooming list" },
	{ key: "folio", label: "Master folio" },
];
const STATUS_LABELS = {
	Inquiry: "Back to inquiry",
	Tentative: "Mark tentative",
	Definite: "Make definite",
};
const MASTER_CHARGES = [
	{ value: "None", label: "Nothing: each guest pays their own folio" },
	{ value: "Room Charges", label: "Room charges" },
	{ value: "All Charges", label: "All charges" },
];

const route = useRoute();
const router = useRouter();
const hotel = useHotelStore();
const { banner, ask, notify, confirm: confirmBanner, cancel: cancelBanner } = useActionBanner();

const list = ref(null);
const loading = ref(false);
const loadError = ref("");
const detail = ref(null);
const loadingDetail = ref(false);
const detailError = ref("");
const busy = ref(false);
const error = ref("");
const search = ref("");
const filter = ref("active");
const creating = ref(false);
const tab = ref("allotment");
const editing = ref(false);
const edits = reactive({});
const addType = reactive({ roomType: "", rooms: 0 });
const form = reactive(emptyForm());
const booking = reactive(emptyBooking());

const selectedId = computed(() => route.params.blockId || null);
const block = computed(() => detail.value?.block || {});
const actions = computed(() => detail.value?.actions || {});
const businessDate = computed(() => list.value?.business_date || "");
const blocked = computed(() => {
	if (hotel.error) return hotel.error;
	if (!hotel.loaded) return "";
	if (!hotel.enabled) return "Hospitality is not enabled on this site.";
	if (!hotel.properties.length) return "You don't have access to any active hotel property.";
	return "";
});

const matching = computed(() => {
	const text = search.value.trim().toLowerCase();
	const blocks = list.value?.blocks || [];
	if (!text) return blocks;
	return blocks.filter((row) =>
		[row.block_name, row.name, row.customer]
			.filter(Boolean)
			.some((value) => value.toLowerCase().includes(text))
	);
});
const counts = computed(() =>
	Object.fromEntries(
		FILTERS.map((option) => [
			option.key,
			option.statuses
				? matching.value.filter((row) => option.statuses.includes(row.status)).length
				: matching.value.length,
		])
	)
);
const visible = computed(() => {
	const statuses = FILTERS.find((option) => option.key === filter.value)?.statuses;
	return statuses
		? matching.value.filter((row) => statuses.includes(row.status))
		: matching.value;
});

const nights = computed(() => {
	if (!detail.value) return [];
	const result = [];
	for (
		let night = block.value.start_date;
		night < block.value.end_date;
		night = addDays(night, 1)
	) {
		result.push(night);
	}
	return result;
});
const cells = computed(() => {
	const map = {};
	(detail.value?.grid || []).forEach((row) =>
		row.nights.forEach((night) => (map[`${row.room_type}|${night.date}`] = night))
	);
	return map;
});
const cell = (row, night) => cells.value[`${row.room_type}|${night}`];
const missingTypes = computed(() =>
	(list.value?.room_types || []).filter(
		(type) => !(detail.value?.grid || []).some((row) => row.room_type === type.name)
	)
);
const activeStays = computed(() =>
	(detail.value?.stays || []).filter(
		(stay) => !["Cancelled", "No Show", "Expired"].includes(stay.status)
	)
);

const formValid = computed(
	() =>
		form.blockName.trim() &&
		form.startDate &&
		form.endDate > form.startDate &&
		form.cutoffDate &&
		form.cutoffDate < form.endDate &&
		form.ratePlan &&
		form.bookingSource
);
const bookingValid = computed(
	() =>
		booking.guest &&
		booking.roomType &&
		booking.arrival &&
		booking.departure > booking.arrival &&
		booking.adults >= 1
);

function emptyForm() {
	return {
		blockName: "",
		customer: "",
		startDate: "",
		endDate: "",
		cutoffDate: "",
		ratePlan: "",
		bookingSource: "",
		releasePolicy: "On Cutoff Date",
		releaseDays: 7,
		masterCharges: "None",
		deductsInventory: false,
		allotment: {},
	};
}

function emptyBooking() {
	return {
		guest: null,
		roomType: "",
		arrival: "",
		departure: "",
		adults: 1,
		overrideReason: "",
	};
}

const shortNight = (night) =>
	new Date(`${night}T00:00:00`).toLocaleDateString(undefined, {
		day: "numeric",
		month: "short",
	});

function startCreate() {
	Object.assign(form, emptyForm());
	form.ratePlan = list.value?.rate_plans?.[0]?.name || "";
	form.bookingSource = list.value?.booking_sources?.[0] || "";
	creating.value = true;
	error.value = "";
}

function resetBooking() {
	Object.assign(booking, emptyBooking(), {
		roomType: detail.value?.grid?.[0]?.room_type || "",
		arrival: block.value.start_date || "",
		departure: block.value.end_date || "",
	});
}

function startEditing() {
	Object.keys(edits).forEach((key) => delete edits[key]);
	Object.entries(cells.value).forEach(([key, night]) => (edits[key] = night.allotted));
	Object.assign(addType, { roomType: "", rooms: 0 });
	editing.value = true;
}

async function loadList() {
	if (!hotel.property) return;
	loading.value = true;
	try {
		list.value = await fetchGroupBlocksApi(hotel.property);
		loadError.value = "";
	} catch (e) {
		loadError.value = hotelErrorMessage(e);
	} finally {
		loading.value = false;
	}
}

async function loadDetail() {
	if (!selectedId.value) {
		detail.value = null;
		return;
	}
	loadingDetail.value = true;
	try {
		detail.value = await fetchGroupBlockApi(selectedId.value);
		detailError.value = "";
		if (!booking.roomType) resetBooking();
	} catch (e) {
		detailError.value = hotelErrorMessage(e);
	} finally {
		loadingDetail.value = false;
	}
}

async function run(command, done) {
	busy.value = true;
	error.value = "";
	try {
		const result = await command();
		if (result?.block?.name) detail.value = result;
		loadList();
		if (done) notify({ title: done });
		return result || true;
	} catch (e) {
		error.value = hotelErrorMessage(e);
		return null;
	} finally {
		busy.value = false;
	}
}

async function create() {
	const allotment = Object.fromEntries(
		Object.entries(form.allotment).filter(([, rooms]) => Number(rooms) > 0)
	);
	const result = await run(() =>
		createGroupBlockApi({
			property: hotel.property,
			blockName: form.blockName.trim(),
			startDate: form.startDate,
			endDate: form.endDate,
			ratePlan: form.ratePlan,
			cutoffDate: form.cutoffDate,
			bookingSource: form.bookingSource,
			allotment,
			details: {
				customer: form.customer.trim() || null,
				release_policy: form.releasePolicy,
				release_days: form.releasePolicy === "Rolling" ? form.releaseDays : 0,
				master_charges: form.masterCharges,
				deducts_inventory: form.deductsInventory ? 1 : 0,
			},
		})
	);
	if (!result) return;
	creating.value = false;
	filter.value = "active";
	router.push({ name: "HotelGroup", params: { blockId: result.block.name } });
}

async function changeStatus(status) {
	const answer = await ask({
		title: `${STATUS_LABELS[status]}?`,
		message:
			status === "Definite"
				? "Its unpicked rooms come off general sale now, if they are free on every night."
				: status === "Tentative"
				? "It stays a negotiation."
				: "It holds no rooms while it is an inquiry.",
		confirmLabel: STATUS_LABELS[status],
		tone: "info",
	});
	if (answer)
		run(() => setGroupBlockStatusApi(block.value.name, status), `The block is ${status}`);
}

async function releaseNow() {
	const answer = await ask({
		title: "Release the unpicked rooms now?",
		message:
			"Every room the group hasn't booked goes back on general sale. Stays already booked keep their rooms.",
		reasonLabel: "Why release before the cutoff?",
		confirmLabel: "Release",
		tone: "warning",
	});
	if (answer)
		run(
			() => releaseGroupBlockApi(block.value.name, answer.reason),
			"Unpicked rooms released"
		);
}

async function cancelBlock() {
	const answer = await ask({
		title: `Cancel ${block.value.block_name}?`,
		message:
			"Its unpicked rooms go back on sale. Stays already booked from it are not cancelled.",
		reasonLabel: "Why is the block cancelled?",
		confirmLabel: "Cancel block",
		tone: "danger",
	});
	if (answer)
		run(
			() => setGroupBlockStatusApi(block.value.name, "Cancelled", answer.reason),
			"Block cancelled"
		);
}

async function saveAllotment() {
	const rows = [];
	Object.entries(edits).forEach(([key, allotted]) => {
		const [roomType, night] = key.split("|");
		if (Number(allotted ?? 0) !== Number(cells.value[key]?.allotted ?? 0)) {
			rows.push({ room_type: roomType, block_date: night, allotted: Number(allotted) || 0 });
		}
	});
	if (addType.roomType && addType.rooms > 0) {
		rows.push({ room_type: addType.roomType, allotted: addType.rooms });
	}
	if (!rows.length) {
		editing.value = false;
		return;
	}
	const result = await run(
		() => setGroupBlockAllotmentApi(block.value.name, rows),
		"Allotment saved"
	);
	if (result) editing.value = false;
}

async function bookStay() {
	const result = await run(
		() =>
			bookFromGroupBlockApi(
				block.value.name,
				[
					{
						room_type: booking.roomType,
						arrival: booking.arrival,
						departure: booking.departure,
						lead_guest: booking.guest.name,
						adults: booking.adults,
					},
				],
				booking.overrideReason.trim()
			),
		"Stay held from the block"
	);
	if (result?.block) {
		detail.value = result.block;
		resetBooking();
	}
}

async function setMasterCharges(value) {
	await run(
		() => updateGroupBlockApi(block.value.name, { master_charges: value }),
		"Master folio routing changed"
	);
}

function onRoomingLoaded(summary) {
	if (summary) detail.value = summary;
	loadList();
}

async function openMasterFolio() {
	await run(() => openGroupMasterFolioApi(block.value.name), "Master folio opened");
}

watch(selectedId, () => {
	creating.value = false;
	editing.value = false;
	tab.value = "allotment";
	detail.value = null;
	booking.roomType = "";
	error.value = "";
	loadDetail();
});

onMounted(async () => {
	await hotel.load();
	loadList();
	loadDetail();
});
watch(
	() => hotel.property,
	() => loadList()
);
</script>

<style scoped>
.label {
	@apply text-[12px] text-on-surface-variant;
}
.field {
	@apply mt-1 block w-full rounded-lg border border-outline-variant bg-surface-container-lowest px-3 py-2 text-[13px] text-on-surface;
}
</style>
