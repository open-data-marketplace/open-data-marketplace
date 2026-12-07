import { afterEach, describe, expect, it, vi } from 'vitest'
import { streamAgentMessage } from './agentChat'

function stream(frames: object[], terminal = true, crlf = false) {
  // Split every frame across transport chunks to exercise incremental UTF-8 decoding.
  const text = frames.map((frame) => `data: ${JSON.stringify(frame)}\n\n`).join('')
  const bytes = new TextEncoder().encode(crlf ? text.replace(/\n/g, '\r\n') : text)
  return new Response(
    new ReadableStream({
      start(controller) {
        for (let index = 0; index < bytes.length; index += 3)
          controller.enqueue(bytes.slice(index, index + 3))
        if (terminal) controller.close()
      },
    }),
    { headers: { 'Content-Type': 'text/event-stream' } },
  )
}
const base = { conversation_id: 'chat', message_id: 'turn', sources: [], degraded: false, text: '' }
afterEach(() => vi.unstubAllGlobals())

describe('agent answer transport', () => {
  it('preserves split Unicode deltas and terminal ordering without duplicated content', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        stream([
          { ...base, type: 'message_started', sequence: 1 },
          { ...base, type: 'answer_delta', sequence: 2, text: 'Gegevens één' },
          { ...base, type: 'message_completed', sequence: 3, text: 'Gegevens één' },
        ]),
      ),
    )
    const receive = vi.fn()
    await streamAgentMessage(
      'chat',
      { message: 'Vraag', request_id: 'id' },
      receive,
      new AbortController().signal,
    )
    expect(receive.mock.calls.map(([event]) => event.type)).toEqual([
      'message_started',
      'answer_delta',
      'message_completed',
    ])
    expect(receive.mock.calls[1][0].text).toBe('Gegevens één')
  })

  it('handles CRLF event boundaries split across chunks', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          stream([{ ...base, type: 'message_completed', sequence: 1, text: 'Done' }], true, true),
        ),
    )
    const receive = vi.fn()
    await streamAgentMessage(
      'chat',
      { message: 'Question', request_id: 'id' },
      receive,
      new AbortController().signal,
    )
    expect(receive).toHaveBeenCalledTimes(1)
  })

  it.each([
    [{ ...base, type: 'message_started', sequence: 2 }],
    [{ ...base, type: 'message_started', sequence: 1, conversation_id: 'other' }],
    [{ ...base, type: 'message_started', sequence: 1 }],
    [{ ...base, type: 'message_failed', sequence: 1, text: 'Provider unavailable' }],
  ])('rejects invalid, incomplete and failed streams', async (...frames) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(stream(frames)))
    await expect(
      streamAgentMessage(
        'chat',
        { message: 'Question', request_id: 'id' },
        vi.fn(),
        new AbortController().signal,
      ),
    ).rejects.toThrow()
  })
})
