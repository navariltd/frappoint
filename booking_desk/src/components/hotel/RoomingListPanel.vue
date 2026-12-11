<template>
	<section class="space-y-3" aria-label="Rooming list">
		<div
			class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-outline-variant bg-surface-container-lowest p-4"
		>
			<div class="min-w-0 space-y-1">
				<h2 class="text-[14px] font-semibold">Rooming list</h2>
				<p class="text-[12px] text-on-surface-variant">
					One row per guest. Guests who share a room name the Reference of the guest the
					room is booked for; loading again updates guests by their Reference.
				</p>
			</div>
			<div class="flex flex-wrap gap-2">
				<button
					type="button"
					class="rounded-lg border border-outline-variant px-3 py-1.5 text-[12px] font-semibold"
					@click="downloadTemplate"
				>
					Download template
				</button>
				<label
					class="cursor-pointer rounded-lg bg-primary text-on-primary px-3 py-1.5 text-[12px] font-semibold"
					:class="{ 'opacity-50 pointer-events-none': busy }"
				>
					Upload CSV or Excel
					<input type="file" accept=".csv,.xlsx" class="sr-only" @change="upload" />
				</label>
				<button
					type="button"
					class="rounded-lg border border-outline-variant px-3 py-1.5 text-[12px] font-semibold"
					@click="addRow"
				>
					Add a guest
				</button>
			</div>
		</div>

		<p v-if="error" class="rounded-lg bg-error-container/40 px-4 py-3 text-[13px]">
			{{ error }}
		</p>
		<p
			v-if="done"
			class="rounded-lg bg-secondary-container px-4 py-3 text-[13px] text-on-secondary-container"
		>
			{{ done }}
		</p>

		<template v-if="rows.length">
			<div class="flex flex-wrap items-center gap-3 text-[12px]">
				<span class="font-semibold">{{ rows.length }} guest(s)</span>
				<span v-if="result" :class="result.ok ? 'text-on-surface-variant' : 'text-error'">
					{{
						result.ok
							? `Ready: ${result.new_stays} new stay(s)`
							: `${result.errors} row(s) to correct`
					}}
				</span>
				<span v-if="result && result.not_in_list.length" class="text-on-surface-variant">
					· {{ result.not_in_list.length }} guest(s) in the block aren't on this list
					(they stay as they are)
				</span>
			</div>
			<div
				class="overflow-x-auto rounded-xl border border-outline-variant bg-surface-container-lowest"
			>
				<table class="w-full text-[12px]">
					<thead>
						<tr
							class="border-b border-outline-variant text-left text-on-surface-variant"
						>
							<th
								v-for="column in COLUMNS"
								:key="column.field"
								class="px-2 py-2 font-semibold"
							>
								{{ column.label }}
							</th>
							<th class="px-2 py-2 font-semibold">Result</th>
							<th class="px-2 py-2"><span class="sr-only">Remove</span></th>
						</tr>
					</thead>
					<tbody>
						<tr
							v-for="(item, index) in rows"
							:key="index"
							class="border-b border-outline-variant align-top last:border-0"
							:class="{
								'bg-error-container/20': outcome(index) && !outcome(index).ok,
							}"
						>
							<td v-for="column in COLUMNS" :key="column.field" class="px-1 py-1">
								<select
									v-if="column.options"
									v-model="item[column.field]"
									class="cell"
									:aria-label="`${column.label}, line ${index + 1}`"
								>
									<option
										v-for="option in column.options"
										:key="option"
										:value="option"
									>
										{{ option || "—" }}
									</option>
								</select>
								<input
									v-else
									v-model="item[column.field]"
									:type="column.type || 'text'"
									class="cell"
									:class="column.width"
									:aria-label="`${column.label}, line ${index + 1}`"
								/>
							</td>
							<td class="min-w-[200px] px-2 py-1">
								<template v-if="outcome(index)">
									<span
										v-for="message in outcome(index).errors"
										:key="message"
										class="block text-error"
										>{{ message }}</span
									>
									<span
										v-for="message in outcome(index).warnings"
										:key="message"
										class="block text-on-tertiary-container"
										>{{ message }}</span
									>
									<span
										v-if="outcome(index).ok"
										class="block text-on-surface-variant"
										>{{ outcome(index).actions.join(" · ")
										}}<template v-if="outcome(index).matched">
											· matches {{ outcome(index).matched }}</template
										></span
									>
								</template>
								<span v-else class="text-on-surface-variant">Not checked yet</span>
							</td>
							<td class="px-1 py-1">
								<button
									type="button"
									class="material-symbols-outlined text-[18px] text-on-surface-variant"
									:aria-label="`Remove line ${index + 1}`"
									@click="removeRow(index)"
								>
									close
								</button>
							</td>
						</tr>
					</tbody>
				</table>
			</div>

			<label
				v-if="result?.needs_override && canBookBeyond"
				class="block text-[12px] text-on-surface-variant"
			>
				Beyond the block's allotment (manager): why the block's rooms aren't enough
				<input
					v-model="overrideReason"
					class="mt-1 block w-full rounded-lg border border-outline-variant bg-surface-container-lowest px-3 py-2 text-[13px]"
				/>
			</label>
			<div class="flex flex-wrap justify-end gap-2">
				<button
					type="button"
					class="rounded-lg border border-outline-variant px-3 py-1.5 text-[12px] font-semibold disabled:opacity-50"
					:disabled="busy"
					@click="check"
				>
					Check the list
				</button>
				<button
					v-if="result && !result.ok && result.errors < rows.length"
					type="button"
					class="rounded-lg border border-primary px-3 py-1.5 text-[12px] font-semibold text-primary disabled:opacity-50"
					:disabled="busy || !fresh || !canBook"
					@click="load(true)"
				>
					Load the rows that pass
				</button>
				<button
					type="button"
					class="rounded-lg bg-primary text-on-primary px-3 py-1.5 text-[12px] font-semibold disabled:opacity-50"
					:disabled="busy || !fresh || !result?.ok || !canBook"
					@click="load(false)"
				>
					Load the list
				</button>
			</div>
		</template>
		<p v-else class="text-[13px] text-on-surface-variant">
			Upload the group's list, or add guests one by one, then check it before loading.
		</p>
	</section>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import {
	applyRoomingListApi,
	hotelErrorMessage,
	previewRoomingListApi,
	roomingListTemplateApi,
} from "@/api/hotel.api";

