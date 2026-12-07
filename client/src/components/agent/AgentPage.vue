<script setup lang="ts">
import { assistantDisplayName, branding } from '../../services/branding';
import EntityIcon from '../shared/EntityIcon.vue';
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue';
import {
  ArrowUpRight,
  ChevronDown,
  Database,
  MessageCircle,
  Network,
  Plus,
  Sparkles,
  Trash2,
  X,
} from '@lucide/vue';
import MarketplacePage from '../shared/MarketplacePage.vue';
import agentArtwork from '../../assets/hero-agent-calm.svg?no-inline';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import AgentExecutionCard from './AgentExecutionCard.vue';
import AgentResponseContent from './AgentResponseContent.vue';
import AssistantComposer from './AssistantComposer.vue';
import AssistantHeader from './AssistantHeader.vue';
import AssistantSuggestions from './AssistantSuggestions.vue';
import AgentInvestigationEvidence from './AgentInvestigationEvidence.vue';
import {
  createAgentConversation,
  deleteAgentConversation,
  deleteAllAgentConversations,
  getAgentConversation,
  getAgentEvidence,
  getAgentInvestigation,
  listAgentConversations,
  streamAgentMessage,
} from '../../services/agentChat';
import type { ChatConversation } from '../../services/generated/chat_conversation';
import type { ChatSource } from '../../services/generated/chat_source';
import type { AssistantPageContext } from '../../services/generated/assistant_page_context';
import type { EvidenceEnvelope } from '../../services/generated/evidence_envelope';
import type { InvestigationContext } from '../../services/generated/investigation_context';
import {
  conversationEntities,
  conversationTitle,
  entityKey,
  entityRoute,
  type AgentConversation,
  type AgentEntity,
  type AgentEntityType,
  type AgentTurn,
} from './agentExperience';

const emit = defineEmits<{ navigate: [route: string]; close: [] }>();
const props = defineProps<{
  currentUserId: number;
  compact?: boolean;
  compactScope?: 'data-product' | 'use-case' | 'maturity';
  pageContext?: AssistantPageContext;
  pageScopeLabel?: string;
}>();

const ENTITY_TYPES: AgentEntityType[] = [
  'data_product',
  'use_case',
  'business_term',
  'data_asset',
  'data_domain',
  'data_issue',
  'source_system',
  'access_request',
];
const EXAMPLE_PROMPTS = [
  'Find customer-related data products',
  'Show use cases related to retention',
  'What does customer lifetime value mean?',
  'Find data products connected to policy renewal',
];
const DATA_PRODUCT_EXAMPLE_PROMPTS = [
  'Find data for customer analytics',
  'What can I use for risk reporting?',
  'Help me find a data product for marketing',
  "I'm not sure yet, help me explore",
];
const USE_CASE_EXAMPLE_PROMPTS = [
  'Find existing use cases for customer retention',
  'What business value is described in similar use cases?',
  'Which use cases in my domain use existing data products?',
  "I'm exploring an idea—help me find relevant examples",
];
const MATURITY_EXAMPLE_PROMPTS = [
  'How many Customer Data Products have registered reuse?',
  'Which products lack both Business Terms and contracted consumers?',
  'Which Source Systems account for most missing descriptions?',
];
const userQuestion = ref('');
const composer = ref<InstanceType<typeof AssistantComposer> | null>(null);
const messageRegion = ref<HTMLElement | null>(null);
const conversations = ref<AgentConversation[]>([]);
const activeConversationId = ref<string | null>(null);
const storageMessage = ref('');
const investigation = ref<InvestigationContext | null>(null);
const latestEvidence = ref<EvidenceEnvelope | null>(null);
const evidenceContinuation = ref<string | null>(null);
const storageKey = `marketplace:assistant-conversation:${props.currentUserId}`;
const historyOpen = ref(false);
const submitting = ref(false);
const deleteDialog = ref<HTMLDialogElement | null>(null);
const pendingDelete = ref<AgentConversation | null>(null);
const deleting = ref(false);
const deletingAll = ref(false);
const deleteError = ref('');
const newConversationButton = ref<HTMLButtonElement | null>(null);
const expandedResultTurns = ref(new Set<string>());
let activeRequest: AbortController | undefined;
let requestSequence = 0;
let readingEarlierMessages = false;
let programmaticScrollPosition: number | null = null;

const activeConversation = computed(
  () =>
    conversations.value.find((conversation) => conversation.id === activeConversationId.value) ??
    null,
);
const activeEntities = computed(() => conversationEntities(activeConversation.value));
const currentEntity = computed(
  () =>
    activeEntities.value.find(
      (entity) => entityKey(entity) === activeConversation.value?.selectedEntityKey,
    ) ??
    activeEntities.value[0] ??
    null,
);
const currentTurn = computed(() => {
  const turns = activeConversation.value?.turns ?? [];
  return turns[turns.length - 1] ?? null;
});
const lastReadyTurn = computed(
  () =>
    [...(activeConversation.value?.turns ?? [])]
      .reverse()
      .find((turn) => turn.status === 'ready') ?? null,
);
const conversationCounts = computed(() => {
  const counts = new Map<AgentEntityType, number>();
  for (const entity of activeEntities.value) {
    counts.set(entity.entityType, (counts.get(entity.entityType) ?? 0) + 1);
  }
  return ENTITY_TYPES.filter((type) => counts.has(type)).map(
    (type) =>
      `${counts.get(type)} ${counts.get(type) === 1 ? entityLabel(type).toLowerCase() : entityPlural(type)}`,
  );
});
const todayConversations = computed(() =>
  sortedConversations.value.filter((conversation) => isToday(conversation.updatedAt)),
);
const olderConversations = computed(() =>
  sortedConversations.value.filter((conversation) => !isToday(conversation.updatedAt)),
);
const sortedConversations = computed(() =>
  [...conversations.value].sort(
    (first, second) => Date.parse(second.updatedAt) - Date.parse(first.updatedAt),
  ),
);
const activeQuestions = computed(() => activeConversation.value?.turns ?? []);
const compactScope = computed(() => props.compactScope ?? 'data-product');
const compactPrompts = computed(() =>
  compactScope.value === 'maturity'
    ? MATURITY_EXAMPLE_PROMPTS
    : compactScope.value === 'use-case'
      ? USE_CASE_EXAMPLE_PROMPTS
      : DATA_PRODUCT_EXAMPLE_PROMPTS,
);
const followUpPrompts = computed(() => {
  if (submitting.value) return [];
  const entities = lastReadyTurn.value?.entities ?? [];
  if (!entities.length) {
    return lastReadyTurn.value
      ? props.compact
        ? compactPrompts.value.slice(0, 2)
        : [EXAMPLE_PROMPTS[1], EXAMPLE_PROMPTS[2]]
      : [];
  }
  if (props.compact && compactScope.value === 'use-case') {
    const firstUseCase = entities.find((entity) => entity.entityType === 'use_case');
    return firstUseCase
      ? [
          `Find use cases similar to ${firstUseCase.name}`,
          `Which Data Products are linked to ${firstUseCase.name}?`,
        ]
      : [];
  }
  const firstProduct = entities.find((entity) => entity.entityType === 'data_product');
  if (props.compact) {
    return firstProduct ? [`Find alternatives to ${firstProduct.name}`] : [];
  }
  const firstUseCase = entities.find((entity) => entity.entityType === 'use_case');
  const firstTerm = entities.find((entity) => entity.entityType === 'business_term');
  const prompts = [];
  if (firstProduct) prompts.push(`Find business terms related to ${firstProduct.name}`);
  if (firstUseCase) prompts.push(`Find data products for ${firstUseCase.name}`);
  if (firstTerm) prompts.push(`Find use cases related to ${firstTerm.name}`);
  return prompts;
});

function sourceEntity(source: ChatSource): AgentEntity {
  // Cards use server-authorized source identities, never generated answer text.
  return {
    entityType: source.entity_type,
    id: source.entity_id,
    name: source.name,
    description: source.description,
    domain: source.domain,
    status: source.status,
    evidence: source.evidence,
  };
}

