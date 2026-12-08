import { describe, expect, it } from 'vitest'

import type { ChatEvent } from './chat'
import { AcpChat, decodeUpdate } from './chat'
import type { Wire } from './connection'
import { AcpConnection } from './connection'

/** A wire whose far end is a scripted agent: `agent(message)` returns the frames to send back. */
function scripted(agent: (message: Record<string, unknown>, send: (frame: unknown) => void) => void) {
  const sent: Record<string, unknown>[] = []
  let deliver: (chunk: string) => void = () => undefined
  let closed: (reason: string) => void = () => undefined
  const send = (frame: unknown) => deliver(`${JSON.stringify(frame)}\n`)

  const wire: Wire = {
    onClose: listener => {
      closed = listener
    },
    onData: listener => {
      deliver = listener
    },
    write: line => {
      const message = JSON.parse(line) as Record<string, unknown>

      sent.push(message)
      queueMicrotask(() => agent(message, send))
    }
  }

  return { close: (reason: string) => closed(reason), deliver: (chunk: string) => deliver(chunk), sent, wire }
}

describe('ACP connection', () => {
  it('matches answers to requests even when a frame arrives in pieces after a banner', async () => {
    const far = scripted(() => undefined)
    const connection = new AcpConnection(far.wire)
    const answer = connection.request<{ value: number }>('initialize', {})
    const frame = JSON.stringify({ id: far.sent[0].id, jsonrpc: '2.0', result: { value: 7 } })

    far.deliver('Welcome to Ubuntu\n' + frame.slice(0, 10))
    far.deliver(frame.slice(10) + '\n')

    expect(await answer).toEqual({ value: 7 })
  })

  it('declines a method it does not offer, so the agent is not left waiting', async () => {
    const far = scripted(() => undefined)

    new AcpConnection(far.wire)
    far.deliver(`${JSON.stringify({ id: 5, jsonrpc: '2.0', method: 'fs/read_text_file', params: {} })}\n`)
    await Promise.resolve()

    expect(far.sent[0]).toMatchObject({ error: { code: -32601 }, id: 5 })
  })

  it('fails pending requests when the connection closes', async () => {
    const far = scripted(() => undefined)
    const connection = new AcpConnection(far.wire)
    const pending = connection.request('session/prompt', {})

    far.close('Connection reset by peer')

    await expect(pending).rejects.toThrow(/Connection reset/)
    await expect(connection.request('session/prompt', {})).rejects.toThrow(/closed/)
  })
})

describe('ACP chat', () => {
  it('runs a turn: handshake, session, streamed text, a permission request, the stop reason', async () => {
    const events: ChatEvent[] = []
    let permissionAnswer: unknown = null

    const far = scripted((message, send) => {
      const reply = (result: unknown) => send({ id: message.id, jsonrpc: '2.0', result })

      if (message.method === 'initialize') {
        reply({ agentInfo: { name: 'Hermes', version: '9' }, protocolVersion: 1 })
      } else if (message.method === 'session/new') {
        reply({ sessionId: 's1' })
      } else if (message.method === 'session/prompt') {
        const update = (body: unknown) => send({ jsonrpc: '2.0', method: 'session/update', params: { sessionId: 's1', update: body } })

        update({ content: { text: 'Hel', type: 'text' }, sessionUpdate: 'agent_message_chunk' })
        update({ content: { text: 'lo', type: 'text' }, sessionUpdate: 'agent_message_chunk' })
        update({ sessionUpdate: 'tool_call', status: 'pending', title: 'terminal: ls', toolCallId: 't1' })
        send({
          id: 'perm-1',
          jsonrpc: '2.0',
          method: 'session/request_permission',
          params: { options: [{ kind: 'allow_once', name: 'Allow', optionId: 'yes' }], sessionId: 's1', toolCall: { title: 'terminal: ls' } }
        })
      } else if (message.id === 'perm-1') {
        permissionAnswer = message.result
        send({ id: 3, jsonrpc: '2.0', result: { stopReason: 'end_turn' } })
      }
    })

    const chat = new AcpChat(new AcpConnection(far.wire), event => events.push(event), async ask => ask.options[0].optionId)

    expect(await chat.start('/home/hermes', '0.1.0')).toEqual({ agent: 'Hermes 9' })
    expect(await chat.prompt('/tutor limits')).toBe('end_turn')

    expect(far.sent.find(message => message.method === 'session/prompt')?.params).toEqual({
      prompt: [{ text: '/tutor limits', type: 'text' }],
      sessionId: 's1'
    })
    expect(events.filter(event => event.type === 'agent').map(event => event.text).join('')).toBe('Hello')
    expect(events.find(event => event.type === 'tool')).toMatchObject({ id: 't1', title: 'terminal: ls' })
    expect(permissionAnswer).toEqual({ outcome: { optionId: 'yes', outcome: 'selected' } })
  })

  it('refuses a server that speaks another protocol version', async () => {
    const far = scripted((message, send) => send({ id: message.id, jsonrpc: '2.0', result: { protocolVersion: 2 } }))
    const chat = new AcpChat(new AcpConnection(far.wire), () => undefined, async () => null)

    await expect(chat.start('/', '0.1.0')).rejects.toThrow(/ACP v2/)
  })

  it('ignores update kinds it does not draw', () => {
    expect(decodeUpdate({ update: { sessionUpdate: 'usage_update' } })).toBeNull()
    expect(decodeUpdate({ update: { availableCommands: [{ name: 'tutor' }], sessionUpdate: 'available_commands_update' } })).toEqual({
      commands: [{ description: '', name: 'tutor' }],
      type: 'commands'
    })
  })
})