// A group's guests loaded into its block (R2-3). The server checks every row first and loads the
// list in one transaction; this grid only collects the rows and shows what the check found.
const props = defineProps({
	block: { type: String, required: true },
	canBook: { type: Boolean, default: false },
	canBookBeyond: { type: Boolean, default: false },
});
const emit = defineEmits(["loaded"]);

const BILLING = ["", "Guest Pays", "Room Charges to Group", "All Charges to Group"];
const COLUMNS = [
	{ field: "reference", label: "Reference", width: "w-20" },
	{ field: "first_name", label: "First name", width: "w-24" },
	{ field: "last_name", label: "Last name", width: "w-24" },
	{ field: "email", label: "Email", width: "w-40" },
	{ field: "phone", label: "Phone", width: "w-28" },
	{ field: "room_type", label: "Room type", width: "w-24" },
	{ field: "arrival", label: "Arrives", type: "date" },
	{ field: "departure", label: "Leaves", type: "date" },
	{ field: "age_category", label: "Age", options: ["Adult", "Child", "Infant"] },
	{ field: "share_with", label: "Shares with", width: "w-20" },
	{ field: "separate_bill", label: "Own bill", options: ["", "Yes"] },
	{ field: "billing", label: "Billing", options: BILLING },
];
const BILLING_LABELS = {
	"Guest Pays": "Guest Pays",
	"Room Charges": "Room Charges to Group",
	"All Charges": "All Charges to Group",
};

const rows = ref([]);
const result = ref(null);
// The rows as they were checked: an edit needs another check before loading.
const checkedRows = ref("");
const fresh = computed(
	() =>
		Boolean(checkedRows.value) &&
		checkedRows.value === JSON.stringify(rows.value.map(cleanRow))
);
const busy = ref(false);
const error = ref("");
const done = ref("");
const overrideReason = ref("");