function restoredConversation(item: ChatConversation): AgentConversation {
  // Keep the existing presentation model while the server owns durable state.
  return {
    id: item.id,
    serverId: item.id,
    title: item.title,
    createdAt: item.created_at,
    updatedAt: item.updated_at,
    selectedEntityKey: null,
    turns: (item.turns ?? []).map((turn) => ({
      id: turn.id,
      requestId: turn.request_id ?? undefined,
      prompt: turn.prompt,
      submittedAt: turn.created_at,
      status: turn.status === 'completed' || turn.status === 'partial' ? 'ready' : 'error',
      entities: turn.sources.map(sourceEntity),
      degraded: turn.degraded,
      partial: turn.status === 'partial',
      answer: turn.answer,
    })),
  };
}

onMounted(async () => {
  // Product and Use Case popups retain their focused temporary behavior.
  if (props.compact && compactScope.value !== 'maturity') {
    if (!window.matchMedia?.('(pointer: coarse)').matches) {
      await nextTick();
      composer.value?.focus();
    }
    return;
  }
  // Saved chats remain available, but opening the standalone assistant always starts a fresh chat.
  const sequence = requestSequence;
  try {
    const history = await listAgentConversations();
    if (sequence !== requestSequence || submitting.value || conversations.value.length) return;
    conversations.value = history.map(restoredConversation);
    if (props.compact) {
      // The embedded maturity investigation retains its in-context continuation behavior.
      const saved = sessionStorage.getItem(storageKey);
      const target =
        conversations.value.find((item) => item.id === saved) ?? conversations.value[0];
      if (target) await selectConversation(target);
    }
  } catch {
    storageMessage.value =
      'Conversation history could not be loaded. You can retry by refreshing the page.';
  }
});

async function loadInvestigation(id: string) {
  // Server-owned references restore the latest currently authorized checked evidence.
  try {
    const view = await getAgentInvestigation(id);
    if (activeConversation.value?.serverId !== id) return;
    investigation.value = view.context;
    evidenceContinuation.value = view.context.active_finding_set ?? null;
    const refs = view.context.evidence_refs ?? [];
    const latest = refs[refs.length - 1];
    latestEvidence.value = latest ? await getAgentEvidence(id, latest) : null;
  } catch {
    latestEvidence.value = null;
  }
}

function isToday(value: string): boolean {
  const date = new Date(value);
  const today = new Date();
  return (
    date.getFullYear() === today.getFullYear() &&
    date.getMonth() === today.getMonth() &&
    date.getDate() === today.getDate()
  );
}

function timeLabel(value: string): string {
  return new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' }).format(
    new Date(value),
  );
}

function entityPlural(type: AgentEntityType): string {
  if (type === 'data_product') return 'data products';
  if (type === 'business_term') return 'business terms';
  if (type === 'data_asset') return 'data assets';
  if (type === 'data_domain') return 'data domains';
  if (type === 'data_issue') return 'data issues';
  if (type === 'source_system') return 'source systems';
  if (type === 'access_request') return 'access requests';
  return 'use cases';
}

function entityLabel(type: AgentEntityType): string {
  if (type === 'data_product') return 'Data product';
  if (type === 'business_term') return 'Business term';
  if (type === 'data_asset') return 'Data asset';
  if (type === 'data_domain') return 'Data Domain';
  if (type === 'data_issue') return 'Data Issue';
  if (type === 'source_system') return 'Source system';
  if (type === 'access_request') return 'Access request';
  return 'Use case';
}

function actionLabel(type: AgentEntityType): string {
  if (type === 'data_product') return 'View product';
  if (type === 'business_term') return 'View business term';
  if (type === 'data_asset') return 'View data asset';
  if (type === 'data_domain') return 'View Data Domain';
  if (type === 'data_issue') return 'View Data Issue';
  if (type === 'source_system') return 'View source system';
  if (type === 'access_request') return 'Review access request';
  return 'Explore use case';
}

function statusLabel(status: string): string {
  return status.replace(/_/g, ' ');
}

function conversationId(): string {
  return (
    globalThis.crypto?.randomUUID?.() ??
    `conversation-${Date.now()}-${Math.random().toString(36).slice(2)}`
  );
}

function stopActiveSearch() {
  requestSequence += 1;
  activeRequest?.abort();
  activeRequest = undefined;
  submitting.value = false;
  const turn = currentTurn.value;
  if (turn?.status === 'loading') {
    turn.status = 'error';
    turn.cancelled = true;
    turn.answer = '';
    turn.entities = [];
    turn.error = 'Response stopped. You can ask again.';
  }
}

async function startConversation() {
  // A fresh server identity remains available in history even before its first question.
  stopActiveSearch();
  activeConversationId.value = null;
  investigation.value = null;
  latestEvidence.value = null;
  sessionStorage.removeItem(storageKey);
  userQuestion.value = '';
  historyOpen.value = false;
  submitting.value = true;
  try {
    const created = restoredConversation(await createAgentConversation());
    conversations.value.unshift(created);
    activeConversationId.value = created.id;
    sessionStorage.setItem(storageKey, created.id);
  } catch {
    storageMessage.value = 'A new conversation could not be started. Please retry.';
  } finally {
    submitting.value = false;
  }
  void nextTick(() => composer.value?.focus());
}

async function selectConversation(conversation: AgentConversation) {
  // Reauthorize stored sources every time a conversation is selected.
  stopActiveSearch();
  activeConversationId.value = conversation.id;
  historyOpen.value = false;
  if (!conversation.serverId) return;
  const sequence = ++requestSequence;
  const controller = new AbortController();
  activeRequest = controller;
  try {
    const restored = restoredConversation(
      await getAgentConversation(conversation.serverId, controller.signal),
    );
    if (sequence !== requestSequence) return;
    const index = conversations.value.findIndex((item) => item.id === conversation.id);
    conversations.value[index] = restored;
    activeConversationId.value = restored.id;
    sessionStorage.setItem(storageKey, restored.id);
    void loadInvestigation(restored.id);
    storageMessage.value = '';
  } catch {
    if (!controller.signal.aborted)
      storageMessage.value = 'This conversation could not be restored. Please try again.';
  }
}

async function requestChatDeletion(conversation: AgentConversation) {
  // Keep deletion separate from chat selection and identify the chat being removed.
  deletingAll.value = false;
  pendingDelete.value = conversation;
  deleteError.value = '';
  await nextTick();
  deleteDialog.value?.showModal();
}

async function requestAllChatDeletion() {
  // Cleaning history includes both Today and Older chats and requires explicit confirmation.
  deletingAll.value = true;
  pendingDelete.value = null;
  deleteError.value = '';
  await nextTick();
  deleteDialog.value?.showModal();
}

function cancelChatDeletion() {
  // Cancel and Escape leave the conversation intact; pending requests cannot be dismissed.
  if (deleting.value) return;
  deleteDialog.value?.close();
  pendingDelete.value = null;
  deletingAll.value = false;
}

async function confirmChatDeletion() {
  // Remove history from the screen only after the database confirms deletion.
  const conversation = pendingDelete.value;
  const all = deletingAll.value;
  if ((!conversation && !all) || deleting.value) return;
  deleting.value = true;
  deleteError.value = '';
  if (all || conversation?.id === activeConversationId.value) stopActiveSearch();
  try {
    if (all) await deleteAllAgentConversations();
    else if (conversation?.serverId) await deleteAgentConversation(conversation.serverId);
    conversations.value = all
      ? []
      : conversations.value.filter((item) => item.id !== conversation?.id);
    const removedActiveChat = all || activeConversationId.value === conversation?.id;
    if (removedActiveChat) {
      activeConversationId.value = null;
      investigation.value = null;
      latestEvidence.value = null;
      sessionStorage.removeItem(storageKey);
      userQuestion.value = '';
      historyOpen.value = false;
    }
    deleting.value = false;
    cancelChatDeletion();
    await nextTick();
    if (removedActiveChat) composer.value?.focus();
    else newConversationButton.value?.focus();
  } catch {
    deleteError.value = all
      ? 'Your chats could not be deleted. Please try again.'
      : 'This chat could not be deleted. Please try again.';
  } finally {
    deleting.value = false;
  }
}

function selectEntity(entity: AgentEntity) {
  const conversation = activeConversation.value;
  if (!conversation) return;
  conversation.selectedEntityKey = entityKey(entity);
  conversation.updatedAt = new Date().toISOString();
}

function routeToEntity(entity: AgentEntity) {
  emit('navigate', entityRoute(entity));
}

