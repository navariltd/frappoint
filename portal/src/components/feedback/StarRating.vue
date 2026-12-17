<template>
	<div
		class="inline-flex items-center gap-0.5"
		:role="readonly ? 'img' : 'radiogroup'"
		:aria-label="readonly ? `${rounded} out of 5 stars` : label"
	>
		<button
			v-for="star in 5"
			:key="star"
			type="button"
			:disabled="readonly"
			:role="readonly ? undefined : 'radio'"
			:aria-checked="readonly ? undefined : modelValue === star"
			:aria-label="readonly ? undefined : `${star} star${star > 1 ? 's' : ''}`"
			class="leading-none transition-transform disabled:cursor-default"
			:class="[
				sizeClass,
				readonly
					? ''
					: 'hover:scale-110 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400 rounded',
			]"
			@click="!readonly && emit('update:modelValue', star)"
			@mouseenter="hover = readonly ? 0 : star"
			@mouseleave="hover = 0"
		>
			<span :class="star <= shown ? 'text-amber-400' : 'text-gray-300'">★</span>
		</button>
	</div>
</template>

<script setup>
import { computed, ref } from "vue";

const props = defineProps({
	modelValue: { type: Number, default: 0 },
	readonly: { type: Boolean, default: false },
	size: { type: String, default: "md" },
	label: { type: String, default: "Rating" },
});
const emit = defineEmits(["update:modelValue"]);

const hover = ref(0);
const rounded = computed(() => Math.round((props.modelValue || 0) * 10) / 10);
const shown = computed(() => hover.value || Math.round(props.modelValue || 0));
const sizeClass = computed(
	() => ({ sm: "text-sm", md: "text-xl", lg: "text-3xl" }[props.size] || "text-xl")
);
</script>
