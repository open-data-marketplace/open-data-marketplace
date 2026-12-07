<script setup lang="ts">
import { computed } from 'vue';
import DOMPurify from 'dompurify';
import MarkdownIt, { type Token } from 'markdown-it';
import { entityRoute, type AgentEntity } from './agentExperience';

const props = defineProps<{
  answer?: string;
  entities: AgentEntity[];
}>();

const emit = defineEmits<{ navigate: [route: string] }>();

const markdown = new MarkdownIt({
  html: false,
  linkify: false,
  breaks: false,
  typographer: false,
});

const sanitizedContent = computed(() => {
  if (!props.answer?.trim()) return '';

  const tokens = markdown.parse(props.answer, {});
  addTrustedCitationLinks(tokens, props.entities);
  addSafeExternalLinkAttributes(tokens);
  const rendered = markdown.renderer.render(tokens, markdown.options, {});

  return DOMPurify.sanitize(rendered, {
    ALLOWED_TAGS: [
      'a',
      'blockquote',
      'br',
      'code',
      'del',
      'em',
      'h1',
      'h2',
      'h3',
      'h4',
      'hr',
      'li',
      'ol',
      'p',
      'pre',
      's',
      'strong',
      'table',
      'tbody',
      'td',
      'th',
      'thead',
      'tr',
      'ul',
    ],
    ALLOWED_ATTR: ['aria-label', 'class', 'href', 'rel', 'target', 'title'],
    ALLOW_DATA_ATTR: false,
    FORBID_ATTR: ['style'],
    FORBID_TAGS: ['iframe', 'math', 'script', 'style', 'svg'],
  });
});

// Only citations matching verified structured sources become Marketplace links.
function addTrustedCitationLinks(tokens: Token[], entities: AgentEntity[]) {
  for (const token of tokens) {
    if (!token.children) continue;
    const children: Token[] = [];
    for (const child of token.children) {
      if (child.type !== 'text') {
        children.push(child);
        continue;
      }

      const referencePattern =
        /\[(?:(data_product|use_case|business_term|data_asset|data_domain|data_issue|source_system|access_request):([1-9]\d*)|([1-9]\d*))\]/g;
      let offset = 0;
      for (const match of child.content.matchAll(referencePattern)) {
        const index = match[3]
          ? Number(match[3]) - 1
          : entities.findIndex(
              (entity) => entity.entityType === match[1] && entity.id === Number(match[2]),
            );
        const entity = entities[index];
        if (!entity) continue;

        if (match.index > offset) {
          children.push(textToken(child.content.slice(offset, match.index)));
        }
        const citationNumber = index + 1;
        const link = new MarkdownIt.Token('link_open', 'a', 1);
        link.attrSet('href', `#${entityRoute(entity)}`);
        link.attrSet('class', 'agent-response-reference');
        link.attrSet('title', entity.name);
        link.attrSet('aria-label', `Source: ${entity.name}`);
        children.push(
          link,
          textToken(`[${citationNumber}]`),
          new MarkdownIt.Token('link_close', 'a', -1),
        );
        offset = match.index + match[0].length;
      }
      if (offset) children.push(textToken(child.content.slice(offset)));
      else children.push(child);
    }
    token.children = children;
  }
}

