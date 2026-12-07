<script setup lang="ts">
import { computed, ref, useId } from 'vue';
import { FileSpreadsheet, Upload, X } from '@lucide/vue';
import type { ExcelImportOptions } from '../../services/glossaryExcel';
const props = defineProps<{
  file: File | null;
  options: ExcelImportOptions | null;
  busy: boolean;
  downloading: boolean;
}>();
const emit = defineEmits<{ choose: [file: File | null]; template: []; retry: [] }>();
const input = ref<HTMLInputElement | null>(null);
const dragging = ref(false);
const hintId = useId();
const maxSize = computed(() =>
  props.options
    ? `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(props.options.max_upload_bytes / 1024 / 1024)} MiB`
    : null,
);
function changed(event: Event) {
  // Clear the native input after selection so the same corrected filename can be selected again.
  const target = event.target as HTMLInputElement;
  emit('choose', target.files?.[0] ?? null);
  target.value = '';
}
function drop(event: DragEvent) {
  // Drag/drop and the keyboard-accessible chooser share exactly the same validation path.
  dragging.value = false;
  if (!props.busy && props.options) emit('choose', event.dataTransfer?.files[0] ?? null);
}
</script>
<template>
  <section class="excel-upload" aria-label="Choose Excel workbook">
    <div
      class="excel-upload__drop"
      :class="{ 'excel-upload__drop--active': dragging }"
      @dragover.prevent="dragging = true"
      @dragleave.prevent="dragging = false"
      @drop.prevent="drop"
    >
      <FileSpreadsheet v-if="file" aria-hidden="true" /><Upload v-else aria-hidden="true" />
      <template v-if="file"
        ><strong>{{ file.name }}</strong
        ><button type="button" class="tag-button" :disabled="busy" @click="emit('choose', null)">
          <X aria-hidden="true" />Remove file
        </button></template
      >
      <template v-else
        ><strong>Drag your Excel workbook here</strong
        ><button
          type="button"
          class="tag-button"
          :disabled="busy || !options"
          :aria-describedby="hintId"
          @click="input?.click()"
        >
          Choose file
        </button></template
      >
      <p :id="hintId">
        .xlsx only
        <template v-if="maxSize"
          >· Maximum {{ maxSize }} · {{ options?.max_rows.toLocaleString() }} rows</template
        >
      </p>
      <input
        ref="input"
        class="sr-only"
        type="file"
        accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        tabindex="-1"
        aria-label="Excel workbook"
        :disabled="busy || !options"
        @change="changed"
      />
    </div>
    <p>
      Existing business terms are matched by ID. Rows without an ID create new terms. No changes are
      applied until you confirm the import.
    </p>
    <div class="excel-upload__template">
      <span>Start with the current export or an empty template.</span
      ><button
        type="button"
        class="tag-button"
        :disabled="downloading || busy || !options"
        @click="emit('template')"
      >
        {{ downloading ? 'Downloading…' : 'Download Excel template' }}
      </button>
    </div>
    <button v-if="!options && !busy" type="button" class="tag-button" @click="emit('retry')">
      Retry loading upload limits
    </button>
  </section>
</template>
<style scoped>
.excel-upload {
  display: grid;
  gap: var(--space-4);
}
.excel-upload p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.excel-upload__drop {
  display: grid;
  justify-items: center;
  gap: var(--space-3);
  padding: var(--space-6) var(--space-4);
  border: var(--border-width) dashed var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  text-align: center;
  overflow-wrap: anywhere;
}
.excel-upload__drop--active {
  border-color: var(--link-color);
  background: var(--status-success-bg);
}
.excel-upload__drop > svg {
  width: var(--space-7);
  height: var(--space-7);
  color: var(--link-color);
}
.excel-upload__drop button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.excel-upload__drop button svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.excel-upload__template {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  font-size: var(--font-size-small);
  color: var(--fg-secondary);
}
</style>