function displayedResults(turn: AgentTurn): AgentEntity[] {
  const products = props.compact
    ? turn.entities.filter(
        (entity) =>
          entity.entityType === 'data_product' ||
          (compactScope.value === 'use-case' && entity.entityType === 'use_case'),
      )
    : turn.entities;
  return expandedResultTurns.value.has(turn.id) || !props.compact ? products : products.slice(0, 5);
}

function compactResultCount(turn: AgentTurn): number {
  return turn.entities.filter(
    (entity) =>
      entity.entityType === 'data_product' ||
      (compactScope.value === 'use-case' && entity.entityType === 'use_case'),
  ).length;
}

function compactResultLabel() {
  return compactScope.value === 'use-case' ? 'use cases and linked data products' : 'data products';
}

function toggleMoreResults(turn: AgentTurn) {
  const expanded = new Set(expandedResultTurns.value);
  if (expanded.has(turn.id)) expanded.delete(turn.id);
  else expanded.add(turn.id);
  expandedResultTurns.value = expanded;
}

function updateReadingPosition(event: Event) {
  const region = event.currentTarget as HTMLElement;
  if (
    programmaticScrollPosition !== null &&
    Math.abs(region.scrollTop - programmaticScrollPosition) <= 1
  ) {
    programmaticScrollPosition = null;
    readingEarlierMessages = false;
    return;
  }
  readingEarlierMessages = region.scrollHeight - region.scrollTop - region.clientHeight > 32;
}

function scrollToLatestMessage() {
  const region = messageRegion.value;
  if (!region) return;
  setMessageScrollPosition(region, region.scrollHeight - region.clientHeight);
}

function scrollToNewAnswer() {
  if (readingEarlierMessages) return;
  const region = messageRegion.value;
  const answer = region?.querySelector<HTMLElement>('.agent-turn:last-child .agent-answer');
  if (!region || !answer) return;
  setMessageScrollPosition(
    region,
    region.scrollTop + answer.getBoundingClientRect().top - region.getBoundingClientRect().top,
  );
}

function setMessageScrollPosition(region: HTMLElement, position: number) {
  const maximum = region.scrollHeight - region.clientHeight;
  const target = Math.max(0, Math.min(position, maximum));
  if (Math.abs(region.scrollTop - target) <= 1) return;
  programmaticScrollPosition = target;
  readingEarlierMessages = false;
  region.scrollTo({ top: target, behavior: 'instant' });
}

function newTurn(prompt: string): AgentTurn {
  return {
    id: conversationId(),
    prompt,
    submittedAt: new Date().toISOString(),
    status: 'loading',
    entities: [],
    degraded: false,
  };
}

function createConversation(turn: AgentTurn): AgentConversation {
  const now = turn.submittedAt;
  const conversation: AgentConversation = {
    id: conversationId(),
    title: conversationTitle(turn.prompt),
    createdAt: now,
    updatedAt: now,
    selectedEntityKey: null,
    turns: [turn],
  };
  conversations.value.unshift(conversation);
  activeConversationId.value = conversation.id;
  return conversations.value[0];
}

async function runSearch(conversation: AgentConversation, turn: AgentTurn) {
  // One abort controller owns creation, tool progress and answer streaming for this turn.
  stopActiveSearch();
  const sequence = ++requestSequence;
  const controller = new AbortController();
  activeRequest = controller;
  submitting.value = true;
  turn.status = 'loading';
  turn.entities = [];
  turn.answer = '';
  turn.error = '';
  turn.activity = 'Understanding your request...';
  turn.executionStep = 0;
  turn.cancelled = false;
  turn.degraded = false;
  let answerPositioned = false;
  try {
    if (!conversation.serverId) {
      const created = await createAgentConversation(controller.signal);
      if (sequence !== requestSequence) return;
      conversation.serverId = created.id;
      sessionStorage.setItem(storageKey, created.id);
    }
    turn.requestId = conversationId();
    await streamAgentMessage(
      conversation.serverId,
      {
        message: turn.prompt,
        request_id: turn.requestId,
        ...(props.compact && compactScope.value === 'use-case'
          ? { scope: 'use_case_inspiration' as const }
          : {}),
        ...(props.pageContext ? { page_context: props.pageContext } : {}),
      },
      (event) => {
        // Only reported stream milestones move the progress card; no timer invents activity.
        if (sequence !== requestSequence) return;
        if (event.type === 'message_started') {
          turn.activity = 'Understanding your request...';
        }
        if (event.type === 'tool_started') {
          turn.executionStep = Math.max(turn.executionStep ?? 0, 1);
          turn.activity =
            event.tool === 'search_marketplace'
              ? 'Searching marketplace metadata...'
              : 'Exploring Marketplace metadata...';
        }
        if (event.type === 'tool_completed') {
          turn.executionStep = Math.max(turn.executionStep ?? 0, 2);
          turn.activity = 'Reviewing retrieved marketplace evidence...';
        }
        if (event.type === 'answer_delta') {
          turn.executionStep = 4;
          turn.answer = (turn.answer ?? '') + (event.text ?? '');
          turn.activity = 'Writing an answer...';
          if (!answerPositioned) {
            answerPositioned = true;
            void nextTick(scrollToNewAnswer);
          }
        }
        if (event.type === 'sources_updated' || event.type === 'message_completed') {
          turn.entities = (event.sources ?? []).map(sourceEntity);
          turn.degraded = event.degraded ?? false;
          conversation.selectedEntityKey ??= turn.entities[0] ? entityKey(turn.entities[0]) : null;
        }
        if (event.type === 'message_completed') {
          turn.id = event.message_id;
          turn.answer = event.text;
          turn.status = 'ready';
          turn.partial = event.partial ?? false;
          if (conversation.serverId) void loadInvestigation(conversation.serverId);
          turn.activity = 'Response complete';
          answerPositioned = true;
          void nextTick(scrollToNewAnswer);
        }
      },
      controller.signal,
    );
    conversation.updatedAt = new Date().toISOString();
  } catch (error) {
    if (sequence !== requestSequence) return;
    turn.status = 'error';
    turn.cancelled = controller.signal.aborted;
    turn.answer = '';
    turn.entities = [];
    turn.error = controller.signal.aborted
      ? 'Response stopped.'
      : error instanceof Error
        ? error.message
        : 'Marketplace AI could not complete this response.';
  } finally {
    if (sequence === requestSequence) {
      submitting.value = false;
      activeRequest = undefined;
    }
  }
}

async function submitQuestion(prompt = userQuestion.value) {
  const trimmedPrompt = prompt.trim();
  if (!trimmedPrompt || submitting.value) return;
  const turn = newTurn(trimmedPrompt);
  let conversation = activeConversation.value;
  if (!conversation) {
    conversation = createConversation(turn);
  } else {
    conversation.turns.push(turn);
    conversation.title = conversationTitle(conversation.turns[0].prompt);
  }
  userQuestion.value = '';
  await nextTick(scrollToLatestMessage);
  const storedTurn = conversation.turns.find((item) => item.id === turn.id);
  if (storedTurn) await runSearch(conversation, storedTurn);
}

async function retryTurn(turn: AgentTurn) {
  // Restore uncertain delivery before retrying so a lost terminal event cannot duplicate work.
  const conversation = activeConversation.value;
  if (!conversation || turn.status !== 'error' || submitting.value) return;
  if (conversation.serverId && turn.requestId) {
    const sequence = ++requestSequence;
    const controller = new AbortController();
    activeRequest = controller;
    submitting.value = true;
    try {
      const latest = await getAgentConversation(conversation.serverId, controller.signal);
      if (sequence !== requestSequence) return;
      const persisted = latest.turns?.find((item) => item.request_id === turn.requestId);
      if (persisted?.status === 'completed' || persisted?.status === 'partial') {
        turn.id = persisted.id;
        turn.answer = persisted.answer;
        turn.entities = persisted.sources.map(sourceEntity);
        turn.degraded = persisted.degraded;
        turn.partial = persisted.status === 'partial';
        turn.status = 'ready';
        turn.cancelled = false;
        return;
      }
      if (persisted?.status === 'running') {
        turn.error = 'The previous response is still stopping. Please try again shortly.';
        return;
      }
    } catch {
      if (sequence === requestSequence)
        turn.error =
          'Conversation status could not be checked. Please retry when the connection is available.';
      return;
    } finally {
      if (sequence === requestSequence) {
        submitting.value = false;
        activeRequest = undefined;
      }
    }
    if (sequence !== requestSequence) return;
  }
  await runSearch(conversation, turn);
}

