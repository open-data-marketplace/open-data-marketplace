<script setup lang="ts">
import { computed, ref, watch, type Component } from 'vue';
import { BookOpen, Package, ShieldCheck, SlidersHorizontal } from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import ApplicationCapabilityMatrix from './ApplicationCapabilityMatrix.vue';
import type { ApplicationApiPermissionGroup } from '../../services/generated/application_api_permission_group';
import {
  applicationPermissionPresets,
  matchingApplicationPreset,
  presetApplicationPermissions,
  toggleApplicationPermission,
  type ApplicationPermissionPresetId,
} from '../../services/applicationPermissionSelection';

const props = defineProps<{
  editing: number | null;
  groups: ApplicationApiPermissionGroup[];
  domains: { value: number; label: string }[];
  busy: boolean;
  loading: boolean;
}>();
const name = defineModel<string>('name', { required: true });
const description = defineModel<string>('description', { required: true });
const domainId = defineModel<number | null>('domainId', { required: true });
const enabled = defineModel<boolean>('enabled', { required: true });
const permissions = defineModel<string[]>('permissions', { required: true });
const emit = defineEmits<{ save: []; cancel: [] }>();
const preset = ref<ApplicationPermissionPresetId>('custom');
const disabled = computed(() => props.busy || props.loading);
watch(
  [() => props.editing, () => props.groups],
  () => {
    // Recognizing a saved preset affects presentation only; existing grants remain byte-for-byte unchanged.
    preset.value = matchingApplicationPreset(props.groups, permissions.value);
  },
  { immediate: true },
);
watch(permissions, () => {
  // A cleared or externally replaced draft cannot retain an inaccurate preset label.
  if (preset.value !== 'custom') {
    const expected = presetApplicationPermissions(props.groups, preset.value);
    if (
      expected.length !== permissions.value.length ||
      expected.some((code) => !permissions.value.includes(code))
    )
      preset.value = 'custom';
  }
});
function applyPreset(id: ApplicationPermissionPresetId) {
  // Custom leaves the selected capabilities intact; other presets are explicit replacement selections.
  if (id !== 'custom') permissions.value = presetApplicationPermissions(props.groups, id);
  preset.value = id;
}
function toggle(code: string, selected: boolean) {
  // Manual changes retain dependency rules and return the presentation to Custom.
  permissions.value = toggleApplicationPermission(props.groups, permissions.value, code, selected);
  preset.value = 'custom';
}
const presetIcons: Record<string, Component> = {
  reader: BookOpen,
  publisher: Package,
  quality: ShieldCheck,
};
function presetIcon(id: string) {
  // Preset artwork distinguishes convenience selections without implying authorization roles.
  return presetIcons[id] ?? SlidersHorizontal;
}
</script>

<template>
  <form class="application-config" @submit.prevent="emit('save')">
    <header class="application-config__heading">
      <h4>
        {{ editing === null ? 'Register an external application' : 'Edit external application' }}
      </h4>
      <p>Create an application, assign its Data Domain, and configure API access.</p>
    </header>
    <div class="application-config__details">
      <label class="application-config__field" for="external-application-name"
        >Application name <span class="application-config__required" aria-hidden="true">*</span
        ><input
          id="external-application-name"
          v-model="name"
          required
          maxlength="255"
          :disabled="disabled"
          placeholder="e.g. Finance reporting integration"
      /></label>
      <AppSelect
        id="external-application-domain"
        v-model="domainId"
        label="Accountable Data Domain"
        :options="domains"
        required
        :disabled="disabled"
        placeholder="Select a domain"
        size="compact"
      />
      <label class="application-config__enabled" for="external-application-enabled"
        ><span>Enabled</span
        ><span class="application-config__switch"
          ><input
            id="external-application-enabled"
            v-model="enabled"
            type="checkbox"
            role="switch"
            aria-label="Application enabled"
            :disabled="disabled" /><span aria-hidden="true"></span></span
      ></label>
      <label
        class="application-config__field application-config__description"
        for="external-application-description"
        >Description <span class="application-config__required" aria-hidden="true">*</span
        ><textarea
          id="external-application-description"
          v-model="description"
          required
          maxlength="4000"
          rows="1"
          :disabled="disabled"
          placeholder="What will this application do?"
        />
      </label>
    </div>
    <div class="application-config__presets" role="group" aria-label="Permission preset">
      <span>Permission preset</span>
      <div>
        <button
          v-for="option in applicationPermissionPresets"
          :key="option.id"
          type="button"
          :aria-pressed="preset === option.id"
          :disabled="
            disabled ||
            (option.id !== 'custom' && !presetApplicationPermissions(groups, option.id).length)
          "
          @click="applyPreset(option.id)"
        >
          <component :is="presetIcon(option.id)" aria-hidden="true" />{{ option.label }}
        </button>
      </div>
    </div>
    <ApplicationCapabilityMatrix
      :groups="groups"
      :selected="permissions"
      :disabled="disabled"
      @toggle="toggle"
    />
    <p class="application-config__scope">
      <span v-if="editing === null">New applications start with no API permissions. </span
      >Permissions apply within the accountable Data Domain. Ownership, source grants and workflow
      requirements continue to apply. Manual Source grants remain managed separately per source.
    </p>
    <footer class="application-config__footer">
      <span role="status" aria-live="polite"
        >{{ permissions.length }}
        {{ permissions.length === 1 ? 'capability' : 'capabilities' }} selected</span
      >
      <div>
        <button
          type="button"
          class="button button-secondary"
          :disabled="busy"
          @click="emit('cancel')"
        >
          {{ editing === null ? 'Cancel' : 'Cancel editing' }}</button
        ><button type="submit" class="button button-primary" :disabled="disabled">
          {{ busy ? 'Saving…' : editing === null ? 'Register application' : 'Save changes' }}
        </button>
      </div>
    </footer>
  </form>
