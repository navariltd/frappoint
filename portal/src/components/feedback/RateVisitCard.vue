<template>
	<section class="bg-white rounded-2xl shadow-sm border border-gray-100 p-6 sm:p-8">
		<div v-if="loading" class="flex justify-center py-6">
			<div class="animate-spin rounded-full h-6 w-6 border-b-2 border-primary"></div>
		</div>

		<!-- Already rated -->
		<div v-else-if="feedback" class="flex flex-col gap-2">
			<h2 class="text-lg font-bold text-gray-900">Thank you for your feedback</h2>
			<div class="flex items-center gap-3">
				<StarRating :model-value="feedback.overall" readonly />
				<span class="text-sm text-gray-500">{{ statusText }}</span>
			</div>
			<p v-if="feedback.comments" class="text-sm text-gray-600 whitespace-pre-line">
				“{{ feedback.comments }}”
			</p>
		</div>

		<!-- Rate this visit -->
		<form v-else class="space-y-5" @submit.prevent="submit">
			<div>
				<h2 class="text-lg font-bold text-gray-900">Rate this visit</h2>
				<p class="text-sm text-gray-500 mt-1">How was your {{ serviceName }}?</p>
			</div>

			<div class="space-y-3">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<span class="text-sm font-medium text-gray-700">Overall</span>
					<StarRating v-model="form.overall" size="lg" label="Overall rating" />
				</div>
				<div class="flex flex-wrap items-center justify-between gap-2">
					<span class="text-sm text-gray-600">{{ providerLabel }}</span>
					<StarRating v-model="form.provider" label="Service provider rating" />
				</div>
				<div class="flex flex-wrap items-center justify-between gap-2">
					<span class="text-sm text-gray-600">The treatment</span>
					<StarRating v-model="form.treatment" label="Treatment rating" />
				</div>
			</div>

			<label class="block">
				<span class="text-sm font-medium text-gray-700"
					>Anything you'd like to tell us?</span
				>
				<textarea
					v-model="form.comments"
					rows="3"
					maxlength="2000"
					class="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm focus:border-primary focus:ring-primary"
				></textarea>
			</label>

			<label class="flex items-start gap-2 text-sm text-gray-700">
				<input
					v-model="form.publish_consent"
					type="checkbox"
					class="mt-0.5 rounded border-gray-300 text-primary focus:ring-primary"
				/>
				<span>You may show my review publicly</span>
			</label>
			<label v-if="form.publish_consent" class="block">
				<span class="text-sm text-gray-600">Name to show with your review</span>
				<input
					v-model="form.display_name"
					type="text"
					maxlength="60"
					placeholder="For example, Jane D."
					class="mt-1 w-full rounded-lg border border-gray-200 px-3 py-2 text-sm focus:border-primary focus:ring-primary"
				/>
			</label>

			<p v-if="error" class="text-sm text-red-600">{{ error }}</p>

			<button
				type="submit"
				:disabled="!form.overall || submitting"
				class="w-full sm:w-auto bg-teal-600 text-white font-medium py-2.5 px-6 rounded-lg hover:bg-teal-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
			>
				{{ submitting ? "Sending…" : "Send Feedback" }}
			</button>
		</form>
	</section>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import StarRating from "@/components/feedback/StarRating.vue";
import { getMyFeedback, submitAppointmentFeedback } from "@/api/feedback.api";

const props = defineProps({
	appointment: { type: String, required: true },
	serviceName: { type: String, default: "visit" },
	providerName: { type: String, default: "" },
});

const loading = ref(true);
const submitting = ref(false);
const error = ref("");
const feedback = ref(null);
const form = reactive({
	overall: 0,
	provider: 0,
	treatment: 0,
	comments: "",
	publish_consent: false,
	display_name: "",
});

const providerLabel = computed(() =>
	props.providerName ? `Your provider, ${props.providerName}` : "Your service provider"
);
const statusText = computed(() => {
	if (!feedback.value) return "";
	if (feedback.value.review_status === "Approved") return "Published";
	if (feedback.value.review_status === "Pending") return "Waiting for approval to be published";
	return "Shared privately with the team";
});

onMounted(async () => {
	try {
		feedback.value = await getMyFeedback(props.appointment);
	} catch (e) {
		feedback.value = null;
	} finally {
		loading.value = false;
	}
});

async function submit() {
	if (!form.overall) return;
	submitting.value = true;
	error.value = "";
	try {
		feedback.value = await submitAppointmentFeedback(props.appointment, { ...form });
	} catch (e) {
		error.value =
			e?.messages?.[0] || e?.message || "Your feedback could not be sent. Please try again.";
	} finally {
		submitting.value = false;
	}
}
</script>
