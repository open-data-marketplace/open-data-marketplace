<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';
import { Info, X } from '@lucide/vue';
import { anchoredPanel } from '../shared/anchoredPanel';
import type { SourceLineageSettings } from '../../services/generated/source_lineage_settings';
import type { LineageCapability } from '../../services/generated/lineage_capability';
import type { LineageFile } from '../../services/generated/lineage_file';
const props = defineProps<{
  modelValue: SourceLineageSettings;
  capability?: LineageCapability;
  nativeOnly?: boolean;
  helpText?: string;
}>();
const emit = defineEmits<{ 'update:modelValue': [SourceLineageSettings]; retry: [] }>();
const error = ref('');
const helpId = useId();
const helpTrigger = ref<HTMLButtonElement>();
const help = ref<HTMLElement>();
function positionHelp() {
  // Keep the optional explanation beside its control without clipping it inside the setup form.
  if (!help.value?.matches(':popover-open') || !helpTrigger.value) return;
  const styles = getComputedStyle(help.value);
  const placed = anchoredPanel(
    helpTrigger.value.getBoundingClientRect(),
    help.value.getBoundingClientRect().width,
    help.value.scrollHeight +
      parseFloat(styles.borderTopWidth) +
      parseFloat(styles.borderBottomWidth),
    parseFloat(styles.getPropertyValue('--space-4')),
    parseFloat(styles.getPropertyValue('--space-2')),
    true,
  );
  Object.assign(help.value.style, placed.style);
}
onMounted(() => {
  // Scrolling and resizing must not detach an open explanation from its heading.
  window.addEventListener('scroll', positionHelp, true);
  window.addEventListener('resize', positionHelp);
});
onBeforeUnmount(() => {
  window.removeEventListener('scroll', positionHelp, true);
  window.removeEventListener('resize', positionHelp);
});
watch([() => props.capability, () => props.helpText], () => {
  void nextTick(positionHelp);
});
// Keep collection choices in the parent form's saved/unsaved state.
function enabled(event: Event) {
  emit('update:modelValue', {
    ...props.modelValue,
    // Native-only profiles read the connector directly, never a hidden test file.
    ...(props.nativeOnly ? { provider: 'native' as const, fixture: null } : {}),
    import_lineage: (event.target as HTMLInputElement).checked,
  });
}
function provider(event: Event) {
  // Changing provider requires a fresh explicit upload; never reinterpret an old document as native lineage.
  const value = (event.target as HTMLSelectElement).value as 'native' | 'fixture_file';
  emit('update:modelValue', {
    ...props.modelValue,
    provider: value,
    fixture:
      value === 'fixture_file'
        ? { version: 1, provider_id: 'local-test-lineage', complete: true, observations: [] }
        : null,
  });
}
async function upload(event: Event) {
  // Validate JSON syntax locally; the server validates every identity and document field before saving.
  error.value = '';
  const file = (event.target as HTMLInputElement).files?.[0];
  if (!file) return;
  try {
    if (file.size > 4 * 1024 * 1024) throw new Error();
    const fixture = JSON.parse(await file.text()) as LineageFile;
    emit('update:modelValue', { ...props.modelValue, provider: 'fixture_file', fixture });
  } catch {
    error.value =
      'Choose a valid lineage JSON file up to 4 MB. The saved provider has not changed.';
  }
}
</script>
<template>
  <fieldset class="source-lineage-options" :aria-labelledby="`${helpId}-legend`">
    <legend>
      <span :id="`${helpId}-legend`">Optional lineage collection</span
      ><button
        ref="helpTrigger"
        class="source-lineage-info"
        type="button"
        aria-label="About lineage collection"
        aria-haspopup="dialog"
        :popovertarget="helpId"
      >
        <Info aria-hidden="true" />
      </button>
    </legend>
    <div class="source-lineage-summary">
      <label class="source-system-active"
        ><input
          type="checkbox"
          :checked="modelValue.import_lineage"
          :aria-describedby="`${helpId}-summary`"
          @change="enabled"
        />
        Import lineage</label
      >
      <p :id="`${helpId}-summary`">
        {{
          helpText ||
          'Import available lineage between assets included in this source system’s scan scope.'
        }}
      </p>
    </div>
    <div
      :id="helpId"
      ref="help"
      class="source-lineage-help"
      popover
      role="dialog"
      :aria-labelledby="`${helpId}-title`"
      @toggle="positionHelp"
    >
      <header>
        <h4 :id="`${helpId}-title`">About lineage collection</h4>
        <button
          class="source-lineage-info"
          type="button"
          aria-label="Close lineage explanation"
          :popovertarget="helpId"
          popovertargetaction="hide"
        >
          <X aria-hidden="true" />
        </button>
      </header>
      <p>
        Disabling collection preserves previously imported relationships. Both endpoints must
        already exist and be included; lineage references never create assets.
      </p>
      <p v-if="capability">{{ capability.reason }}</p>
    </div>
    <p v-if="capability && !capability.supported" role="status">
      Native lineage is unavailable. See the info button for details.
    </p>
    <p v-if="nativeOnly && modelValue.provider === 'fixture_file'" role="status">
      This connection previously used imported test lineage. Saving setup switches collection to the
      connector’s native provider; existing relationships are preserved.
    </p>
    <p v-if="!capability" role="status">
      Lineage capability is unavailable.
      <button type="button" class="button button-secondary" @click="emit('retry')">
        Check lineage support
      </button>
    </p>
    <label v-if="!nativeOnly"
      >Lineage provider
      <select :value="modelValue.provider || 'native'" @change="provider">
        <option value="native">
          Connector native lineage{{ capability?.supported ? '' : ' — unavailable' }}
        </option>
        <option
          v-if="capability?.fixture_available || modelValue.provider === 'fixture_file'"
          value="fixture_file"
        >
          Imported test lineage file (local development)
        </option>
      </select>
    </label>
    <template v-if="!nativeOnly && modelValue.provider === 'fixture_file'">
      <p>
        <strong>Imported test lineage.</strong> This explicit file is not connector-native lineage.
        Use fully qualified connector URIs and upstream → downstream observations. Format version 1;
        up to 2,000 observations.
      </p>
      <label
        >Lineage JSON file<input type="file" accept="application/json,.json" @change="upload"
      /></label>
      <p v-if="modelValue.fixture" role="status">
        {{ modelValue.fixture.provider_id }} ·
        {{ modelValue.fixture.observations?.length ?? 0 }} supplied observations ·
        {{ modelValue.fixture.complete ? 'complete file' : 'partial file' }}. Changes apply only
        after saving source setup.
      </p>
    </template>
    <p v-if="error" role="alert">{{ error }}</p>
  </fieldset>
