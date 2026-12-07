<script setup lang="ts">
import EntityIconField from '../shared/EntityIconField.vue';
import type { EntityIconOption } from '../shared/entityIcons';
import { DEFAULT_DOMAIN_ICON, DOMAIN_ICONS } from './domainIcons';

const modelValue = defineModel<string>({ required: true });
const props = defineProps<{ disabled?: boolean; labelledBy?: string }>();
const domainIconOptions: EntityIconOption[] = DOMAIN_ICONS.map((option) => ({
  key: option.key,
  label: option.label,
  keywords: [...option.keywords],
  icon: option.icon,
}));
</script>

<template>
  <EntityIconField
    v-model="modelValue"
    label="domain icon"
    title="Choose a domain icon"
    helper-text="Optional record artwork. Marketplace identity always uses the Data Domain symbol."
    :icons="domainIconOptions"
    :default-icon="DEFAULT_DOMAIN_ICON"
    :disabled="props.disabled"
    :labelled-by="props.labelledBy"
  />
</template>
