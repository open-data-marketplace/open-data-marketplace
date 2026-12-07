import { apiFetch, ApiError } from './auth'
import { getIssue, getIssues } from './dataIssues'
import type { IssueDetail } from './generated/issue_detail'
import type { SimilarIssue } from './generated/similar_issue'
import type { SimilarIssueInput } from './generated/similar_issue_input'
import type { SimilarIssuePage } from './generated/similar_issue_page'

export type IssueCandidate = Pick<
  IssueDetail,
  'id' | 'reference' | 'title' | 'description' | 'status' | 'data_domain' | 'resolution_summary'
> & {
  subjectName: string | null
  similarity?: Pick<SimilarIssue, 'similarity_label' | 'match_reasons'>
}
export interface KeywordIssuePage {
  items: IssueCandidate[]
  checked: number
  total: number
  nextOffset: number | null
}
interface McpReply {
  id?: number
  result?: {
    structuredContent?: SimilarIssuePage
    content?: { type: string; text?: string }[]
    isError?: boolean
  }
  error?: { message: string }
}

async function readReply(response: Response, id: number): Promise<McpReply> {
  // Streamable HTTP may return a JSON reply or an SSE envelope for the same tool result.
  if (!response.ok)
    throw new ApiError('Issue suggestions could not be loaded. Try again.', response.status)
  const text = await response.text()
  const messages: McpReply[] = response.headers.get('content-type')?.includes('text/event-stream')
    ? text.split(/\r?\n\r?\n/).flatMap((event) => {
        const data = event
          .split(/\r?\n/)
          .filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).trimStart())
          .join('\n')
        return data ? [JSON.parse(data) as McpReply] : []
      })
    : [JSON.parse(text) as McpReply]
  const reply = messages.find((message) => message.id === id)
  if (!reply || reply.error || !reply.result)
    throw new Error('Issue suggestions could not be loaded. Try again.')
  return reply
}

export async function findSimilarDataIssues(
  input: SimilarIssueInput,
  signal?: AbortSignal,
): Promise<SimilarIssuePage> {
  // Use the signed-in browser session and a short-lived MCP session; no agent credential is exposed.
  let session: string | null = null
  const headers: Record<string, string> = {
    Accept: 'application/json, text/event-stream',
    'Content-Type': 'application/json',
  }
  const send = (body: object) =>
    apiFetch('/mcp/', { method: 'POST', headers, body: JSON.stringify(body), signal })
  try {
    const initialized = await send({
      jsonrpc: '2.0',
      id: 1,
      method: 'initialize',
      params: {
        protocolVersion: '2024-11-05',
        capabilities: {},
        clientInfo: { name: 'marketplace-issue-finder', version: '1' },
      },
    })
    session = initialized.headers.get('mcp-session-id')
    await readReply(initialized, 1)
    if (session) headers['Mcp-Session-Id'] = session
    headers['MCP-Protocol-Version'] = '2024-11-05'
    const notification = await send({ jsonrpc: '2.0', method: 'notifications/initialized' })
    if (!notification.ok)
      throw new ApiError(
        'Issue suggestions could not be initialized. Try again.',
        notification.status,
      )
    const reply = await readReply(
      await send({
        jsonrpc: '2.0',
        id: 2,
        method: 'tools/call',
        params: { name: 'data_issue_find_similar', arguments: { input } },
      }),
      2,
    )
    const result = reply.result!
    if (result.isError) {
      // Registered tool errors contain sanitized business guidance, including index availability.
      const errorText = result.content?.find((block) => block.type === 'text')?.text
      let message = 'AI suggestions are unavailable. Try again or search by name or description.'
      if (errorText) {
        try {
          const error: { message?: string } = JSON.parse(errorText)
          if (typeof error.message === 'string') message = error.message
        } catch {
          /* Older MCP servers may not provide a structured error. */
        }
      }
      throw new Error(message)
    }
    const data = result.structuredContent
    if (!data || !Array.isArray(data.items))
      throw new Error('Issue suggestions could not be read. Try again.')
    return data
  } finally {
    // Closing a cancelled search also releases its transport session without delaying the next search.
    if (session) void apiFetch('/mcp/', { method: 'DELETE', headers }).catch(() => undefined)
  }
}

export function similarIssueCandidate(issue: SimilarIssue): IssueCandidate {
  // Preserve authoritative match wording rather than inventing duplicate certainty from a score.
  return {
    ...issue,
    resolution_summary: issue.resolution_summary ?? null,
    subjectName: issue.primary_subject?.name ?? null,
    similarity: { similarity_label: issue.similarity_label, match_reasons: issue.match_reasons },
  }
}

export async function searchDataIssueCandidates(
  sourceId: number,
  query: string,
  includeClosed: boolean,
  offset: number,
  signal?: AbortSignal,
): Promise<KeywordIssuePage> {
  // The list endpoint does not search descriptions. Read one bounded, authorized page of details.
  const page = await getIssues({
    categories: ['QUALITY'],
    ...(includeClosed ? {} : { scope: 'open' }),
    sort: 'newest',
    offset,
    limit: 20,
    signal,
  })
  const details: IssueDetail[] = []
  const candidates = page.items.filter((item) => item.id !== sourceId)
  // Small batches keep description search responsive without flooding the API with detail reads.
  for (let start = 0; start < candidates.length; start += 5) {
    details.push(
      ...(await Promise.all(
        candidates.slice(start, start + 5).map((item) => getIssue(item.id, signal)),
      )),
    )
  }
  const needle = query.trim().toLocaleLowerCase()
  const checked = offset + page.items.length
  return {
    items: details
      .filter((item) =>
        `${item.title}\n${item.description}\n${item.reference}`
          .toLocaleLowerCase()
          .includes(needle),
      )
      .map((item) => ({ ...item, subjectName: item.primary_subject?.name ?? null })),
    checked,
    total: page.total,
    nextOffset: checked < page.total ? checked : null,
  }
}
