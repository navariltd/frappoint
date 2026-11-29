<template>
	<div class="px-6 py-5 max-w-[1600px] space-y-4">
		<HotelUnavailable v-if="blocked" :message="blocked" />
		<template v-else>
			<div
				class="flex flex-wrap gap-1.5 border-b border-outline-variant pb-3"
				role="tablist"
				aria-label="Front office"
			>
				<button
					v-for="option in TABS"
					:key="option.key"
					type="button"
					role="tab"
					class="flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[12px] font-semibold"
					:class="
						tab === option.key
							? 'border-primary bg-primary text-on-primary'
							: 'border-outline-variant bg-surface-container-lowest text-on-surface-variant hover:bg-surface-container'
					"
					:aria-selected="tab === option.key"
					@click="setTab(option.key)"
				>
					<span class="material-symbols-outlined text-[16px]">{{ option.icon }}</span>
					{{ option.label }}
				</button>
			</div>
			<template v-if="hotel.property">
				<WakeUpCallsPanel v-if="tab === 'calls'" :property="hotel.property" />
				<LostAndFoundPanel v-else-if="tab === 'lost'" :property="hotel.property" />
				<IncidentsPanel v-else-if="tab === 'incidents'" :property="hotel.property" />
				<RelocationsPanel v-else :property="hotel.property" />
			</template>
		</template>
	</div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import HotelUnavailable from "@/components/hotel/HotelUnavailable.vue";
import IncidentsPanel from "@/components/hotel/front-office/IncidentsPanel.vue";
import LostAndFoundPanel from "@/components/hotel/front-office/LostAndFoundPanel.vue";
import RelocationsPanel from "@/components/hotel/front-office/RelocationsPanel.vue";
import WakeUpCallsPanel from "@/components/hotel/front-office/WakeUpCallsPanel.vue";
import { useHotelStore } from "@/stores/hotel.store";

// Front office extras (R2-6): each tab is its own work list, loaded when it opens.
const TABS = [
	{ key: "calls", label: "Wake-up calls", icon: "alarm" },
	{ key: "lost", label: "Lost and found", icon: "inventory_2" },
	{ key: "incidents", label: "Incidents", icon: "report" },
	{ key: "walks", label: "Overbooking and walks", icon: "directions_walk" },
];

const route = useRoute();
const router = useRouter();
const hotel = useHotelStore();
const tab = ref(TABS.some((option) => option.key === route.query.tab) ? route.query.tab : "calls");

const blocked = computed(() => {
	if (hotel.error) return hotel.error;
	if (!hotel.loaded) return "";
	if (!hotel.enabled) return "Hospitality is not enabled on this site.";
	if (!hotel.properties.length) return "You don't have access to any active hotel property.";
	return "";
});

function setTab(key) {
	tab.value = key;
	router.replace({ query: { ...route.query, tab: key } });
}

onMounted(() => hotel.load());
</script>