const outcome = (index) => result.value?.rows?.[index] || null;

function normalise(item) {
	return {
		reference: item.reference || "",
		first_name: item.first_name || "",
		last_name: item.last_name || "",
		email: item.email || "",
		phone: item.phone || "",
		room_type: item.room_type || "",
		arrival: item.arrival ? String(item.arrival).slice(0, 10) : "",
		departure: item.departure ? String(item.departure).slice(0, 10) : "",
		age_category: item.age_category || "Adult",
		child_age: item.child_age || "",
		share_with: item.share_with || "",
		separate_bill: ["yes", "y", "true", "1"].includes(
			String(item.separate_bill || "").toLowerCase()
		)
			? "Yes"
			: "",
		billing: BILLING_LABELS[item.billing] || item.billing || "",
		notes: item.notes || "",
	};
}

function addRow() {
	rows.value.push(
		normalise({ reference: `R-${String(rows.value.length + 1).padStart(3, "0")}` })
	);
}

function removeRow(index) {
	rows.value.splice(index, 1);
	result.value = null;
}

async function downloadTemplate() {
	try {
		const csv = await roomingListTemplateApi();
		const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
		const link = Object.assign(document.createElement("a"), {
			href: url,
			download: "rooming-list.csv",
		});
		link.click();
		URL.revokeObjectURL(url);
	} catch (e) {
		error.value = hotelErrorMessage(e);
	}
}

function readFile(file) {
	return new Promise((resolve, reject) => {
		const reader = new FileReader();
		reader.onload = () => resolve(reader.result);
		reader.onerror = () => reject(reader.error);
		reader.readAsDataURL(file);
	});
}

async function upload(event) {
	const file = event.target.files?.[0];
	event.target.value = "";
	if (!file) return;
	await run(async () => {
		const content = await readFile(file);
		const checked = await previewRoomingListApi(props.block, { filename: file.name, content });
		rows.value = (checked.input || []).map(normalise);
		show(checked);
	});
}

async function check() {
	await run(async () =>
		show(await previewRoomingListApi(props.block, { rows: rows.value.map(cleanRow) }))
	);
}

async function load(placeValidOnly) {
	await run(async () => {
		const loaded = await applyRoomingListApi(props.block, rows.value.map(cleanRow), {
			placeValidOnly,
			overrideReason: overrideReason.value.trim(),
		});
		if (!loaded.applied) {
			show(loaded);
			return;
		}
		const left = (loaded.to_correct || []).map((item) => item.line - 1);
		done.value = `${loaded.placed} guest(s) loaded.${
			left.length ? ` ${left.length} row(s) left to correct below.` : ""
		}`;
		// Keep only the rows still to correct, so loading again doesn't touch the others.
		rows.value = rows.value.filter((_, index) => left.includes(index));
		result.value = left.length
			? { ...loaded, rows: loaded.rows.filter((_, index) => left.includes(index)) }
			: null;
		// What is left was checked by this load: it can be corrected and checked again.
		checkedRows.value = "";
		overrideReason.value = "";
		emit("loaded", loaded.summary);
	});
}

function show(checked) {
	result.value = checked;
	checkedRows.value = JSON.stringify(rows.value.map(cleanRow));
}

function cleanRow(item) {
	return Object.fromEntries(
		Object.entries(item).filter(([, value]) => value !== "" && value != null)
	);
}

async function run(command) {
	busy.value = true;
	error.value = "";
	done.value = "";
	try {
		await command();
	} catch (e) {
		error.value = hotelErrorMessage(e);
	} finally {
		busy.value = false;
	}
}

watch(
	() => props.block,
	() => {
		rows.value = [];
		result.value = null;
		checkedRows.value = "";
	}
);
</script>

<style scoped>
.cell {
	@apply w-full min-w-[4.5rem] rounded border border-outline-variant bg-surface-container-lowest px-1.5 py-1 text-[12px];
}
</style>