onUnmounted(() => activeRequest?.abort());
</script>

<template>
  <MarketplacePage
    class="agent-page entity-color-surface"
    :class="{ 'agent-page--compact': props.compact }"
    :embedded="props.compact"
    breadcrumb-route="ask-the-agent"
    title="Ask the Agent"
    title-id="agent-page-title"
    description="Find trusted data. Understand it. Put it to work."
    background="image"
    :image="agentArtwork"
    artwork="calm"
  >
    <template #leading>
      <span class="entity-icon entity-icon--soft entity-icon--xl entity-hero-icon">
        <Sparkles class="entity-icon__glyph" aria-hidden="true" />
      </span>
    </template>
    <dialog
      ref="deleteDialog"
      class="agent-delete-dialog"
      aria-labelledby="delete-chat-title"
      aria-describedby="delete-chat-description"
      :aria-busy="deleting"
      @cancel.prevent="cancelChatDeletion"
    >
      <h2 id="delete-chat-title">{{ deletingAll ? 'Delete all chats?' : 'Delete chat?' }}</h2>
      <p id="delete-chat-description">
        <template v-if="deletingAll">
          Delete all your chats, including older conversations, and all their messages? This cannot
          be undone.
        </template>
        <template v-else>
          Delete “{{ pendingDelete?.title }}” and all its messages? This cannot be undone.
        </template>
      </p>
      <p v-if="deleteError" class="agent-error-copy" role="alert">{{ deleteError }}</p>
      <div class="dialog-actions">
        <button
          class="button button-secondary"
          type="button"
          autofocus
          :disabled="deleting"
          @click="cancelChatDeletion"
        >
          Cancel
        </button>
        <button
          class="button button-danger agent-delete-confirm"
          type="button"
          :disabled="deleting"
          @click="confirmChatDeletion"
        >
          {{ deleting ? 'Deleting...' : deletingAll ? 'Delete all chats' : 'Delete chat' }}
        </button>
      </div>
    </dialog>
    <div class="agent-layout">
      <aside
        v-if="!props.compact"
        class="agent-history-panel"
        :class="{ 'agent-history-panel--open': historyOpen }"
        aria-label="Conversation history"
      >
        <div class="agent-sidebar-heading">
          <h2>Marketplace agent</h2>
          <button
            class="agent-drawer-close"
            type="button"
            aria-label="Close conversation history"
            @click="historyOpen = false"
          >
            <X aria-hidden="true" />
          </button>
        </div>
        <button
          ref="newConversationButton"
          class="agent-new-conversation"
          type="button"
          @click="startConversation"
        >
          <Plus aria-hidden="true" />
          <span>New conversation</span>
        </button>
        <div class="agent-history-list" aria-label="Saved conversations">
          <div v-if="sortedConversations.length" class="agent-history-list-heading">
            <h3 class="agent-list-label">Today</h3>
            <button class="agent-clean-all" type="button" @click="requestAllChatDeletion">
              Clean all
            </button>
          </div>
          <section v-if="todayConversations.length" aria-label="Today">
            <div
              v-for="conversation in todayConversations"
              :key="conversation.id"
              class="agent-history-item"
            >
              <button
                class="agent-history-row"
                :class="{ 'is-active': conversation.id === activeConversationId }"
                type="button"
                :aria-pressed="conversation.id === activeConversationId"
                @click="selectConversation(conversation)"
              >
                <MessageCircle aria-hidden="true" />
                <span class="agent-history-title">{{ conversation.title }}</span>
                <time :datetime="conversation.updatedAt">{{
                  timeLabel(conversation.updatedAt)
                }}</time>
              </button>
              <button
                class="agent-history-delete"
                type="button"
                :aria-label="`Delete chat: ${conversation.title}`"
                :title="`Delete chat: ${conversation.title}`"
                @click="requestChatDeletion(conversation)"
              >
                <Trash2 aria-hidden="true" />
              </button>
            </div>
          </section>
          <section v-if="olderConversations.length" aria-label="Older conversations">
            <h3 class="agent-list-label">Older</h3>
            <div
              v-for="conversation in olderConversations"
              :key="conversation.id"
              class="agent-history-item"
            >
              <button
                class="agent-history-row"
                :class="{ 'is-active': conversation.id === activeConversationId }"
                type="button"
                :aria-pressed="conversation.id === activeConversationId"
                @click="selectConversation(conversation)"
              >
                <MessageCircle aria-hidden="true" />
                <span class="agent-history-title">{{ conversation.title }}</span>
                <time :datetime="conversation.updatedAt">{{
                  timeLabel(conversation.updatedAt)
                }}</time>
              </button>
              <button
                class="agent-history-delete"
                type="button"
                :aria-label="`Delete chat: ${conversation.title}`"
                :title="`Delete chat: ${conversation.title}`"
                @click="requestChatDeletion(conversation)"
              >
                <Trash2 aria-hidden="true" />
              </button>
            </div>
          </section>
          <p v-if="!sortedConversations.length" class="agent-history-empty">
            Your conversations will appear here.
          </p>
        </div>
        <!-- Sources share the left rail with history so answers retain the full reading width. -->
        <section
          id="agent-context"
          class="agent-context-panel"
          aria-labelledby="agent-context-title"
        >
          <h2 id="agent-context-title">In this conversation</h2>
          <p class="agent-count-summary">
            {{ conversationCounts.length ? conversationCounts.join(' · ') : 'No sources yet' }}
          </p>
          <ul v-if="activeEntities.length" class="agent-context-sources">
            <li
              v-for="entity in activeEntities"
              :key="entityKey(entity)"
              class="agent-context-source"
            >
              <button
                class="agent-context-source-select"
                type="button"
                :aria-pressed="
                  currentEntity ? entityKey(entity) === entityKey(currentEntity) : false
                "
                :aria-label="`Inspect ${entity.name}`"
                @click="selectEntity(entity)"
              >
                <EntityIcon :entity-type="entity.entityType" size="md" />
                <span>
                  <strong>{{ entity.name }}</strong>
                  <small>{{ entityLabel(entity.entityType) }}</small>
                </span>
              </button>
              <a
                class="agent-context-source-link"
                :href="`#${entityRoute(entity)}`"
                :aria-label="`${actionLabel(entity.entityType)}: ${entity.name}`"
                @click.prevent="routeToEntity(entity)"
                ><ArrowUpRight aria-hidden="true"
              /></a>
            </li>
          </ul>
          <details v-if="currentEntity" class="agent-preview">
            <summary>Source details <ChevronDown aria-hidden="true" /></summary>
            <h3>{{ currentEntity.name }}</h3>
            <p v-if="currentEntity.description" class="agent-preview-description">
              {{ currentEntity.description }}
            </p>
            <dl class="agent-preview-metadata">
              <template v-if="currentEntity.domain">
                <dt>Domain</dt>
                <dd>{{ currentEntity.domain.name }}</dd>
              </template>
              <template v-if="currentEntity.status">
                <dt>Status</dt>
                <dd>{{ statusLabel(currentEntity.status) }}</dd>
              </template>
            </dl>
            <a
              class="agent-view-entity"
              :href="`#${entityRoute(currentEntity)}`"
              @click.prevent="routeToEntity(currentEntity)"
            >
              {{
                actionLabel(currentEntity.entityType).replace('View product', 'View data product')
              }}
              <ArrowUpRight aria-hidden="true" />
            </a>
          </details>
          <p v-else class="agent-context-empty">Sources will appear here as you explore.</p>
        </section>
        <div class="agent-grounding-note">
          <Database aria-hidden="true" />
          <div>
            <h3>Grounded in marketplace metadata</h3>
            <p>
              Answers are based on data products, terms, domains and use cases in
              {{ branding.organization_short_name }}.
            </p>
          </div>
        </div>
      </aside>

      <section class="agent-conversation-panel" aria-labelledby="agent-title">
        <AssistantHeader
          v-if="props.compact"
          id="agent-title"
          :purpose="
            compactScope === 'use-case'
              ? 'Learn from existing use cases and their business value'
              : compactScope === 'maturity'
                ? 'Analyze data management maturity and explore the evidence'
                : 'Find the right data product for your needs'
          "
          :close-label="
            compactScope === 'use-case'
              ? 'Close use case assistant'
              : compactScope === 'maturity'
                ? 'Close maturity assistant'
                : 'Close data product assistant'
          "
          @close="emit('close')"
        />
        <header v-else class="agent-conversation-header">
          <div class="agent-title-lockup">
            <Sparkles class="agent-title-icon" aria-hidden="true" />
            <div>
              <h2 id="agent-title">
                {{ props.compact ? assistantDisplayName : 'Ask your data marketplace' }}
              </h2>
              <p>
                {{
                  props.compact
                    ? compactScope === 'use-case'
                      ? 'Learn from existing use cases and their business value'
                      : 'Find the right data product for your needs'
                    : 'Find trusted data. Understand it. Put it to work.'
                }}
              </p>
            </div>
          </div>
          <div class="agent-header-actions">
            <button
              v-if="!props.compact"
              class="agent-drawer-toggle"
              type="button"
              @click="historyOpen = true"
            >
              <MessageCircle aria-hidden="true" />
              <span>History</span>
            </button>
            <button
              v-if="!props.compact"
              class="agent-new-chat"
              type="button"
              @click="startConversation"
            >
              <MessageCircle aria-hidden="true" />
              <span>New chat</span>
            </button>
            <button
              v-if="props.compact"
              class="agent-compact-close"
              type="button"
              :aria-label="
                compactScope === 'use-case'
                  ? 'Close use case assistant'
                  : 'Close data product assistant'
              "
              @click="emit('close')"
            >
              <X aria-hidden="true" />
            </button>
          </div>
        </header>
        <button
          v-if="props.compact && compactScope === 'maturity'"
          class="agent-new-chat agent-new-chat--maturity"
          type="button"
          @click="startConversation"
        >
          <Plus aria-hidden="true" /> New conversation
        </button>

        <p
          v-if="investigation?.explicit_scope || props.pageContext?.scope"
          class="agent-scope-status"
          role="status"
        >
          Applied scope:
          {{
            investigation?.explicit_scope
              ? investigation.explicit_scope.domain_ids?.length
                ? `Data Domains ${investigation.explicit_scope.domain_ids.join(', ')}`
                : 'All domains'
              : (props.pageScopeLabel ?? 'Current page')
          }}
        </p>

        <div
          ref="messageRegion"
          class="agent-message-region"
          :aria-busy="submitting"
          aria-live="off"
          aria-relevant="additions"
          @scroll="updateReadingPosition"
        >
          <div v-if="storageMessage" class="agent-storage-notice" role="status">
            {{ storageMessage }}
          </div>
          <template v-if="activeQuestions.length">
            <article v-for="turn in activeQuestions" :key="turn.id" class="agent-turn">
              <div class="agent-user-message">
                <p>{{ turn.prompt }}</p>
                <time :datetime="turn.submittedAt">{{ timeLabel(turn.submittedAt) }}</time>
              </div>
              <div class="agent-answer">
                <span class="agent-answer-icon"><Sparkles aria-hidden="true" /></span>
                <div class="agent-answer-content">
                  <p v-if="turn.status !== 'ready'" class="agent-acknowledgement" role="status">
                    I'm on it! I'll look across the marketplace for relevant information, using
                    trusted metadata and curated relationships to ground the results.
                  </p>
                  <AgentExecutionCard
                    v-if="turn.status === 'loading' || turn.status === 'error'"
                    :prompt="turn.prompt"
                    :activity="turn.activity || 'Understanding your request...'"
                    :execution-step="turn.executionStep ?? 0"
                    :state="
                      turn.status === 'loading'
                        ? 'running'
                        : turn.cancelled
                          ? 'cancelled'
                          : 'failed'
                    "
                    :compact="Boolean(turn.answer)"
                  />
                  <details v-if="turn.status === 'ready'" class="agent-retrieval-details">
                    <summary>
                      <span class="agent-search-check"><MarketplaceIcon name="check" /></span>
                      <span>
                        Marketplace sources ·
                        {{ turn.entities.length }}
                        {{ turn.entities.length === 1 ? 'source' : 'sources' }}
                      </span>
                      <ChevronDown aria-hidden="true" />
                    </summary>
                    <p>
                      Marketplace AI uses authorized metadata and curated relationships to ground
                      its answers.
                    </p>
                  </details>
                  <template v-if="turn.status === 'error'">
                    <p class="agent-error-copy" role="alert">
                      {{
                        turn.error ||
                        'Marketplace AI could not complete this response. Your question is still here, so you can try again.'
                      }}
                    </p>
                    <button class="agent-retry" type="button" @click="retryTurn(turn)">
                      Try again
                    </button>
                  </template>
                  <template v-else-if="turn.answer || turn.entities.length">
                    <AgentResponseContent
                      :answer="turn.answer"
                      :entities="turn.entities"
                      @navigate="emit('navigate', $event)"
                    />
                    <p v-if="turn.partial" class="agent-partial-notice" role="status">
                      The explanation could not be completed. Checked evidence remains available.
                    </p>
                    <p v-else-if="turn.degraded" class="agent-partial-notice" role="status">
                      Semantic search may be unavailable; available catalogue matches are shown.
                    </p>
                    <div class="agent-result-list" aria-label="Retrieved marketplace sources">
                      <article
                        v-for="entity in displayedResults(turn)"
                        :key="entityKey(entity)"
                        class="agent-result-card"
                        :class="{
                          'is-selected':
                            entityKey(entity) === activeConversation?.selectedEntityKey,
                        }"
                      >
                        <component
                          :is="props.compact ? 'a' : 'button'"
                          class="agent-result-select"
                          :href="props.compact ? `#${entityRoute(entity)}` : undefined"
                          :type="props.compact ? undefined : 'button'"
                          :aria-pressed="
                            props.compact
                              ? undefined
                              : entityKey(entity) === activeConversation?.selectedEntityKey
                          "
                          :aria-label="
                            props.compact
                              ? `View ${entityLabel(entity.entityType).toLowerCase()}: ${entity.name}`
                              : `Select ${entity.name} ${entityLabel(entity.entityType).toLowerCase()}`
                          "
                          @click.prevent="
                            props.compact ? routeToEntity(entity) : selectEntity(entity)
                          "
                        >
                          <span class="agent-result-icon" :class="`entity-${entity.entityType}`">
                            <EntityIcon :entity-type="entity.entityType" size="md" />
                          </span>
                          <span class="agent-result-copy">
                            <span class="agent-entity-badge" :class="`entity-${entity.entityType}`">
                              {{ entityLabel(entity.entityType) }}
                            </span>
                            <strong>{{ entity.name }}</strong>
                            <span v-if="entity.description" class="agent-result-description">
                              {{ entity.description }}
                            </span>
                            <span
                              v-if="props.compact && entity.evidence?.length"
                              class="agent-result-reason"
                            >
                              {{ entity.evidence[0] }}
                            </span>
                            <span class="agent-result-metadata">
                              <span v-if="entity.status">{{ statusLabel(entity.status) }}</span>
                              <span v-if="entity.domain">{{ entity.domain.name }} domain</span>
                            </span>
                          </span>
                        </component>
                        <a
                          class="agent-result-action"
                          :href="`#${entityRoute(entity)}`"
                          @click.prevent="routeToEntity(entity)"
                        >
                          {{ actionLabel(entity.entityType) }}
                          <ArrowUpRight aria-hidden="true" />
                        </a>
                      </article>
                    </div>
                    <p
                      v-if="
                        props.compact &&
                        compactScope !== 'maturity' &&
                        !displayedResults(turn).length
                      "
                      class="agent-no-results"
                    >
                      {{
                        compactScope === 'use-case'
                          ? 'No relevant use cases or linked data products were found. Try refining your idea or browse the catalogue.'
                          : 'No relevant data products were found. Try refining your use case or browse the catalogue.'
                      }}
                    </p>
                    <button
                      v-if="props.compact && compactResultCount(turn) > 5"
                      class="agent-show-more-results"
                      type="button"
                      @click="toggleMoreResults(turn)"
                    >
                      {{
                        expandedResultTurns.has(turn.id)
                          ? `Show fewer ${compactResultLabel()}`
                          : `Show more ${compactResultLabel()}`
                      }}
                    </button>
                    <nav class="agent-source-references" aria-label="Retrieved source links">
                      <a
                        v-for="(entity, index) in turn.entities"
                        :key="entityKey(entity)"
                        :href="`#${entityRoute(entity)}`"
                        @click.prevent="routeToEntity(entity)"
                      >
                        [{{ index + 1 }}] {{ entity.name }}
                      </a>
                    </nav>
                  </template>
                  <p v-else-if="turn.status === 'ready'" class="agent-no-results">
                    {{ turn.answer }}
                  </p>
                </div>
              </div>
            </article>
          </template>
          <div v-else class="agent-empty-state">
            <span class="agent-empty-icon"><Sparkles aria-hidden="true" /></span>
            <h2>
              {{
                props.compact
                  ? compactScope === 'use-case'
                    ? "Hi, I'm your use case inspiration assistant."
                    : compactScope === 'maturity'
                      ? 'Ask about data management maturity'
                      : "Hi, I'm your data product assistant."
                  : 'What would you like to find?'
              }}
            </h2>
            <p>
              {{
                compactScope === 'use-case'
                  ? 'Describe a business challenge or idea. I will find similar use cases, their recorded business value, domains and linked data products.'
                  : compactScope === 'maturity'
                    ? 'Ask about governance, quality, registered reuse and the records behind current indicators.'
                    : compact
                      ? 'Describe your use case, idea, or the information you need, and I will help you find relevant data products.'
                      : 'Ask about data products, use cases or business terms. Answers are grounded in authorized Marketplace metadata.'
              }}
            </p>
            <AssistantSuggestions
              :compact="props.compact"
              :questions="props.compact ? compactPrompts : EXAMPLE_PROMPTS"
              @select="submitQuestion"
            />
          </div>
          <AgentInvestigationEvidence
            v-if="latestEvidence && activeConversation?.serverId"
            :conversation-id="activeConversation.serverId"
            :receipt="latestEvidence"
            :continuation-ref="evidenceContinuation"
            @navigate="emit('navigate', $event)"
            @question="submitQuestion"
          />
        </div>

        <button
          v-if="submitting"
          class="agent-stop-response"
          type="button"
          @click="stopActiveSearch"
        >
          <span class="agent-stop-response-icon" aria-hidden="true" />
          Stop response
        </button>
        <AssistantComposer
          ref="composer"
          v-model="userQuestion"
          label="Ask about marketplace data"
          :placeholder="
            props.compact && compactScope === 'use-case'
              ? 'Ask about use cases, business value or linked data products...'
              : props.compact && compactScope === 'maturity'
                ? 'Ask about maturity, governance or quality...'
                : 'Ask about data products, definitions or use cases...'
          "
          :submitting="submitting"
          @send="submitQuestion()"
        />
        <div
          v-if="followUpPrompts.length"
          class="agent-follow-ups"
          aria-label="Suggested questions"
        >
          <button
            v-for="prompt in followUpPrompts"
            :key="prompt"
            type="button"
            @click="submitQuestion(prompt)"
          >
            <Network aria-hidden="true" />
            <span>{{ prompt }}</span>
            <ArrowUpRight aria-hidden="true" />
          </button>
        </div>
        <p class="agent-composer-helper">
          Answers use catalog metadata. Data access follows existing permissions.
        </p>
      </section>
    </div>
    <button
      v-if="historyOpen"
      class="agent-drawer-backdrop"
      type="button"
      aria-label="Close side panel"
      @click="historyOpen = false"
    />
  </MarketplacePage>