// External web links open separately without giving the destination access to this page.
function addSafeExternalLinkAttributes(tokens: Token[]) {
  for (const token of tokens) {
    if (token.type !== 'inline' || !token.children) continue;
    for (const child of token.children) {
      if (child.type !== 'link_open') continue;
      const href = child.attrGet('href');
      if (typeof href !== 'string' || !/^https?:\/\//i.test(href)) continue;
      child.attrSet('target', '_blank');
      child.attrSet('rel', 'noopener noreferrer');
    }
  }
}

// Citation replacements stay ordinary Markdown text tokens for consistent rendering.
function textToken(content: string): Token {
  const token = new MarkdownIt.Token('text', '', 0);
  token.content = content;
  return token;
}

// Hash routes stay inside the existing Marketplace navigation flow.
function handleContentClick(event: MouseEvent) {
  if (!(event.target instanceof Element)) return;
  const anchor = event.target.closest('a');
  const href = anchor?.getAttribute('href');
  if (!href?.startsWith('#')) return;

  const route = href.slice(1);
  if (
    /^(?:products|use-cases|business-terms|assets|domains|data-issues|source-systems|access-requests)\/[1-9]\d*$/.test(
      route,
    )
  ) {
    event.preventDefault();
    emit('navigate', route);
  }
}
</script>

<template>
  <div
    v-if="sanitizedContent"
    class="agent-response-prose agent-summary"
    v-html="sanitizedContent"
    @click="handleContentClick"
  />
</template>

<style scoped>
.agent-response-prose {
  max-width: 76ch;
  margin: 0 0 var(--space-3);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.agent-response-prose :deep(p) {
  margin: 0 0 var(--space-3);
}

.agent-response-prose :deep(p:last-child) {
  margin-bottom: 0;
}

.agent-response-prose :deep(strong) {
  color: var(--fg-primary);
  font-weight: var(--font-weight-semibold);
}

.agent-response-prose :deep(em) {
  color: var(--fg-primary);
}

.agent-response-prose :deep(h1),
.agent-response-prose :deep(h2),
.agent-response-prose :deep(h3),
.agent-response-prose :deep(h4) {
  margin: var(--space-4) 0 var(--space-2);
  color: var(--fg-heading);
  font-size: var(--font-size-control);
  font-weight: var(--font-weight-semibold);
  line-height: var(--line-height-heading);
}

.agent-response-prose :deep(h1:first-child),
.agent-response-prose :deep(h2:first-child),
.agent-response-prose :deep(h3:first-child),
.agent-response-prose :deep(h4:first-child) {
  margin-top: 0;
}

.agent-response-prose :deep(ol),
.agent-response-prose :deep(ul) {
  display: grid;
  gap: var(--space-2);
  padding-left: var(--space-5);
  margin: 0 0 var(--space-3);
}

.agent-response-prose :deep(li) {
  padding-left: var(--space-1);
}

.agent-response-prose :deep(li > ol),
.agent-response-prose :deep(li > ul) {
  gap: var(--space-1);
  margin-top: var(--space-2);
  margin-bottom: 0;
}

.agent-response-prose :deep(blockquote) {
  padding-left: var(--space-3);
  margin: var(--space-3) 0;
  border-left: 3px solid var(--link-color);
  color: var(--fg-secondary);
}

.agent-response-prose :deep(blockquote > :last-child) {
  margin-bottom: 0;
}

.agent-response-prose :deep(a) {
  color: var(--link-color);
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, currentColor 45%, transparent);
  text-underline-offset: 2px;
  overflow-wrap: anywhere;
}

.agent-response-prose :deep(a:hover) {
  color: var(--link-hover);
  text-decoration-color: currentColor;
}

.agent-response-prose :deep(a:focus-visible) {
  border-radius: var(--radius-sm);
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}

.agent-response-prose :deep(.agent-response-reference) {
  display: inline-block;
  margin-inline: 2px;
  font-size: 0.9em;
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}

.agent-response-prose :deep(code) {
  padding: 1px var(--space-1);
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--fg-primary);
  font-family: ui-monospace, 'SFMono-Regular', Consolas, monospace;
  font-size: 0.92em;
  overflow-wrap: anywhere;
}

.agent-response-prose :deep(pre) {
  max-width: 100%;
  overflow-x: auto;
  padding: var(--space-3);
  margin: var(--space-3) 0;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}

.agent-response-prose :deep(pre code) {
  padding: 0;
  background: transparent;
  overflow-wrap: normal;
}

.agent-response-prose :deep(hr) {
  margin: var(--space-4) 0;
  border: 0;
  border-top: 1px solid var(--border-subtle);
}

.agent-response-prose :deep(table) {
  display: block;
  max-width: 100%;
  overflow-x: auto;
  border-collapse: collapse;
}

.agent-response-prose :deep(th),
.agent-response-prose :deep(td) {
  padding: var(--space-2);
  border: 1px solid var(--border-subtle);
  text-align: left;
}
</style>
