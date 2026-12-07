import type { AgentReadiness } from './generated/agent_readiness'
import { ApiError, apiFetch, request } from './auth'
import type { ChatConversation } from './generated/chat_conversation'
import type { ChatEvent } from './generated/chat_event'
import type { ChatRequest } from './generated/chat_request'
import type { InvestigationView } from './generated/investigation_view'
import type { EvidenceEnvelope } from './generated/evidence_envelope'
import type { ContinuationPage } from './generated/continuation_page'
import type { SelectedEntity } from './generated/selected_entity'

export function listAgentConversations(): Promise<ChatConversation[]> {
  // History is scoped by the authenticated server session, never browser identity claims.
  return request('/agent/conversations', 'GET')
}

export function createAgentConversation(signal?: AbortSignal): Promise<ChatConversation> {
  // The server assigns the stable conversation identity.
  return request('/agent/conversations', 'POST', undefined, undefined, signal)
}

export function getAgentInvestigation(id: string): Promise<InvestigationView> {
  // The compact scope and evidence references are restored after server ownership checks.
  return request(`/agent/conversations/${encodeURIComponent(id)}/investigation`, 'GET')
}

export function getAgentEvidence(id: string, evidenceId: string): Promise<EvidenceEnvelope> {
  // Current grants and record visibility are rechecked before an old receipt is returned.
  return request(
    `/agent/conversations/${encodeURIComponent(id)}/evidence/${encodeURIComponent(evidenceId)}`,
    'GET',
  )
}

export function continueAgentInvestigation(
  id: string,
  reference: string,
): Promise<ContinuationPage> {
  // The opaque reference preserves checked filters and advances without a model request.
  return request(
    `/agent/conversations/${encodeURIComponent(id)}/continuations/${encodeURIComponent(reference)}`,
    'POST',
  )
}

export function selectAgentEvidenceRecord(
  id: string,
  evidenceId: string,
  entityId: number,
): Promise<SelectedEntity> {
  // Only a record in the authorized checked page may become the follow-up referent.
  return request(
    `/agent/conversations/${encodeURIComponent(id)}/evidence/${encodeURIComponent(evidenceId)}/select/${entityId}`,
    'POST',
  )
}

export function deleteAllAgentConversations(): Promise<void> {
  // Clear all saved chats for the signed-in owner in one database transaction.
  return request('/agent/conversations', 'DELETE')
}

export function deleteAgentConversation(id: string): Promise<void> {
  // The server removes the conversation and its messages after checking ownership.
  return request(`/agent/conversations/${encodeURIComponent(id)}`, 'DELETE')
}

export function getAgentConversation(id: string, signal?: AbortSignal): Promise<ChatConversation> {
  // Restored sources have been reauthorized against current Marketplace metadata.
  return request(
    `/agent/conversations/${encodeURIComponent(id)}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export async function streamAgentMessage(
  id: string,
  body: ChatRequest,
  onEvent: (event: ChatEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  // POST streaming keeps credentials in the existing same-origin session cookie.
  const response = await apiFetch(`/agent/conversations/${encodeURIComponent(id)}/messages`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(body),
    signal,
  })
  if (!response.ok) {
    throw new ApiError(
      response.status === 503
        ? 'Marketplace AI is unavailable. Ask an administrator to configure the server provider.'
        : 'The conversation could not be completed. Please retry.',
      response.status,
    )
  }
  if (!response.body || !response.headers.get('content-type')?.includes('text/event-stream')) {
    throw new Error('The server did not open an answer stream.')
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let pending = ''
  let sequence = 0
  let terminal = false
  let messageId: string | undefined
  try {
    while (true) {
      const { done, value } = await reader.read()
      pending = (pending + decoder.decode(value, { stream: !done })).replace(/\r\n/g, '\n')
      if (pending.length > 1000000) throw new Error('The answer stream exceeded its limit.')
      let boundary: number
      while ((boundary = pending.indexOf('\n\n')) >= 0) {
        const frame = pending.slice(0, boundary)
        pending = pending.slice(boundary + 2)
        const data = frame
          .split('\n')
          .filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).trimStart())
          .join('\n')
        if (!data) continue
        const event = JSON.parse(data) as ChatEvent
        // Reject mixed conversations, out-of-order events and post-terminal content.
        if (
          terminal ||
          event.conversation_id !== id ||
          !Number.isInteger(event.sequence) ||
          event.sequence !== sequence + 1 ||
          typeof event.text !== 'string' ||
          !Array.isArray(event.sources) ||
          (messageId && event.message_id !== messageId)
        )
          throw new Error('Invalid answer stream.')
        sequence = event.sequence
        messageId = event.message_id
        onEvent(event)
        if (event.type === 'message_failed') throw new Error(event.text)
        if (event.type === 'message_completed') terminal = true
      }
      if (done) break
    }
    if (!terminal) throw new Error('The answer was interrupted. Please retry.')
  } finally {
    // Cancel the transport on parser errors and navigation as well as user cancellation.
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}

export function getAgentReadiness(): Promise<AgentReadiness> {
  // Check server configuration without sending a generation request or exposing credentials.
  return request('/agent/readiness', 'GET')
}
