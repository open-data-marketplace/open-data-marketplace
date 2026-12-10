<script lang="ts">
// Classification explanations share one active panel and respect Escape until the pointer moves.
let activeExplanation: (() => void) | undefined;
let pointerDismissed = false;
function resumePointerHover() {
  pointerDismissed = false;
  window.removeEventListener('pointermove', resumePointerHover);
}
</script>
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';
import { Shield } from '@lucide/vue';
import {
  classificationLabels,
  classificationPageHref,
  classificationSourceLabel,
  getEffectiveClassification,
  type EffectiveClassification,
  type TargetReference,
} from '../../services/classifications';
// Consumer attributes belong to the badge link, never its supplementary explanation.
defineOptions({ inheritAttrs: false });
const props = defineProps<{
  code: string;
  prominent?: boolean;
  linked?: boolean;
  result?: EffectiveClassification;
  target?: TargetReference | null;
  direct?: boolean;
}>();
const href = computed(() => (props.linked ? classificationPageHref(props.code) : undefined));
const badge = ref<HTMLElement | null>(null);
const panel = ref<HTMLElement | null>(null);
const tooltipId = useId();
const visible = ref(false);
const loading = ref(false);
const failed = ref(false);
const fetched = ref<EffectiveClassification>();
const result = computed(() => props.result ?? fetched.value);
const hasContext = computed(() => !!(props.result || props.target));
const inherited = computed(() => !props.direct && !!result.value?.is_inherited);
const sources = computed(() =>
  props.direct ? [] : (result.value?.inherited_from.slice(0, 4) ?? []),
);
let controller: AbortController | undefined;
let closeTimer: ReturnType<typeof setTimeout> | undefined;

function position() {
  // Keep the explanation in the viewport and above clipped overview tables using the top layer.
  if (!visible.value || !badge.value || !panel.value) return;
  const anchor = badge.value.getBoundingClientRect();
  const bounds = panel.value.getBoundingClientRect();
  const gap = parseFloat(getComputedStyle(panel.value).getPropertyValue('--space-2'));
  panel.value.style.left = `${Math.max(gap, Math.min(anchor.left, document.documentElement.clientWidth - bounds.width - gap))}px`;
  panel.value.style.top = `${Math.max(gap, anchor.bottom + gap + bounds.height <= innerHeight - gap ? anchor.bottom + gap : anchor.top - bounds.height - gap)}px`;
}
function reposition() {
  // Follow the badge during scrolling, dismissing only when its row leaves the viewport.
  const anchor = badge.value?.getBoundingClientRect();
  if (!anchor || anchor.bottom < 0 || anchor.top > innerHeight) close();
  else position();
}
function keepOpen() {
  // Users may move the pointer into the explanation without losing it.
  clearTimeout(closeTimer);
}
function close() {
  // Dismissal cancels pending reads so old routes cannot update a later explanation.
  keepOpen();
  controller?.abort();
  panel.value?.hidePopover?.();
  visible.value = false;
  if (activeExplanation === close) activeExplanation = undefined;
  window.removeEventListener('scroll', reposition, true);
  window.removeEventListener('resize', reposition);
  window.removeEventListener('keydown', escape, true);
}
function scheduleClose() {
  // A short pointer grace period bridges the gap between the badge and its panel.
  keepOpen();
  closeTimer = setTimeout(() => {
    if (!badge.value?.matches(':focus')) close();
  }, 150);
}
function escape(event: KeyboardEvent) {
  // Escape dismisses the hover content while preserving the badge's navigation and focus.
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopImmediatePropagation();
    // Hiding a panel can expose another badge under the stationary pointer; do not reopen it.
    pointerDismissed = true;
    window.addEventListener('pointermove', resumePointerHover, { once: true });
    close();
  }
}
async function open(event?: Event) {
  // Reuse page-owned batch results; search rows fetch provenance only on deliberate inspection.
  keepOpen();
  if (!hasContext.value || visible.value) return;
  if (event?.type === 'mouseenter' && pointerDismissed) return;
  activeExplanation?.();
  activeExplanation = close;
  visible.value = true;
  failed.value = false;
  fetched.value = undefined;
  loading.value = !props.result;
  await nextTick();
  if (!visible.value) return;
  panel.value?.showPopover?.();
  position();
  window.addEventListener('scroll', reposition, true);
  window.addEventListener('resize', reposition);
  window.addEventListener('keydown', escape, true);
  if (!props.result && props.target) {
    const request = new AbortController();
    controller = request;
    try {
      const value = await getEffectiveClassification(props.target, request.signal);
      if (!request.signal.aborted) fetched.value = value;
    } catch {
      if (!request.signal.aborted) failed.value = true;
    } finally {
      if (!request.signal.aborted) {
        loading.value = false;
        await nextTick();
        position();
      }
    }
  }
}
watch(() => [props.code, props.target?.target_type, props.target?.target_id, props.result], close);
onBeforeUnmount(() => {
  close();
  resumePointerHover();
});
function navigate(event: MouseEvent) {
  // Classification links must not trigger an enclosing result row's entity navigation.
  if (href.value) event.stopPropagation();
}
// Confidentiality has its own shield and compact shape, distinct from Tags and lifecycle pills.
const tone = computed(
  () =>
    ({
      PUBLIC: 'success',
      INTERNAL: 'info',
      CONFIDENTIAL: 'warning',
      HIGHLY_CONFIDENTIAL: 'danger',
    })[props.code] || 'neutral',
);
</script>
<template>
  <component
    ref="badge"
    v-bind="$attrs"
    :is="href ? 'a' : 'span'"
    :href="href"
    class="classification-badge"
    @click="navigate"
    @mouseenter="open"
    @mouseleave="scheduleClose"
    @focus="open"
    @blur="scheduleClose"
    :tabindex="hasContext && !href ? 0 : undefined"
    :aria-describedby="visible ? tooltipId : undefined"
    :class="[
      `classification-badge--${tone}`,
      { 'classification-badge--prominent': prominent, 'classification-badge--linked': href },
    ]"
    :aria-label="`Confidentiality: ${classificationLabels[code] || code}`"
    :data-classification="code"
  >
    <Shield aria-hidden="true" />{{ classificationLabels[code] || code }}
  </component>
  <div
    v-if="hasContext"
    ref="panel"
    :id="tooltipId"
    popover="manual"
    role="tooltip"
    class="classification-tooltip"
    @mouseenter="keepOpen"
    @mouseleave="scheduleClose"
    @click.stop
  >
    <template v-if="visible">
      <strong class="classification-tooltip__heading"
        ><Shield aria-hidden="true" />{{ classificationLabels[code] || code }}</strong
      >
      <p v-if="loading" role="status">Loading assignment details…</p>
      <p v-else-if="failed" role="status">
        Assignment details are unavailable. Hover or focus again to retry.
      </p>
      <template v-else-if="result">
        <strong>{{
          inherited
            ? result.direct_classification?.code === code
              ? 'Direct and inherited assignment'
              : 'Inherited assignment'
            : code === 'UNCLASSIFIED'
              ? direct
                ? 'No direct assignment'
                : 'No classification assigned'
              : 'Direct assignment'
        }}</strong>
        <p v-if="direct && code !== 'UNCLASSIFIED'">Assigned directly to this item.</p>
        <p v-else-if="!direct && result.direct_classification">
          Direct classification: {{ classificationLabels[result.direct_classification.code] }}
        </p>
        <p v-else-if="!direct && code === 'UNCLASSIFIED'">
          No direct or inherited classification applies.
        </p>
        <template v-if="inherited">
          <p>Inherited from</p>
          <ul v-if="sources.length">
            <li v-for="(source, index) in sources" :key="index">
              <strong>{{ classificationSourceLabel(source) }}</strong>
              <span v-if="source.path.length > 1" class="classification-tooltip__path">{{
                source.path.map(classificationSourceLabel).join(' → ')
              }}</span>
            </li>
          </ul>
          <p v-if="result.sources_redacted">Some inheritance sources are not available to you.</p>
          <p v-if="result.sources_truncated || result.inherited_from.length > sources.length">
            Additional sources are available in the item's classification details.
          </p>
        </template>
      </template>
      <slot name="explanation" />
    </template>
  </div>
