<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import { CalendarDays, ChartNoAxesColumnIncreasing, List, Play, UserRound } from '@lucide/vue';
import { nextTick, ref } from 'vue';
import { ApiError } from '../../services/auth';
import { startIssueRemediation } from '../../services/dataIssues';
import type { IssueDetail } from '../../services/generated/issue_detail';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';

const props = defineProps<{
  issueId: number;
  version: number;
  responsibleOwner: string;
  targetResolutionDate: string;
  priority: string;
  remediationActionCount: number | null;
}>();
const emit = defineEmits<{ close: []; completed: [issue: IssueDetail] }>();
const reviewedVersion = props.version;
const saving = ref(false);
const error = ref('');
const conflict = ref(false);
const errorElement = ref<HTMLParagraphElement | null>(null);
const description =
  'Move this issue from Planned to In progress and start working on the agreed remediation actions.';

function close() {
  if (!saving.value) emit('close');
}
async function start() {
  if (!(await contributions.check())) return;
  // Start the reviewed plan once; the server checks authority, stage and the captured version.
  if (saving.value || conflict.value) return;
  saving.value = true;
  error.value = '';
  try {
    const updated = await startIssueRemediation(props.issueId, {
      expected_version: reviewedVersion,
      reason: 'Remediation started from the agreed plan.',
    });
    emit('completed', updated);
  } catch (caught) {
    conflict.value = caught instanceof ApiError && caught.status === 409;
    error.value = conflict.value
      ? 'This issue changed while you were reviewing the plan. Cancel and reload the page before trying again.'
      : caught instanceof Error
        ? caught.message
        : 'Remediation could not be started. Please try again.';
  } finally {
    saving.value = false;
    if (error.value) {
      await nextTick();
      errorElement.value?.focus();
    }
  }
}
// Lifecycle forms retain their entered draft when Quality & remediation becomes restricted.
const contributions = useContributionAccess(
  'data_issue',
  () => ({ resourceId: props.issueId }),
  'contribute',
);
</script>

<template>
  <MarketplaceDialog
    class="in-progress-dialog"
    title="Start remediation"
    :description="description"
    :busy="saving"
    aria-modal="true"
    @close="close"
    @keydown.esc.prevent.stop="close"
  >
    <template #heading="{ titleId }">
      <div class="in-progress-heading">
        <span class="in-progress-icon"><Play :size="28" aria-hidden="true" /></span>
        <div>
          <h2 :id="titleId">Start remediation</h2>
          <p :id="`${titleId}-description`">{{ description }}</p>
        </div>
      </div>
    </template>
    <dl class="in-progress-summary">
      <div>
        <dt><UserRound aria-hidden="true" /><span>Responsible owner</span></dt>
        <dd>{{ responsibleOwner }}</dd>
      </div>
      <div>
        <dt><CalendarDays aria-hidden="true" /><span>Target resolution date</span></dt>
        <dd>{{ targetResolutionDate }}</dd>
      </div>
      <div>
        <dt><ChartNoAxesColumnIncreasing aria-hidden="true" /><span>Priority</span></dt>
        <dd>
          <span class="in-progress-priority">{{ priority }}</span>
        </dd>
      </div>
      <div>
        <dt><List aria-hidden="true" /><span>Remediation actions</span></dt>
        <dd v-if="remediationActionCount === null">Unavailable</dd>
        <dd v-else>
          {{ remediationActionCount }} {{ remediationActionCount === 1 ? 'action' : 'actions' }}
        </dd>
      </div>
    </dl>
    <p v-if="error" ref="errorElement" class="tag-error" role="alert" tabindex="-1">
      {{ error }}
    </p>
    <template #footer>
      <button type="button" class="tag-button" autofocus :disabled="saving" @click="close">
        Cancel
      </button>
      <button
        type="button"
        class="tag-button in-progress-primary"
        :disabled="saving || conflict"
        @click="start"
      >
        {{ saving ? 'Starting…' : 'Start remediation' }}
      </button>
    </template>
  </MarketplaceDialog>
</template>

<style scoped>
.in-progress-dialog {
  width: min(calc(var(--tag-management-width) - var(--space-9)), calc(100vw - var(--space-8)));
  max-width: none;
  max-height: calc(100dvh - var(--space-5));
  box-shadow: var(--typeahead-shadow);
}
.in-progress-dialog :deep(.tag-dialog__heading) {
  gap: var(--space-3);
  padding: var(--space-6) var(--space-6) var(--space-5);
}
.in-progress-dialog :deep(.tag-dialog__body) {
  padding: var(--space-2) var(--space-6) var(--space-4);
}
.in-progress-heading {
  display: flex;
  align-items: flex-start;
  gap: var(--space-5);
  min-width: 0;
}
.in-progress-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: var(--space-9);
  height: var(--space-9);
  border-radius: var(--radius-card);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
}
.in-progress-heading h2 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-brand);
  line-height: 1.2;
}
.in-progress-heading p {
  margin: 0;
  font-size: var(--font-size-body);
  line-height: 1.5;
}
.in-progress-summary {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: var(--space-4) var(--space-5);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  font-size: var(--font-size-control);
}
.in-progress-summary > div {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
  align-items: center;
  gap: var(--space-4);
  min-height: var(--space-7);
}
.in-progress-summary dt {
  display: grid;
  grid-template-columns: var(--space-5) minmax(0, 1fr);
  align-items: center;
  gap: var(--space-4);
  color: var(--fg-secondary);
}
.in-progress-summary dd {
  margin: 0;
  color: var(--fg-heading);
  font-weight: 500;
  overflow-wrap: anywhere;
}
.in-progress-priority {
  display: inline-flex;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-pill);
  background: var(--entity-data-domain-background);
  color: var(--entity-data-domain-color);
  font-weight: 600;
}
.in-progress-dialog :deep(.tag-dialog__footer) {
  padding: var(--space-4) var(--space-6);
}
.in-progress-dialog .tag-button {
  min-height: var(--space-8);
  padding-inline: var(--space-7);
}
.in-progress-primary {
  border-color: transparent;
  background: color-mix(in srgb, var(--entity-data-domain-primary) 80%, var(--workspace-navy));
  color: var(--neutral-000);
}
.in-progress-primary:hover:not(:disabled) {
  background: color-mix(in srgb, var(--entity-data-domain-primary) 70%, var(--workspace-navy));
  color: var(--neutral-000);
}
@media (max-width: 640px) {
  .in-progress-dialog {
    width: calc(100vw - var(--space-5));
  }
  .in-progress-heading {
    gap: var(--space-3);
  }
  .in-progress-dialog :deep(.tag-dialog__heading) {
    padding: var(--space-4);
  }
  .in-progress-dialog :deep(.tag-dialog__body) {
    padding-inline: var(--space-4);
  }
  .in-progress-icon {
    width: var(--space-8);
    height: var(--space-8);
  }
  .in-progress-heading h2 {
    font-size: var(--font-size-section-title);
  }
  .in-progress-summary > div {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-1);
    padding-block: var(--space-1);
  }
  .in-progress-summary dd {
    padding-left: calc(var(--space-5) + var(--space-4));
  }
  .in-progress-dialog :deep(.tag-dialog__footer) {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }
  .in-progress-dialog .tag-button {
    padding-inline: var(--space-2);
  }
}
</style>