</template>

<style scoped>
.agent-page {
  /* The standalone assistant shares the workspace's blue accent and overview gradient roles. */
  --entity-accent-color: var(--link-color);
}

.entity-hero-icon {
  display: grid;
  flex: 0 0 auto;
  place-items: center;
  width: var(--entity-hero-icon-size);
  height: var(--entity-hero-icon-size);
  border-radius: var(--radius-card);
  background: var(--bg-subtle);
  color: var(--fg-heading);
}
.entity-hero-icon svg {
  width: var(--entity-icon-xl);
  height: var(--entity-icon-xl);
}

.agent-page.agent-page--compact {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  min-height: 0;
  padding: 0;
  margin: 0;
}

.agent-page--compact :deep(.marketplace-page-frame__content) {
  display: flex;
  flex: 1;
  min-height: 0;
}

.agent-page--compact .agent-layout {
  display: flex;
  min-height: 0;
  flex: 1;
}

.agent-page--compact .agent-conversation-panel {
  min-height: 0;
  flex: 1;
  padding: var(--space-4);
}

.agent-page--compact .agent-conversation-header {
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
}

.agent-page--compact .agent-title-lockup {
  gap: var(--space-3);
}

.agent-page--compact .agent-title-icon {
  width: 30px;
  height: 30px;
}

