<template>
	<section v-if="data?.enabled && data.count" class="space-y-4">
		<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
			<h2 class="font-headline-md text-headline-md text-on-surface">Reviews</h2>
			<div class="flex items-center gap-2 text-on-surface-variant">
				<StarRating :model-value="data.average" readonly size="sm" />
				<span class="font-semibold text-on-surface">{{ data.average }}</span>
				<span class="text-body-md"
					>({{ data.count }} {{ data.count === 1 ? "review" : "reviews" }})</span
				>
			</div>
		</div>
		<ul class="space-y-3">
			<li
				v-for="(review, index) in data.reviews"
				:key="index"
				class="rounded-2xl border border-outline-variant/30 bg-surface-container-lowest p-4"
			>
				<div class="flex flex-wrap items-center justify-between gap-2">
					<span class="font-semibold text-on-surface">{{ review.name }}</span>
					<StarRating :model-value="review.rating" readonly size="sm" />
				</div>
				<p
					v-if="review.comment"
					class="mt-2 text-body-md text-on-surface-variant whitespace-pre-line"
				>
					{{ review.comment }}
				</p>
				<p v-if="review.month" class="mt-1 text-xs text-on-surface-variant/70">
					{{ review.month }}
				</p>
			</li>
		</ul>
	</section>
</template>

<script setup>
import { ref, watch } from "vue";
import StarRating from "@/components/feedback/StarRating.vue";
import { getServiceReviews } from "@/api/feedback.api";

const props = defineProps({
	serviceType: { type: String, default: "" },
});

const data = ref(null);

watch(
	() => props.serviceType,
	async (serviceType) => {
		data.value = null;
		if (!serviceType) return;
		try {
			data.value = await getServiceReviews(serviceType);
		} catch (e) {
			data.value = null;
		}
	},
	{ immediate: true }
);
</script>
