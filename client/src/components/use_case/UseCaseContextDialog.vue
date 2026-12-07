<script setup lang="ts">
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { X } from '@lucide/vue';
import { validateUseCaseContext } from '../../services/useCases';
import { validateIssueContext } from '../../services/dataIssues';
import type { UseCaseContextDraft } from '../../services/generated/use_case_context_draft';
import type { IssueContextDraft } from '../../services/generated/issue_context_draft';
import type { IssueCreate } from '../../services/generated/issue_create';
import type { SubjectWrite } from '../../services/generated/subject_write';

const props = defineProps<{
  open: boolean;
  replacesText: boolean;
  domainId?: number | null;
  issueSubject?: SubjectWrite;
  issueDomainId?: number | null;
  issueCategory?: IssueCreate['category'];
}>();
const emit = defineEmits<{ close: [draft: UseCaseContextDraft | IssueContextDraft | null] }>();
// Retain the author's context while the native dialog is closed, without persisting it.
const dialog = ref<HTMLDialogElement | null>(null);
const editor = ref<HTMLDivElement | null>(null);
const content = ref('');
const busy = ref(false);
const error = ref('');
const draft = ref<UseCaseContextDraft | IssueContextDraft | null>(null);
const isIssue = computed(() => props.issueSubject !== undefined);
const issueDescription = computed(() => {
  // Give reporters a concrete example that matches the subject they are viewing.
  if (props.issueCategory === 'QUALITY')
    return "Paste observations, check results or meeting notes. We'll draft the quality concern and expected outcome.";
  const subject = props.issueSubject?.subject_type.replace(/_/g, ' ') ?? 'data';
  return `Paste notes about this ${subject}. We'll draft the issue details and suggest an issue type.`;
});
const canValidate = computed(() => !!content.value.trim() && content.value.length <= 20000);
let controller: AbortController | null = null;
let requestId = 0;

function changed() {
  // A result is valid only for the exact context that produced it.
  content.value = (editor.value?.innerText ?? editor.value?.textContent ?? '').trim();
  draft.value = null;
  error.value = '';
}

function safeContent(node: Node): Node {
  // Keep document structure and emphasis while discarding executable content and all attributes.
  if (node.nodeType === Node.TEXT_NODE) return document.createTextNode(node.textContent ?? '');
  const fragment = document.createDocumentFragment();
  if (!(node instanceof HTMLElement)) return fragment;
  if (
    ['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'SVG', 'MATH', 'TEMPLATE'].includes(
      node.tagName,
    )
  )
    return fragment;
  const tags = ['P', 'DIV', 'BR', 'B', 'STRONG', 'I', 'EM', 'U', 'UL', 'OL', 'LI', 'BLOCKQUOTE'];
  const target = tags.includes(node.tagName)
    ? document.createElement(node.tagName.toLowerCase())
    : fragment;
  node.childNodes.forEach((child) => target.appendChild(safeContent(child)));
  return target;
}

function paste(event: ClipboardEvent) {
  // Sanitize rich clipboard content before it can enter the live document.
  event.preventDefault();
  if (busy.value || !editor.value || !event.clipboardData) return;
  const fragment = document.createDocumentFragment();
  const html = event.clipboardData.getData('text/html');
  if (html) {
    const template = document.createElement('template');
    template.innerHTML = html;
    template.content.childNodes.forEach((node) => fragment.append(safeContent(node)));
  } else fragment.append(document.createTextNode(event.clipboardData.getData('text/plain')));
  const selection = window.getSelection();
  if (selection?.rangeCount && editor.value.contains(selection.anchorNode)) {
    const range = selection.getRangeAt(0);
    range.deleteContents();
    const last = fragment.lastChild;
    range.insertNode(fragment);
    if (last) {
      range.setStartAfter(last);
      range.collapse(true);
      selection.removeAllRanges();
      selection.addRange(range);
    }
  } else editor.value.append(fragment);
  changed();
}