</template>
<style scoped>
.classification-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  font-size: var(--font-size-badge);
  font-weight: 600;
  line-height: var(--line-height-heading);
  max-width: 100%;
  white-space: normal;
  overflow-wrap: normal;
  word-break: normal;
  text-align: center;
  background: var(--bg-subtle);
  color: var(--fg-secondary);
}
.classification-badge svg {
  width: var(--space-3);
  height: var(--space-3);
  flex: none;
}
.classification-badge--success {
  background: var(--status-success-bg);
  color: var(--status-success);
}
.classification-badge--info {
  background: var(--status-info-bg);
  color: var(--status-info);
}
.classification-badge--warning {
  background: var(--status-warning-bg);
  color: var(--status-warning);
}
.classification-badge--danger {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}
.classification-badge--prominent {
  text-transform: uppercase;
}
.classification-badge--linked {
  text-decoration: none;
}
.classification-badge--linked:hover {
  text-decoration: underline;
}
.classification-badge:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.classification-tooltip {
  /* One compact, theme-aware explanation accompanies every entity classification badge. */
  position: fixed;
  inset: auto;
  margin: 0;
  width: min(22rem, calc(100vw - var(--space-4)));
  max-width: calc(100% - var(--space-4));
  max-height: calc(100dvh - var(--space-4));
  overflow: auto;
  padding: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  box-shadow: var(--shadow-xs);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
  text-align: left;
  overflow-wrap: anywhere;
}
.classification-tooltip__heading {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--link-color);
  padding-bottom: var(--space-2);
  margin-bottom: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
}
.classification-tooltip__heading svg {
  width: var(--space-4);
  height: var(--space-4);
}
.classification-tooltip p {
  margin: var(--space-1) 0;
  color: var(--fg-secondary);
}
.classification-tooltip ul {
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
}
.classification-tooltip li + li {
  margin-top: var(--space-2);
}
.classification-tooltip__path {
  display: block;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}
</style>
