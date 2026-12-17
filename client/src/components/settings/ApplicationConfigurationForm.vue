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

<style scoped src="./access-configuration.css"></style>