</template>

<style scoped>
.application-config {
  container: application-config / inline-size;
  display: grid;
  min-inline-size: 0;
  gap: var(--space-3);
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.application-config__heading h4 {
  margin: 0;
  font-size: var(--font-size-body);
  line-height: var(--line-height-heading);
}
.application-config__heading p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.application-config__details {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
  align-items: end;
  gap: var(--space-3) var(--space-4);
}
.application-config__field {
  display: block;
  min-inline-size: 0;
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.application-config__field :is(input, textarea) {
  display: block;
  inline-size: 100%;
  min-inline-size: 0;
  box-sizing: border-box;
  margin-block-start: var(--space-1);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-weight: normal;
  line-height: var(--line-height-heading);
}
.application-config__description {
  grid-column: 1 / -1;
}
.application-config__description textarea {
  resize: vertical;
}
.application-config__required {
  color: var(--action-danger-bg);
}
.application-config__enabled {
  display: grid;
  gap: var(--space-1);
  min-inline-size: var(--space-9);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.application-config__switch {
  position: relative;
  display: inline-flex;
  align-items: center;
  min-block-size: calc(var(--space-6) + var(--space-1));
  inline-size: var(--space-9);
}
.application-config__switch input {
  position: absolute;
  inset: 0;
  margin: 0;
  inline-size: 100%;
  block-size: 100%;
  opacity: 0;
  cursor: pointer;
}
.application-config__switch > span {
  position: relative;
  inline-size: var(--space-7);
  block-size: var(--space-5);
  border-radius: var(--radius-pill);
  background: var(--fg-muted);
  pointer-events: none;
}
.application-config__switch > span::after {
  position: absolute;
  inset-block-start: calc(var(--space-1) / 2);
  inset-inline-start: calc(var(--space-1) / 2);
  inline-size: calc(var(--space-4) + var(--space-1));
  block-size: calc(var(--space-4) + var(--space-1));
  border-radius: var(--radius-pill);
  background: var(--action-text);
  box-shadow: var(--shadow-xs);
  content: '';
}
.application-config__switch input:checked + span {
  background: var(--action-bg);
}
.application-config__switch input:checked + span::after {
  transform: translateX(var(--space-4));
}
.application-config__switch input:focus-visible + span {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.application-config__switch input:disabled + span {
  opacity: var(--disabled-opacity);
}
.application-config__presets,
.application-config__presets > div {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.application-config__presets > span {
  margin-inline-end: var(--space-3);
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.application-config__presets button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-block-size: calc(var(--space-6) + var(--space-1));
  padding: var(--space-1) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  cursor: pointer;
}
.application-config__presets button[aria-pressed='true'] {
  border-color: var(--link-color);
  background: var(--bg-subtle);
  color: var(--link-color);
}
.application-config__presets button:hover:not(:disabled) {
  background: var(--bg-hover);
}
.application-config__presets svg {
  inline-size: var(--icon-size-control);
  block-size: var(--icon-size-control);
}
.application-config__scope {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}
.application-config__footer {
  position: sticky;
  inset-block-end: calc(-1 * var(--space-5));
  z-index: 2;
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding-block: var(--space-3);
  border-block-start: var(--border-width) solid var(--border-default);
  background: var(--bg-surface);
}
.application-config__footer > span {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.application-config__footer > div {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-inline-start: auto;
}
.application-config__footer .button {
  min-block-size: calc(var(--space-6) + var(--space-1));
  padding: var(--space-2) var(--space-3);
  font-size: var(--font-size-small);
}
.application-config :is(input, textarea, button):focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
@container application-config (width < 38rem) {
  .application-config__footer {
    position: static;
  }
  .application-config__details {
    grid-template-columns: minmax(0, 1fr);
  }
  .application-config__enabled {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
}
</style>
