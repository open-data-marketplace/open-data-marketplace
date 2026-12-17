<script setup lang="ts">
import AppSelect from '../shared/AppSelect.vue';
import McpToolPermissions from './McpToolPermissions.vue';
import type { AgentConfiguration } from '../../services/generated/agent_configuration';
import type { AgentToolOption } from '../../services/generated/agent_tool_option';
import type { Domain } from '../../services/generated/domain';

type Authority = Pick<AgentConfiguration, 'domain_id' | 'domain_role' | 'enabled' | 'permissions'>;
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
  <div class="agent-authority">
    <div class="authority-row">
      <AppSelect
        :id="`${prefix}-domain`"
        label="Domain"
        :model-value="modelValue.domain_id || null"
        :options="domains.map((domain) => ({ value: domain.id, label: domain.name }))"
        required
        :disabled="disabled"
        placeholder="Select a domain"
        @update:model-value="update({ domain_id: $event ?? 0 })"
      />
      <AppSelect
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
      <div class="authority-status">
        <strong>Status</strong
        ><label :for="`${prefix}-enabled`"
          ><input
            :id="`${prefix}-enabled`"
            :aria-describedby="`${prefix}-enabled-help`"
            type="checkbox"
            :checked="modelValue.enabled !== false"
            :disabled="disabled"
            @change="update({ enabled: ($event.target as HTMLInputElement).checked })"
          />Agent enabled</label
        ><small>Only selected permissions can be used, within existing restrictions.</small>
      </div>
    </div>
    <McpToolPermissions
      :model-value="modelValue.permissions ?? []"
      :tools="tools"
      :prefix="prefix"
      :disabled="disabled"
      :domain-role="modelValue.domain_role"
      @update:model-value="update({ permissions: $event })"
    />
  </div>
</template>
<style scoped>
.agent-authority {
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
  min-width: 0;
}
.authority-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr)) minmax(10rem, 0.8fr);
  gap: var(--space-4);
  align-items: start;
}
.authority-status {
  display: grid;
  gap: var(--space-2);
  font-size: var(--font-size-small);
}
.authority-status label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.authority-status input {
  flex: 0 0 auto;
  width: var(--space-4);
  height: var(--space-4);
  accent-color: var(--action-bg);
}
.authority-status small {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
@media (width <= 40rem) {
  .authority-row {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (height <= 50rem) and (width > 40rem) {
  .authority-status small {
    display: none;
  }
}
</style>