.agent-page--compact .agent-title-lockup h2 {
  font-size: var(--font-size-section-heading);
}

.agent-page--compact .agent-title-lockup p {
  font-size: var(--font-size-caption);
}

.agent-page--compact .agent-message-region {
  min-height: 0;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}

.agent-page--compact .agent-empty-state {
  min-height: 0;
  align-items: flex-start;
  justify-content: flex-start;
  padding: var(--space-4) var(--space-2);
  text-align: left;
}

.agent-page--compact .agent-empty-state h2 {
  font-size: var(--font-size-control);
}

.agent-page--compact .agent-empty-state > p {
  max-width: 100%;
  margin-bottom: var(--space-3);
  line-height: var(--line-height-body);
}

.agent-page--compact .agent-example-prompts {
  justify-content: flex-start;
}

.agent-page--compact .agent-example-prompts button {
  min-height: 34px;
  padding: var(--space-1) var(--space-3);
  text-align: left;
}

.agent-compact-close {
  display: inline-grid;
  width: 40px;
  min-height: 40px;
  flex: 0 0 auto;
  place-items: center;
  padding: var(--space-2);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--fg-secondary);
}

.agent-compact-close:hover {
  background: var(--bg-subtle);
  color: var(--fg-primary);
}

.agent-compact-close :deep(svg) {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}

.agent-result-select:is(a) {
  text-decoration: none;
}

.agent-result-select:is(a):hover strong {
  text-decoration: underline;
}

.agent-result-reason {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}

.agent-show-more-results {
  min-height: 38px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--link-color);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
}

.agent-show-more-results:hover {
  background: var(--bg-subtle);
  color: var(--link-hover);
}

.agent-layout {
  display: grid;
  flex: 1;
  min-height: 640px;
  grid-template-columns: minmax(250px, 292px) minmax(0, 1fr);
  gap: var(--space-5);
}

.agent-history-panel,
.agent-conversation-panel {
  min-width: 0;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}

.agent-history-panel {
  display: flex;
  min-height: 0;
  flex-direction: column;
  overflow-y: auto;
  padding: var(--space-4);
}

.agent-sidebar-heading,
.agent-conversation-header,
.agent-header-actions,
.agent-title-lockup,
.agent-result-select,
.agent-result-action,
.agent-view-entity {
  display: flex;
  align-items: center;
}

.agent-sidebar-heading {
  justify-content: space-between;
  gap: var(--space-2);
}

.agent-sidebar-heading h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-section-heading);
  line-height: var(--line-height-page-title);
}

.agent-drawer-close {
  display: none;
  width: 40px;
  min-height: 40px;
  padding: var(--space-2);
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
}

.agent-new-conversation,
.agent-send {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  border: 1px solid var(--standard-action-border);
  background: var(--standard-action-background);
  color: var(--standard-action-text);
}

.agent-new-conversation {
  width: 100%;
  min-height: 42px;
  margin-top: var(--space-3);
}

.agent-new-conversation svg,
.agent-send svg {
  width: 20px;
  height: 20px;
}

.agent-history-list {
  min-height: 0;
  flex: 0 0 auto;
  max-height: 30vh;
  overflow-y: auto;
  padding-top: var(--space-3);
  margin-bottom: var(--space-4);
}

.agent-list-label {
  margin: var(--space-2) 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-semibold);
  text-transform: uppercase;
}

.agent-history-list-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.agent-clean-all {
  padding: var(--space-2);
  border: 0;
  background: transparent;
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}