</template>
<style scoped>
.source-lineage-options {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  padding: var(--space-3);
  margin-block: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.source-lineage-options p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.source-lineage-options label {
  display: grid;
  gap: var(--space-2);
}
.source-lineage-options .source-system-active {
  display: flex;
  align-items: center;
}
/* A compact opt-in keeps supporting details on demand while warnings and recovery stay visible. */
.source-lineage-options legend {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-2);
}
.source-lineage-summary {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-4);
}
.source-lineage-summary .source-system-active {
  flex: none;
  gap: var(--space-2);
  margin: 0;
}
.source-lineage-summary p {
  flex: 1;
  min-width: min(100%, var(--tag-table-width));
}
.source-lineage-info {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--space-5);
  min-width: var(--space-5);
  height: var(--space-5);
  min-height: var(--space-5);
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--link-color);
  cursor: pointer;
}
.source-lineage-info svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}
.source-lineage-info:hover {
  background: var(--bg-hover);
}
.source-lineage-info:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.source-lineage-help {
  position: fixed;
  inset: auto;
  width: min(var(--tag-dialog-width), calc(100vw - var(--space-8)));
  box-sizing: border-box;
  max-height: calc(100dvh - var(--space-8));
  overflow: auto;
  margin: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--navigation-panel-shadow);
}
.source-lineage-help header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}
.source-lineage-help h4 {
  margin: 0;
  font-size: var(--font-size-small);
}
.source-lineage-help p + p {
  margin-top: var(--space-3);
}
</style>
