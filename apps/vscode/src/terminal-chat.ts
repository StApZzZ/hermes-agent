/**
 * The chat of the standalone client: the same ACP session the editor's chat panel runs, on a
 * terminal's lines. Input and output are handed in, so a pipe, a script and a test drive it the
 * same way a keyboard does.
 */

import type { ChatEvent, PermissionAsk } from './acp/chat'
import { AcpChat } from './acp/chat'
import type { Wire } from './acp/connection'
import { AcpConnection } from './acp/connection'

export interface TerminalIo {
  /** The next line the user typed; null when input has ended. */
  nextLine(prompt: string): Promise<null | string>
  write(text: string): void
}

const QUIT = new Set(['/exit', '/quit'])

/** What one agent event adds to the terminal; tool calls are shown once, when they start. */
export function renderEvent(event: ChatEvent, seenTools: Set<string>): string {
  if (event.type === 'agent') {
    return event.text
  }

  if (event.type === 'tool' && event.title && !seenTools.has(event.id)) {
    seenTools.add(event.id)

    return `\n  [tool] ${event.title}\n`
  }

  if (event.type === 'plan') {
    return `\n${event.entries.map(entry => `  [${entry.status}] ${entry.content}`).join('\n')}\n`
  }

  return ''
}

async function choose(ask: PermissionAsk, io: TerminalIo): Promise<null | string> {
  io.write(`\nHermes asks to run: ${ask.title}\n${ask.options.map((option, index) => `  ${index + 1}. ${option.name}`).join('\n')}\n`)

  const answer = await io.nextLine('choose a number (anything else declines): ')
  const picked = ask.options[Number(answer) - 1]

  return picked ? picked.optionId : null
}

/**
 * Run the chat until `/quit` or the end of input. Returns how many turns were answered and
 * whether the connection was lost on the way.
 */
export async function runTerminalChat(options: {
  clientVersion: string
  cwd: string
  io: TerminalIo
  wire: Wire
}): Promise<{ lost: null | string; turns: number }> {
  const { io } = options
  const seenTools = new Set<string>()
  // Held in an object: the close listener writes it while the loop below reads it.
  const state: { lost: null | string } = { lost: null }

  options.wire.onClose(reason => {
    state.lost = reason
  })

  const chat = new AcpChat(new AcpConnection(options.wire), event => io.write(renderEvent(event, seenTools)), ask => choose(ask, io))
  const { agent } = await chat.start(options.cwd, options.clientVersion)

  io.write(`Connected to ${agent}. /tutor <topic> starts a lesson, /quit leaves.\n`)

  let turns = 0

  for (let line = await io.nextLine('\n> '); line !== null && state.lost === null; line = await io.nextLine('\n> ')) {
    const message = line.trim()

    if (QUIT.has(message)) {
      break
    }

    if (!message) {
      continue
    }

    try {
      const stopReason = await chat.prompt(message)

      turns += 1
      io.write(stopReason === 'end_turn' ? '\n' : `\n(${stopReason})\n`)
    } catch (error) {
      state.lost = state.lost ?? (error instanceof Error ? error.message : String(error))
    }
  }

  return { lost: state.lost, turns }
}
