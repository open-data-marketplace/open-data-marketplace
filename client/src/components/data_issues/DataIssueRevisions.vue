<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { getIssueRevisions } from '../../services/dataIssues';
import type { IssueRevisionRead } from '../../services/generated/issue_revision_read';
import { historyEventTitle, historyVersion } from '../../services/dataIssueHistory';

const props = defineProps<{ issueId: number; version: number }>();
const emit = defineEmits<{ select: [id: number] }>();
const revisions = ref<IssueRevisionRead[]>([]);
const loading = ref(false);
const error = ref('');
let requestNumber = 0;

// Refresh after each issue write so the history includes the new immutable state.
async function load(): Promise<void> {
  const request = ++requestNumber;
  revisions.value = [];
  loading.value = true;
  error.value = '';
  try {
    const result = await getIssueRevisions(props.issueId);
    if (request === requestNumber) revisions.value = result;
  } catch (caught) {
    if (request === requestNumber)
      error.value = caught instanceof Error ? caught.message : 'Could not load issue versions.';
  } finally {
    if (request === requestNumber) loading.value = false;
  }
}
onMounted(() => void load());
watch(
  () => [props.issueId, props.version],
  () => void load(),
);
onBeforeUnmount(() => {
  requestNumber++;
});
</script>

<template>
  <section class="issue-revisions" aria-labelledby="issue-revisions-title">
    <h3 id="issue-revisions-title">Versions</h3>
    <p v-if="error" role="alert">{{ error }} <button type="button" @click="load">Retry</button></p>
    <p v-if="loading" role="status">Loading versions…</p>
    <p v-else-if="!revisions.length && !error">No versions recorded yet.</p>
    <ol v-else class="issue-revisions__list">
      <li v-for="revision in revisions" :key="revision.id">
        <button type="button" aria-haspopup="dialog" @click="emit('select', revision.id)">
          {{ historyVersion(revision.revision_number, revision.status) }}
        </button>
        <span
          >{{ historyEventTitle(revision.change_type) }} ·
          {{ revision.actor_name ?? 'System' }}</span
        >
      </li>
    </ol>
  </section>
</template>

<style scoped>
.issue-revisions {
  margin-bottom: var(--space-6);
}
.issue-revisions__list {
  display: grid;
  gap: var(--space-2);
  padding-left: var(--space-5);
}
.issue-revisions__list li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.issue-revisions__list button {
  flex-shrink: 0;
  white-space: nowrap;
  color: var(--link-color);
  background: transparent;
  border: 0;
  cursor: pointer;
  text-align: left;
}
.issue-revisions__list button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--space-1);
}
.issue-revisions__list span {
  color: var(--fg-secondary);
}
@media (max-width: 600px) {
  .issue-revisions__list li {
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-1);
  }
}
</style>
