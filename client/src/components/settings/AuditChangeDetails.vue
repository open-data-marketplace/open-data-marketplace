<script setup lang="ts">
import { computed, ref } from 'vue';
import { ArrowRight, Copy, Layers } from '@lucide/vue';
import type { AuditExplorerEntry } from '../../services/generated/audit_explorer_entry';
import type { AuditSubjectLink } from '../../services/generated/audit_subject_link';
import {
  actorLabels,
  object,
  readable,
  sourceLabels,
  stateText,
  timestamp,
  subjectTitle,
} from '../../services/auditPresentation';

const props = defineProps<{ event: AuditExplorerEntry }>();
const emit = defineEmits<{ subject: [value: AuditSubjectLink] }>();
const message = ref('');
// Differences retain their recorded state; a redacted field never receives a guessed value.
const fields = computed(() =>
  Object.entries(props.event.changes ?? {}).map(([name, value]) => {
    const change = object(value);
    return {
      name,
      redacted: change?.value_policy === 'redacted',
      changed: change?.changed !== false,
      before: stateText(change?.before),
      after: stateText(change?.after),
      removed: object(change?.after)?.reason === 'missing',
    };
  }),
);
const identifiers = computed(() =>
  [
    ['Event ID', props.event.event_id ?? String(props.event.id)],
    ['Request ID', props.event.request_id],
    ['Correlation ID', props.event.correlation_id],
    ['Operation ID', props.event.operation_id],
    ['Transaction ID', props.event.transaction_id],
  ].filter((pair): pair is [string, string] => Boolean(pair[1])),
);
async function copy(value: string) {
  // Copy failure is actionable and leaves every identifier selectable for manual copying.
  try {
    await navigator.clipboard.writeText(value);
    message.value = 'Identifier copied.';
  } catch {
    message.value = 'Copy failed. Select the identifier and copy it manually.';
  }
}
</script>

<template>
  <div class="audit-change-details">
    <div class="change-fields">
      <h4>Change details</h4>
      <p v-if="!fields.length" class="muted">
        Structured differences were not recorded for this event.
      </p>
      <div v-for="field in fields" :key="field.name" class="field-change">
        <strong>{{ readable(field.name) }}</strong>
        <span v-if="field.redacted" class="muted">{{
          field.changed ? 'Changed · values redacted' : 'No change recorded · values redacted'
        }}</span>
        <template v-else>
          <template v-for="side in ['before', 'after'] as const" :key="side">
            <ArrowRight v-if="side === 'after'" class="diff-arrow" aria-hidden="true" />
            <details v-if="field[side].length > 160" class="long-value" :class="side">
              <summary>
                <span class="sr-only">{{ readable(side) }}: </span>{{ field[side].slice(0, 160) }}…
                <span>Show full value</span>
              </summary>
              <pre>{{ field[side] }}</pre>
            </details>
            <span
              v-else
              class="field-value"
              :class="[side, { removed: field.removed && side === 'before' }]"
              ><span class="sr-only">{{ readable(side) }}: </span>{{ field[side] }}</span
            >
          </template>
        </template>
      </div>
      <p class="attribution">
        Actor: {{ event.actor_label }} · {{ actorLabels[event.actor_kind]
        }}<template v-if="event.credential_id"> · Credential #{{ event.credential_id }}</template
        ><template v-if="event.on_behalf_of_user_id">
          · On behalf of User #{{ event.on_behalf_of_user_id }}</template
        >
        · {{ event.source ? sourceLabels[event.source] : 'Source not recorded' }} ·
        {{ timestamp(event.timestamp) }}
      </p>
      <details class="correlation">
        <summary>Event identifiers and context</summary>
        <dl>
          <template v-for="[label, value] in identifiers" :key="label"
            ><dt>{{ label }}</dt>
            <dd>
              <code>{{ value }}</code
              ><button
                type="button"
                class="icon-button"
                :aria-label="`Copy ${label}`"
                @click="copy(value)"
              >
                <Copy aria-hidden="true" />
              </button></dd
          ></template>
        </dl>
        <p>Physical record: {{ event.object_type }} #{{ event.object_id }}</p>
        <p v-if="event.event_category">Category: {{ readable(event.event_category) }}</p>
        <p>Schema version: {{ event.schema_version ?? 1 }}</p>
        <pre v-if="event.event_metadata">{{ JSON.stringify(event.event_metadata, null, 2) }}</pre>
      </details>
      <p v-if="message" role="status">{{ message }}</p>
    </div>
    <div v-if="event.subjects.length" class="linked-subjects">
      <h4>Linked subjects</h4>
      <button
        v-for="subject in event.subjects"
        :key="`${subject.subject_type}:${subject.subject_id}`"
        type="button"
        class="subject-chip"
        :title="`Filter by ${subject.subject_type} #${subject.subject_id}`"
        @click="emit('subject', subject)"
      >
        <Layers aria-hidden="true" /><span
          >{{ subjectTitle(subject.subject_type)
          }}<small
            >{{ subject.display_name ?? `#${subject.subject_id}` }} ·
            {{ subject.relationship }}</small
          ></span
        >
      </button>
    </div>
  </div>
</template>

<style scoped>
/* Evidence stays compact until the administrator asks for complete values or correlation. */
.audit-change-details {
  display: grid;
  grid-template-columns: 1.5fr 1fr;
  gap: var(--space-5);
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  font-size: var(--font-size-caption);
}
h4,
p {
  margin: 0;
}
h4 {
  margin-bottom: var(--space-2);
}
.field-change {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}
.field-change strong {
  font-weight: var(--font-weight-semibold);
}
.field-value,
.long-value {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);

  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.before {
  background: var(--bg-canvas);
  color: var(--fg-secondary);
}
.after {
  background: var(--revision-added-background);
  color: var(--revision-added-color);
}
.removed {
  background: var(--revision-deleted-background);
  color: var(--revision-deleted-color);
}
.diff-arrow {
  width: var(--entity-icon-xs);
  height: var(--entity-icon-xs);
  align-self: center;
}
.muted,
.attribution {
  color: var(--fg-secondary);
}
.attribution {
  margin-top: var(--space-2);
  line-height: var(--line-height-body);
}
.linked-subjects {
  padding-left: var(--space-5);
  border-left: var(--border-width) solid var(--border-default);
}
.subject-chip {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0 var(--space-2) var(--space-2) 0;
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--status-info-bg);
  color: var(--status-info);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.subject-chip svg {
  width: var(--entity-icon-xs);
  height: var(--entity-icon-xs);
  flex-shrink: 0;
}
.subject-chip small {
  display: block;
  color: inherit;
}
.correlation {
  margin-top: var(--space-2);
}
summary {
  cursor: pointer;
  overflow-wrap: anywhere;
}
dl {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-2);
}
dd {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  overflow-wrap: anywhere;
}
pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: inherit;
}
@media (width <= 900px) {
  .audit-change-details {
    grid-template-columns: minmax(0, 1fr);
  }
  .linked-subjects {
    padding-left: 0;
    border-left: 0;
  }
}
</style>
