import { describe, expect, it } from 'vitest'

import type { Wire } from './acp/connection'
import { renderEvent, runTerminalChat } from './terminal-chat'

/** A wire to a scripted agent that answers each prompt and asks permission when told to. */
function agentWire() {
  const prompts: string[] = []
  const closers: ((reason: string) => void)[] = []
  let deliver: (chunk: string) => void = () => undefined
  let permission: unknown = null
  let pendingPrompt: unknown = null
  const send = (frame: unknown) => deliver(`${JSON.stringify(frame)}\n`)

  const wire: Wire = {
    onClose: listener => closers.push(listener),
    onData: listener => {
      deliver = listener
    },
    write: line => {
      const message = JSON.parse(line) as { id?: number | string; method?: string; params?: { prompt?: { text: string }[] }; result?: unknown }

      queueMicrotask(() => {
        if (message.method === 'initialize') {
          send({ id: message.id, jsonrpc: '2.0', result: { agentInfo: { name: 'Hermes' }, protocolVersion: 1 } })
        } else if (message.method === 'session/new') {
          send({ id: message.id, jsonrpc: '2.0', result: { sessionId: 's1' } })
        } else if (message.method === 'session/prompt') {
          const text = message.params?.prompt?.[0].text ?? ''

          prompts.push(text)
          send({ jsonrpc: '2.0', method: 'session/update', params: { update: { content: { text: `echo: ${text}`, type: 'text' }, sessionUpdate: 'agent_message_chunk' } } })

          if (text.includes('run')) {
            pendingPrompt = message.id
            send({ id: 'p1', jsonrpc: '2.0', method: 'session/request_permission', params: { options: [{ kind: 'allow_once', name: 'Allow', optionId: 'yes' }, { kind: 'reject_once', name: 'Deny', optionId: 'no' }], toolCall: { title: 'terminal: ls' } } })
          } else {
            send({ id: message.id, jsonrpc: '2.0', result: { stopReason: 'end_turn' } })
          }
        } else if (message.id === 'p1') {
          permission = message.result
          send({ id: pendingPrompt, jsonrpc: '2.0', result: { stopReason: 'end_turn' } })
        }
      })
    }
  }

  return { close: (reason: string) => closers.forEach(listener => listener(reason)), permission: () => permission, prompts, wire }
}

function scriptedIo(lines: string[]) {
  const written: string[] = []
  const queue = [...lines]

  return { io: { nextLine: async () => queue.shift() ?? null, write: (text: string) => void written.push(text) }, output: () => written.join('') }
}

describe('terminal chat', () => {
  it('sends each line as a turn, prints the answer, and leaves on /quit', async () => {
    const agent = agentWire()
    const terminal = scriptedIo(['/tutor limits', '', 'second message', '/quit', 'never sent'])
    const result = await runTerminalChat({ clientVersion: '0.1.0', cwd: '/home/hermes', io: terminal.io, wire: agent.wire })

    expect(agent.prompts).toEqual(['/tutor limits', 'second message'])
    expect(result).toEqual({ lost: null, turns: 2 })
    expect(terminal.output()).toContain('Connected to Hermes')
    expect(terminal.output()).toContain('echo: /tutor limits')
  })

  it('asks the user about a tool call and answers the agent with the chosen option', async () => {
    const agent = agentWire()
    const terminal = scriptedIo(['please run it', '2'])

    await runTerminalChat({ clientVersion: '0.1.0', cwd: '/', io: terminal.io, wire: agent.wire })

    expect(terminal.output()).toContain('Hermes asks to run: terminal: ls')
    expect(agent.permission()).toEqual({ outcome: { optionId: 'no', outcome: 'selected' } })
  })

  it('declines a tool call when the answer is not one of the numbers', async () => {
    const agent = agentWire()
    const terminal = scriptedIo(['please run it', 'what?'])

    await runTerminalChat({ clientVersion: '0.1.0', cwd: '/', io: terminal.io, wire: agent.wire })

    expect(agent.permission()).toEqual({ outcome: { outcome: 'cancelled' } })
  })

  it('ends at the end of input and reports a lost connection', async () => {
    const agent = agentWire()
    const queue = ['hello']

    const io = {
      nextLine: async () => {
        const line = queue.shift()

        if (line === undefined) {
          agent.close('Connection reset by peer')

          return 'after the drop'
        }

        return line
      },
      write: () => undefined
    }

    const result = await runTerminalChat({ clientVersion: '0.1.0', cwd: '/', io, wire: agent.wire })

    expect(result.lost).toBe('Connection reset by peer')
    expect(agent.prompts).toEqual(['hello'])
  })

  it('shows a tool call once, however many updates it gets', () => {
    const seen = new Set<string>()

    expect(renderEvent({ id: 't1', status: 'pending', title: 'terminal: ls', type: 'tool' }, seen)).toContain('terminal: ls')
    expect(renderEvent({ id: 't1', status: 'completed', title: 'terminal: ls', type: 'tool' }, seen)).toBe('')
  })
})
