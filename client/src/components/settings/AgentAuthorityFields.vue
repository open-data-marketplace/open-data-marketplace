<script setup lang="ts">
import AppSelect from '../shared/AppSelect.vue';
import McpToolPermissions from './McpToolPermissions.vue';
import type { AgentConfiguration } from '../../services/generated/agent_configuration';
import type { AgentToolOption } from '../../services/generated/agent_tool_option';
import type { Domain } from '../../services/generated/domain';

type Authority = AgentConfiguration;
const props = defineProps<{
  modelValue: Authority;
  domains: Domain[];
  tools: AgentToolOption[];
  prefix: string;
  disabled?: boolean;
}>();
const emit = defineEmits<{ 'update:modelValue': [value: Authority] }>();
function update(change: Partial<Authority>) {
  // The editor owns the full draft; filters and details never write a persisted grant.
  emit('update:modelValue', { ...props.modelValue, ...change });
}
</script>
<template>
  <div class="application-config__details agent-details">
    <label class="application-config__field" :for="`${prefix}-name`"
      >Agent name <span aria-hidden="true" class="application-config__required">*</span
      ><input
        :id="`${prefix}-name`"
        aria-label="Agent name"
        :value="modelValue.name"
        required
        maxlength="255"
        placeholder="e.g. Finance assistant"
        :disabled="disabled"
        @input="update({ name: ($event.target as HTMLInputElement).value })"
    /></label>
    <AppSelect
      size="compact"
      :id="`${prefix}-domain`"
      label="Accountable Data Domain"
      :model-value="modelValue.domain_id || null"
      :options="domains.map((domain) => ({ value: domain.id, label: domain.name }))"
      required
      :disabled="disabled"
      placeholder="Select a domain"
      @update:model-value="update({ domain_id: $event ?? 0 })"
    />
    <AppSelect
      size="compact"
      :id="`${prefix}-role`"
      label="Domain role"
      :model-value="modelValue.domain_role ?? 'reader'"
      :options="[
        { value: 'reader', label: 'Reader' },
        { value: 'steward', label: 'Steward' },
        { value: 'lead_data_steward', label: 'Lead Data Steward' },
      ]"
      :disabled="disabled"
      @update:model-value="update({ domain_role: $event as Authority['domain_role'] })"
    />
    <label class="application-config__enabled"
      ><span>Enabled</span
      ><span class="application-config__switch">
        <input
          :id="`${prefix}-enabled`"
          type="checkbox"
          role="switch"
          aria-label="Agent enabled"
          :checked="modelValue.enabled !== false"
          :disabled="disabled"
          @change="update({ enabled: ($event.target as HTMLInputElement).checked })" /><span
          aria-hidden="true"
        ></span></span
    ></label>
    <label
      class="application-config__field application-config__description"
      :for="`${prefix}-description`"
      >Description <span class="application-config__required" aria-hidden="true">*</span
      ><textarea
        :id="`${prefix}-description`"
        aria-label="Description"
        :value="modelValue.description"
        required
        maxlength="4000"
        rows="1"
        placeholder="What will this agent do?"
        :disabled="disabled"
        @input="update({ description: ($event.target as HTMLTextAreaElement).value })"
      />
    </label>
  </div>
  <McpToolPermissions
    :model-value="modelValue.permissions ?? []"
    :tools="tools"
    :prefix="prefix"
    :disabled="disabled"
    :domain-role="modelValue.domain_role"
    @update:model-value="update({ permissions: $event })"
  />
</template>
<style scoped src="./access-configuration.css"></style>
<style scoped>
@container application-config (width >= 38rem) {
  .agent-details {
    grid-template-columns: repeat(3, minmax(0, 1fr)) auto;
  }
}
</style>