.agent-clean-all:hover {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}

.agent-history-item {
  display: flex;
  align-items: center;
}

.agent-history-item .agent-history-row {
  min-width: 0;
  flex: 1;
}

.agent-history-delete {
  display: inline-grid;
  place-items: center;
  flex: 0 0 auto;
  padding: var(--space-2);
  border: 0;
  background: transparent;
  color: var(--fg-muted);
}

.agent-history-delete svg {
  width: var(--space-4);
  height: var(--space-4);
}

.agent-history-delete:hover {
  background: var(--status-danger-bg);
  color: var(--status-danger);
}

.agent-delete-dialog {
  max-height: calc(100dvh - var(--space-6));
  overflow-y: auto;
  overflow-wrap: anywhere;
}

.agent-delete-dialog .dialog-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
}

.agent-delete-confirm {
  /* Confirm destructive changes with the dedicated filled-action palette. */
  border-color: var(--action-danger-bg);
  background: var(--action-danger-bg);
  color: var(--action-text);
}

.agent-delete-confirm:hover:not(:disabled) {
  background: var(--action-danger-bg-hover);
}

.agent-history-row {
  display: grid;
  width: 100%;
  min-height: 42px;
  grid-template-columns: 20px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  border: 0;
  background: transparent;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  text-align: left;
}

.agent-history-row svg {
  width: 18px;
  height: 18px;
}

.agent-history-row time {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}

.agent-history-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-history-row:hover,
.agent-history-row.is-active {
  background: var(--bg-subtle);
  color: var(--link-hover);
}

.agent-history-empty {
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}

.agent-grounding-note {
  display: flex;
  gap: var(--space-3);
  padding-top: var(--space-4);
  margin-top: auto;
  border-top: 1px solid var(--border-default);
  color: var(--fg-secondary);
}

.agent-grounding-note > svg {
  width: 24px;
  height: 24px;
  flex: 0 0 auto;
  color: var(--link-color);
}

.agent-grounding-note h3 {
  margin: 0 0 var(--space-1);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}

.agent-grounding-note p {
  margin: 0;
  font-size: var(--font-size-badge);
  line-height: var(--line-height-body);
}

.agent-conversation-panel {
  display: flex;
  min-height: 0;
  flex-direction: column;
  padding: var(--space-4);
}

.agent-conversation-header {
  flex: 0 0 auto;
  justify-content: space-between;
  gap: var(--space-3);
  padding-bottom: var(--space-3);
}

.agent-title-lockup {
  min-width: 0;
  gap: var(--space-4);
}

.agent-title-icon {
  width: 44px;
  height: 44px;
  flex: 0 0 auto;
  color: var(--link-color);
  stroke-width: 1.8;
}

.agent-title-lockup h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: clamp(1.5rem, 2.2vw, 2rem);
  line-height: var(--line-height-page-title);
}

.agent-title-lockup p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
}

.agent-header-actions {
  flex: 0 0 auto;
  gap: var(--space-2);
}

.agent-new-chat,
.agent-drawer-toggle {
  display: inline-flex;
  min-height: 40px;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: 500;
  white-space: nowrap;
}

.agent-new-chat svg,
.agent-drawer-toggle svg {
  width: 17px;
  height: 17px;
}

.agent-drawer-toggle {
  display: none;
}

.agent-message-region {
  min-height: 0;
  flex: 1;
  overflow-y: auto;
  padding: var(--space-2) var(--space-1);
  scroll-behavior: smooth;
}

.agent-storage-notice,
.agent-partial-notice {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background: var(--status-warning-bg);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}

.agent-scope-status {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}

.agent-user-message {
  display: grid;
  justify-items: end;
  margin-bottom: var(--space-3);
}

.agent-user-message p {
  max-width: min(82%, 600px);
  padding: var(--space-3) var(--space-4);
  margin: 0;
  border-radius: var(--radius-card) var(--radius-card) 0 var(--radius-card);
  background: var(--bg-subtle);
  color: var(--fg-primary);
}

.agent-user-message time {
  padding: var(--space-1) var(--space-2);
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}

.agent-answer {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr);
  align-items: start;
  gap: var(--space-3);
  margin-bottom: var(--space-5);
}

.agent-answer-icon,
.agent-empty-icon {
  display: grid;
  width: 42px;
  height: 42px;
  place-items: center;
  border-radius: 50%;
  background: var(--bg-subtle);
  color: var(--link-color);
}

.agent-answer-icon svg,
.agent-empty-icon svg {
  width: 22px;
  height: 22px;
}

.agent-answer-content {
  min-width: 0;
}

.agent-acknowledgement {
  width: fit-content;
  max-width: min(100%, 36rem);
  padding: var(--space-2) var(--space-3);
  margin: 0 0 var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}

.agent-retrieval-details {
  width: fit-content;
  max-width: 100%;
  margin-bottom: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}

.agent-retrieval-details summary {
  display: flex;
  min-height: 30px;
  align-items: center;
  gap: var(--space-2);
  padding: 2px var(--space-2);
  cursor: pointer;
  list-style: none;
}

.agent-retrieval-details summary::-webkit-details-marker {
  display: none;
}

.agent-search-check {
  display: grid;
  width: 19px;
  height: 19px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 50%;
  background: var(--status-success-bg);
  color: var(--status-success);
}

.agent-search-check :deep(svg) {
  width: 14px;
  height: 14px;
}

.agent-retrieval-details summary > svg {
  width: 15px;
  height: 15px;
  flex: 0 0 auto;
}

.agent-retrieval-details[open] summary > svg {
  transform: rotate(180deg);
}

.agent-retrieval-details > p {
  max-width: 420px;
  padding: 0 var(--space-3) var(--space-2);
  margin: 0;
}

.agent-no-results,
.agent-error-copy {
  margin: 0 0 var(--space-3);
  color: var(--fg-secondary);
  line-height: var(--line-height-body);
}

.agent-partial-notice {
  margin-bottom: var(--space-3);
}

.agent-result-list {
  display: grid;
  gap: var(--space-2);
}

.agent-result-card {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}

.agent-result-card.is-selected {
  border-color: var(--border-hover);
  background: var(--bg-hover);
}

.agent-result-select {
  min-width: 0;
  align-items: flex-start;
  gap: var(--space-3);
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--fg-primary);
  text-align: left;
}

.agent-result-icon {
  display: grid;
  width: 48px;
  height: 48px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: var(--radius-md);
}

.agent-result-icon svg {
  width: 25px;
  height: 25px;
}

.entity-data_product {
  background: var(--entity-data-product-background);
  color: var(--entity-data-product-color);
}

.entity-use_case {
  background: var(--activity-favorites-bg);
  color: var(--activity-favorites);
}

.entity-business_term,
.entity-data_asset,
.entity-source_system,
.entity-access_request {
  background: var(--status-info-bg);
  color: var(--status-info);
}

.agent-result-copy {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}

.agent-entity-badge {
  width: fit-content;
  padding: 2px var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--bg-subtle);
  color: var(--fg-secondary);
  font-size: 0.6875rem;
  font-weight: var(--font-weight-semibold);
  line-height: 1.4;
  text-transform: uppercase;
}

.agent-entity-badge.entity-data_product {
  background: var(--entity-data-product-background);
  color: var(--entity-data-product-color);
}

.agent-entity-badge.entity-use_case {
  background: var(--activity-favorites-bg);
  color: var(--activity-favorites);
}

.agent-entity-badge.entity-business_term,
.agent-entity-badge.entity-data_asset,
.agent-entity-badge.entity-source_system,
.agent-entity-badge.entity-access_request {
  background: var(--status-info-bg);
  color: var(--status-info);
}

.agent-result-copy strong {
  color: var(--fg-heading);
  font-size: var(--font-size-control);
}

.agent-result-description {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}

.agent-result-metadata {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}

.agent-result-action,
.agent-view-entity {
  justify-content: flex-end;
  gap: var(--space-1);
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  color: var(--link-color);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  white-space: nowrap;
}

.agent-source-references {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-2) 0;
  font-size: var(--font-size-caption);
}

.agent-source-references a {
  color: var(--link-color);
  text-decoration: underline;
}

.agent-source-references a:hover {
  color: var(--link-hover);
}

.agent-result-action svg,
.agent-view-entity svg {
  width: 16px;
  height: 16px;
}