function format(command: string) {
  // Apply familiar formatting only within this context editor, preserving its selection.
  if (busy.value) return;
  editor.value?.focus();
  document.execCommand(command, false);
  changed();
}

async function validate() {
  // Validation prepares editable fields; the parent form handles the eventual save.
  if (busy.value || !canValidate.value) return;
  const current = ++requestId;
  controller = new AbortController();
  busy.value = true;
  error.value = '';
  draft.value = null;
  try {
    const result = isIssue.value
      ? await validateIssueContext(
          {
            context: content.value,
            subject: props.issueSubject!,
            data_domain_id: props.issueDomainId ?? null,
            category: props.issueCategory ?? null,
          },
          controller.signal,
        )
      : await validateUseCaseContext(
          { context: content.value, domain_id: props.domainId ?? null },
          controller.signal,
        );
    if (current === requestId) draft.value = result;
  } catch (caught) {
    if (current === requestId)
      error.value =
        caught instanceof Error
          ? caught.message
          : 'Context could not be validated. Please try again.';
  } finally {
    if (current === requestId) busy.value = false;
  }
}

function close(event?: Event) {
  // Closing before validation preserves the form; closing afterward applies the reviewed result.
  event?.preventDefault();
  const finish = () => {
    requestId++;
    controller?.abort();
    busy.value = false;
    dialog.value?.close();
    const result = draft.value;
    if (!result) {
      content.value = '';
      if (editor.value) editor.value.innerHTML = '';
    }
    draftGuard.markSaved();
    emit('close', result);
  };
  if (draft.value) {
    draftGuard.markSaved();
    finish();
  } else void draftGuard.run(finish);
}

watch(
  () => [
    props.domainId,
    props.issueSubject?.subject_type,
    props.issueSubject?.subject_id,
    props.issueDomainId,
    props.issueCategory,
  ],
  () => {
    // A draft from a different Data Domain must never replace the current form.
    requestId++;
    controller?.abort();
    busy.value = false;
    draft.value = null;
    error.value = '';
  },
);

watch(
  () => props.open,
  async (open) => {
    // Reopening never silently reapplies an earlier result over the author's subsequent edits.
    if (!open) return;
    draft.value = null;
    error.value = '';
    await nextTick();
    dialog.value?.showModal();
    editor.value?.focus();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  // A late provider response must not update a closed or navigated-away editor.
  requestId++;
  controller?.abort();
  dialog.value?.close();
});
const draftGuard = useUnsavedChanges(() => content.value);
</script>

