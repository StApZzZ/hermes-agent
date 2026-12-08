/**
 * One chat with Hermes over ACP: opens the session, sends prompts, and turns the agent's stream of
 * updates into the events a view draws. Knows nothing about VS Code.
 */

import type { AcpConnection } from './connection'
import { ACP_PROTOCOL_VERSION } from './connection'

export interface PermissionOption {
  kind: string
  name: string
  optionId: string
}

export interface SlashCommand {
  description: string
  name: string
}

export type ChatEvent =
  | { commands: SlashCommand[]; type: 'commands' }
  | { entries: { content: string; status: string }[]; type: 'plan' }
  | { id: string; status: string; title: string; type: 'tool' }
  | { text: string; type: 'agent' }
  | { text: string; type: 'thought' }

export interface PermissionAsk {
  options: PermissionOption[]
  title: string
}

/** Resolves with the chosen option id, or null to cancel the request. */
export type PermissionPrompt = (ask: PermissionAsk) => Promise<null | string>

interface SessionUpdate {
  availableCommands?: { description?: string; name: string }[]
  content?: { text?: string; type?: string }
  entries?: { content?: string; status?: string }[]
  sessionUpdate?: string
  status?: string
  title?: string
  toolCallId?: string
}

type Decoder = (update: SessionUpdate) => ChatEvent | null

function text(kind: 'agent' | 'thought'): Decoder {
  return update => (update.content?.type === 'text' && update.content.text ? { text: update.content.text, type: kind } : null)
}

const tool: Decoder = update =>
  update.toolCallId
    ? { id: update.toolCallId, status: update.status ?? 'pending', title: update.title ?? '', type: 'tool' }
    : null

const DECODERS: Record<string, Decoder> = {
  agent_message_chunk: text('agent'),
  agent_thought_chunk: text('thought'),
  available_commands_update: update => ({
    commands: (update.availableCommands ?? []).map(command => ({
      description: command.description ?? '',
      name: command.name
    })),
    type: 'commands'
  }),
  plan: update => ({
    entries: (update.entries ?? []).map(entry => ({ content: entry.content ?? '', status: entry.status ?? 'pending' })),
    type: 'plan'
  }),
  tool_call: tool,
  tool_call_update: tool
}

/** A `session/update` as a chat event; null for the kinds this client does not draw. */
export function decodeUpdate(params: unknown): ChatEvent | null {
  const update = (params as { update?: SessionUpdate } | null)?.update

  return update?.sessionUpdate ? (DECODERS[update.sessionUpdate]?.(update) ?? null) : null
}

export class AcpChat {
  private sessionId: null | string = null

  constructor(
    private readonly connection: AcpConnection,
    private readonly onEvent: (event: ChatEvent) => void,
    askPermission: PermissionPrompt
  ) {
    connection.onNotification('session/update', params => {
      const event = decodeUpdate(params)

      if (event) {
        this.onEvent(event)
      }
    })

    connection.onRequest('session/request_permission', async params => {
      const request = params as { options?: PermissionOption[]; toolCall?: { title?: string } }
      const chosen = await askPermission({ options: request.options ?? [], title: request.toolCall?.title ?? 'Tool call' })

      return { outcome: chosen === null ? { outcome: 'cancelled' } : { optionId: chosen, outcome: 'selected' } }
    })
  }

  /** Handshake and a new session whose working directory on the server is `cwd`. */
  async start(cwd: string, clientVersion: string): Promise<{ agent: string }> {
    const hello = await this.connection.request<{ agentInfo?: { name?: string; version?: string }; protocolVersion: number }>(
      'initialize',
      {
        clientCapabilities: { fs: { readTextFile: false, writeTextFile: false }, terminal: false },
        clientInfo: { name: 'hermes-vscode-client', title: 'Hermes Client for VS Code', version: clientVersion },
        protocolVersion: ACP_PROTOCOL_VERSION
      }
    )

    if (hello.protocolVersion !== ACP_PROTOCOL_VERSION) {
      throw new Error(`the server speaks ACP v${hello.protocolVersion}; this client speaks v${ACP_PROTOCOL_VERSION}`)
    }

    const session = await this.connection.request<{ sessionId: string }>('session/new', { cwd, mcpServers: [] })
    this.sessionId = session.sessionId

    const version = hello.agentInfo?.version === 'unknown' ? undefined : hello.agentInfo?.version

    return { agent: [hello.agentInfo?.name, version].filter(Boolean).join(' ') || 'Hermes' }
  }

  /** Send one user turn; resolves with the stop reason when the agent's turn ends. */
  async prompt(message: string): Promise<string> {
    if (this.sessionId === null) {
      throw new Error('the chat has not started')
    }

    const done = await this.connection.request<{ stopReason: string }>('session/prompt', {
      prompt: [{ text: message, type: 'text' }],
      sessionId: this.sessionId
    })

    return done.stopReason
  }

  cancel(): void {
    if (this.sessionId !== null) {
      this.connection.notify('session/cancel', { sessionId: this.sessionId })
    }
  }
}