.agent-result-action:hover,
.agent-view-entity:hover {
  background: var(--bg-subtle);
  color: var(--link-hover);
}

.agent-error-copy {
  color: var(--status-danger);
}

.agent-retry {
  min-height: 38px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--link-color);
}

.agent-stop-response {
  display: flex;
  width: 100%;
  min-height: 44px;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-4);
  border: 1px solid var(--standard-action-border);
  border-radius: var(--radius-md);
  background: var(--standard-action-background);
  color: var(--standard-action-text);
  font-size: var(--font-size-control);
  font-weight: var(--font-weight-semibold);
}

.agent-stop-response:hover {
  border-color: var(--focus-ring);
  background: var(--standard-action-hover-background);
}

.agent-stop-response:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.agent-stop-response-icon {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  background: currentColor;
}

.agent-empty-state {
  display: flex;
  min-height: 100%;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--space-5);
  text-align: center;
}

.agent-empty-icon {
  width: 56px;
  height: 56px;
  margin-bottom: var(--space-3);
}

.agent-empty-state h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-section-heading);
}

.agent-empty-state > p {
  max-width: 500px;
  margin: var(--space-2) 0 var(--space-4);
  color: var(--fg-secondary);
}

.agent-example-prompts {
  display: flex;
  max-width: 700px;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--space-2);
}

.agent-example-prompts button,
.agent-follow-ups button {
  min-height: 38px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  font-weight: 500;
}

.agent-example-prompts button:hover,
.agent-follow-ups button:hover,
.agent-new-chat:hover,
.agent-drawer-toggle:hover {
  border-color: var(--border-hover);
  background: var(--bg-subtle);
  color: var(--link-hover);
}

.agent-example-prompts button:hover {
  background: var(--action-bg-hover);
  color: var(--action-text);
}

.agent-follow-ups {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-1);
}

.agent-follow-ups button {
  display: inline-flex;
  max-width: 100%;
  align-items: center;
  gap: var(--space-2);
}

.agent-follow-ups button svg {
  width: 16px;
  height: 16px;
  flex: 0 0 auto;
  color: var(--link-color);
}

.agent-follow-ups button span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-composer-helper {
  flex: 0 0 auto;
  margin: var(--space-2) var(--space-3) 0;
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}

.agent-context-panel {
  min-width: 0;
  flex: 0 0 auto;
  padding-block: var(--space-4);
  margin-bottom: var(--space-4);
  border-top: var(--border-width) solid var(--border-subtle);
}

.agent-context-panel h2 {
  margin: 0;
  font-size: var(--font-size-body);
}

.agent-count-summary {
  margin: var(--space-1) 0 var(--space-3);
  color: var(--fg-muted);
  font-size: var(--font-size-badge);
}

.agent-context-sources {
  display: grid;
  gap: var(--space-1);
  max-height: 30vh;
  overflow-y: auto;
  padding: 0;
  margin: 0;
  list-style: none;
}

.agent-context-source {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}

.agent-context-source-select {
  display: flex;
  min-width: 0;
  flex: 1;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2);
  border: 0;
  background: transparent;
  color: var(--fg-secondary);
  text-align: left;
}

.agent-context-source-select > svg,
.agent-context-source-link svg {
  width: var(--icon-size-control);
  height: var(--icon-size-control);
  flex: 0 0 auto;
}

.agent-context-source-select > span {
  display: grid;
  min-width: 0;
  gap: var(--space-1);
}

.agent-context-source-select strong {
  overflow-wrap: anywhere;
  font-size: var(--font-size-caption);
}

.agent-context-source-select small {
  color: var(--fg-secondary);
  font-size: var(--font-size-badge);
}

.agent-context-source-select:hover,
.agent-context-source-select[aria-pressed='true'] {
  background: var(--bg-subtle);
  color: var(--link-hover);
}

.agent-context-source-link {
  display: inline-grid;
  flex: 0 0 auto;
  place-items: center;
  padding: var(--space-2);
  color: var(--link-color);
}

.agent-context-source-link:hover {
  background: var(--bg-subtle);
}

.agent-preview {
  margin-top: var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}

.agent-preview summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2);
  cursor: pointer;
}

.agent-preview summary svg {
  width: var(--icon-size-small);
  height: var(--icon-size-small);
}

.agent-preview[open] summary svg {
  transform: rotate(180deg);
}

.agent-preview h3 {
  margin: var(--space-3) 0 var(--space-2);
  font-size: var(--font-size-caption);
}

.agent-preview-description {
  margin: var(--space-2) 0;
}

.agent-preview-metadata {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-2);
  margin: var(--space-3) 0;
}

.agent-preview-metadata dd {
  margin: 0;
  overflow-wrap: anywhere;
}

.agent-view-entity {
  gap: var(--space-2);
  color: var(--link-color);
}

.agent-context-empty {
  margin: var(--space-3) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
  line-height: var(--line-height-body);
}

.agent-drawer-backdrop {
  display: none;
}

@media (max-width: 760px) {
  .agent-page {
    min-height: calc(100vh - var(--app-header-height));
  }

  .agent-drawer-close {
    display: inline-grid;
    place-items: center;
    flex: 0 0 auto;
  }

  .agent-drawer-close svg {
    width: var(--icon-size-control);
    height: var(--icon-size-control);
  }

  .agent-drawer-backdrop {
    position: fixed;
    z-index: 6;
    inset: 0;
    display: block;
    background: rgb(16 24 32 / 38%);
  }

  .agent-layout {
    display: block;
    min-height: 0;
  }

  .agent-history-panel {
    position: fixed;
    z-index: 7;
    top: calc(var(--app-header-height) + var(--space-3));
    bottom: var(--space-3);
    left: var(--space-3);
    width: min(300px, calc(100vw - var(--space-6)));
    transform: translateX(calc(-100% - var(--space-6)));
    transition: transform var(--motion) ease;
  }

  .agent-history-panel--open {
    transform: translateX(0);
  }

  .agent-conversation-panel {
    min-height: calc(100vh - var(--app-header-height) - 112px);
    padding: var(--space-3);
  }

  .agent-title-lockup {
    align-items: flex-start;
    gap: var(--space-2);
  }

  .agent-title-icon {
    width: 30px;
    height: 30px;
  }

  .agent-title-lockup h2 {
    font-size: var(--font-size-section-heading);
  }

  .agent-title-lockup p {
    font-size: var(--font-size-caption);
  }

  .agent-header-actions {
    flex-wrap: wrap;
    justify-content: flex-end;
  }

  .agent-header-actions .agent-new-chat {
    min-height: 38px;
    padding-inline: var(--space-2);
  }

  .agent-drawer-toggle {
    display: inline-flex;
    width: 40px;
    min-width: 40px;
    padding: var(--space-2);
  }

  .agent-drawer-toggle span {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  .agent-result-card {
    grid-template-columns: minmax(0, 1fr);
  }

  .agent-result-action {
    justify-content: flex-start;
    margin-left: 60px;
  }

  .agent-follow-ups {
    flex-wrap: nowrap;
    overflow-x: auto;
    padding-bottom: var(--space-3);
  }

  .agent-follow-ups button {
    flex: 0 0 auto;
    max-width: 85%;
  }
}

@media (max-width: 480px) {
  .agent-conversation-header {
    align-items: flex-start;
  }

  .agent-new-chat {
    font-size: 0;
  }

  .agent-new-chat--maturity {
    font-size: var(--font-size-caption);
  }

  .agent-new-chat svg {
    width: 19px;
    height: 19px;
  }

  .agent-answer {
    grid-template-columns: 32px minmax(0, 1fr);
    gap: var(--space-2);
  }

  .agent-answer-icon {
    width: 32px;
    height: 32px;
  }

  .agent-retrieval-details {
    border-radius: var(--radius-md);
  }

  .agent-retrieval-details summary {
    font-size: var(--font-size-badge);
  }

  .agent-user-message p {
    max-width: 94%;
  }

  .agent-acknowledgement {
    max-width: 100%;
  }

  .agent-composer-helper {
    margin-inline: var(--space-2);
  }
}

@media (prefers-reduced-motion: reduce) {
  .agent-history-panel {
    animation: none;
    scroll-behavior: auto;
    transition: none;
  }
}
</style>