<template>
  <dialog
    ref="dialog"
    class="context-dialog"
    aria-labelledby="use-case-context-title"
    aria-describedby="use-case-context-description"
    @cancel="close"
  >
    <header class="context-dialog__header">
      <div>
        <h2 id="use-case-context-title">
          Generate {{ isIssue ? 'issue' : 'use case' }} from context
        </h2>
        <p id="use-case-context-description">
          {{
            isIssue
              ? issueDescription
              : "Paste a brief, email or meeting notes. We'll draft the name, description and business objective, plus strategic suggestions supported by your notes."
          }}
        </p>
      </div>
      <button type="button" class="icon-button" aria-label="Close context dialog" @click="close">
        <X aria-hidden="true" />
      </button>
    </header>
    <div class="context-dialog__body" :aria-busy="busy">
      <label id="use-case-context-label">{{
        isIssue ? 'Issue context' : 'Business context'
      }}</label>
      <div class="context-rich-box">
        <div class="context-rich-toolbar" role="toolbar" aria-label="Context formatting">
          <button
            type="button"
            aria-label="Bold"
            :disabled="busy"
            @mousedown.prevent
            @click="format('bold')"
          >
            <strong>B</strong>
          </button>
          <button
            type="button"
            aria-label="Italic"
            :disabled="busy"
            @mousedown.prevent
            @click="format('italic')"
          >
            <em>I</em>
          </button>
          <button
            type="button"
            aria-label="Bulleted list"
            :disabled="busy"
            @mousedown.prevent
            @click="format('insertUnorderedList')"
          >
            • List
          </button>
        </div>
        <div
          ref="editor"
          class="context-rich-editor"
          :contenteditable="!busy"
          role="textbox"
          aria-multiline="true"
          aria-labelledby="use-case-context-label"
          aria-describedby="use-case-context-help"
          :aria-disabled="busy"
          @input="changed"
          @paste="paste"
          @drop.prevent
        />
      </div>
      <p id="use-case-context-help">
        Paste formatted text from your document. Up to 20,000 characters. Only the text is sent for
        generation.
      </p>
      <p v-if="content.length > 20000" class="context-dialog__error" role="alert">
        Shorten the context to 20,000 characters or fewer.
      </p>
      <p v-if="replacesText" class="context-dialog__hint">
        {{
          isIssue
            ? 'After validation, closing this dialog replaces existing issue fields with supported suggestions. Review the issue type, suggested assignee and evidence link.'
            : 'After validation, closing this dialog replaces the text fields and fills strategic suggestions only if no strategic fields are selected. Domain, owner, type and status stay as selected.'
        }}
      </p>
      <p v-if="busy" role="status">Validating context and preparing your draft...</p>
      <p v-if="error" class="context-dialog__error" role="alert">{{ error }}</p>
      <p v-if="draft" class="context-dialog__success" role="status">
        Context validated. Close this dialog to pre-fill the
        {{ isIssue ? 'issue details' : 'text fields and supported strategic suggestions' }}, then
        review and edit before {{ isIssue ? 'submitting the issue' : 'creating the use case' }}.
      </p>
    </div>
    <footer class="context-dialog__footer">
      <p>Nothing is saved until you {{ isIssue ? 'submit the issue' : 'create the use case' }}.</p>
      <div>
        <button type="button" class="button button-secondary" @click="close">
          {{ draft ? 'Close and fill fields' : 'Close' }}
        </button>
        <button
          type="button"
          class="button button-primary"
          :disabled="busy || !canValidate || !!draft"
          @click="validate"
        >
          {{ busy ? 'Validating...' : 'Validate context' }}
        </button>
      </div>
    </footer>
  </dialog>
</template>

<style scoped>
.context-dialog {
  width: min(48rem, calc(100% - var(--space-6)));
  max-width: 48rem;
  max-height: calc(100dvh - var(--space-6));
  padding: 0;
  overflow-y: auto;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.context-dialog__header,
.context-dialog__body,
.context-dialog__footer {
  padding: var(--space-5);
}
.context-dialog__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-4) var(--space-5);
  border-bottom: var(--border-width) solid var(--border-default);
}
.context-dialog h2 {
  margin: 0 0 var(--space-2);
  font-size: var(--font-size-section-title);
}
.context-dialog p {
  margin: 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.context-dialog__body {
  display: grid;
  gap: var(--space-3);
}
.context-dialog__body label {
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-semibold);
}
.context-rich-box {
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.context-rich-toolbar {
  display: flex;
  gap: var(--space-2);
  padding: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-default);
  background: var(--bg-subtle);
}
.context-rich-toolbar button {
  min-width: var(--space-7);
  min-height: var(--space-7);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-primary);
  font: inherit;
}
.context-rich-toolbar button:hover:not(:disabled) {
  background: var(--bg-surface);
}
.context-rich-editor {
  min-height: 16rem;
  max-height: 24rem;
  padding: var(--space-4);
  overflow-y: auto;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  line-height: var(--line-height-body);
}
.context-rich-editor[aria-disabled='true'] {
  opacity: var(--disabled-opacity);
}
.context-dialog__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
  border-top: var(--border-width) solid var(--border-default);
}
.context-dialog__footer > div {
  display: flex;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.context-dialog .context-dialog__error {
  color: var(--status-danger);
}
.context-dialog .context-dialog__success {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background: var(--status-success-bg);
  color: var(--status-success);
}
</style>
