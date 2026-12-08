import { randomBytes } from 'node:crypto'
import { existsSync } from 'node:fs'

import * as vscode from 'vscode'

import type { PermissionAsk } from './acp/chat'
import { AcpChat } from './acp/chat'
import { AcpConnection } from './acp/connection'
import type { ClientSettings, RawClientSettings } from './config'
import { parseClientSettings } from './config'
import { summarizeVerdict } from './killswitch/run'
import type { Verdict } from './killswitch/types'
import { exec, findOnPath } from './node/exec'
import type { LiveWire } from './node/spawn-wire'
import { spawnWire } from './node/spawn-wire'
import { summarizeIntegrations } from './remote/integrations'
import { hermesInvocation, invalidHostReason, runRemote, sshArgv, sshFailureText } from './remote/ssh'
import type { MirrorState } from './startup'
import { chatWorkingDirectory, mirrorDir, refreshFromServer, runGate } from './startup'
import { overallTone, shouldOpenPage, statusPage } from './status-page'
import { chatHtml } from './ui/chat-html'
import { renderPage } from './ui/page'

const SECTION = 'hermesClient'
const findLocal = (command: string) => findOnPath(command, process.env, process.platform === 'win32', existsSync)

function readSettings(): ClientSettings {
  const config = vscode.workspace.getConfiguration(SECTION)
  const raw: RawClientSettings = {}

  for (const key of ['chat', 'killswitch', 'local', 'mirror', 'remote'] as const) {
    raw[key] = config.get(key) as never
  }

  return parseClientSettings(raw)
}

class HermesClient implements vscode.Disposable {
  private chat: { panel: vscode.WebviewPanel; session: AcpChat | null; wire: LiveWire | null } | null = null
  private mirror: MirrorState | null = null
  /** A blocked verdict the user chose to pass for this session (`onBlock: ask`). */
  private overridden = false
  private page: null | vscode.WebviewPanel = null
  private readonly statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 50)
  private verdict: null | Verdict = null

  constructor(private readonly context: vscode.ExtensionContext) {
    this.statusBar.command = `${SECTION}.showStatus`
    this.statusBar.text = '$(shield) Hermes'
    this.statusBar.show()
  }

  dispose(): void {
    this.statusBar.dispose()
    this.page?.dispose()
    this.chat?.wire?.kill()
    this.chat?.panel.dispose()
  }

  async startup(): Promise<void> {
    const settings = readSettings()
    const gate = settings.killswitch.settings

    if (gate.enabled && gate.runOnStartup) {
      await this.runKillswitch(false)
    }

    if (settings.mirror.onStartup && settings.remote.host && !this.blocked()) {
      await this.refreshMirror(false)
    }

    if (shouldOpenPage(settings, this.verdict, this.mirror)) {
      this.showStatus()
    }
  }

  private blocked(): boolean {
    return this.verdict?.blocked === true && !this.overridden
  }

  async runKillswitch(reveal = true): Promise<void> {
    const settings = readSettings()
    this.statusBar.text = '$(sync~spin) Hermes: checking…'
    this.verdict = await runGate(settings, exec)
    this.overridden = false
    this.repaint(settings)

    if (reveal) {
      this.showStatus()
    }
  }

  async refreshMirror(reveal = true): Promise<void> {
    const settings = readSettings()

    if (!(await this.allowed(settings))) {
      return
    }

    const invalid = invalidHostReason(settings.remote.host)

    if (invalid) {
      void vscode.window.showWarningMessage(`Hermes: ${invalid}`)

      return
    }

    this.statusBar.text = '$(sync~spin) Hermes: mirroring…'
    this.mirror = await refreshFromServer(settings, exec, this.context.globalStorageUri.fsPath, findLocal)
    this.repaint(settings)

    if (reveal) {
      this.showStatus()
    }
  }

  /** The gate: true when the client may talk to the server. Runs the checks if none ran yet. */
  private async allowed(settings: ClientSettings): Promise<boolean> {
    if (!settings.killswitch.settings.enabled) {
      return true
    }

    if (!this.verdict) {
      this.verdict = await runGate(settings, exec)
      this.repaint(settings)
    }

    if (!this.blocked()) {
      return true
    }

    const summary = summarizeVerdict(this.verdict)
    const actions = settings.killswitch.settings.onBlock === 'ask' ? ['Show table', 'Run again', 'Continue this session'] : ['Show table', 'Run again']
    const choice = await vscode.window.showErrorMessage(summary, ...actions)

    if (choice === 'Show table') {
      this.showStatus()
    } else if (choice === 'Run again') {
      await this.runKillswitch(false)

      return !this.blocked()
    } else if (choice === 'Continue this session') {
      this.overridden = true
      this.repaint(settings)

      return true
    }

    return false
  }

  private repaint(settings: ClientSettings): void {
    const tone = overallTone(this.verdict, this.mirror)
    const icon = { block: '$(error)', ok: '$(shield)', warn: '$(warning)' }[tone]
    const label = this.blocked() ? 'blocked' : tone === 'ok' ? 'ready' : this.overridden ? 'override' : 'warnings'

    this.statusBar.text = `${icon} Hermes: ${label}`
    this.statusBar.tooltip = [
      this.verdict ? summarizeVerdict(this.verdict) : 'Killswitch has not run',
      this.mirror?.remote ? summarizeIntegrations(this.mirror.rows) : ''
    ]
      .filter(Boolean)
      .join('\n')
    this.statusBar.backgroundColor = this.blocked() ? new vscode.ThemeColor('statusBarItem.errorBackground') : undefined

    if (this.page) {
      this.page.webview.html = renderPage(statusPage(settings, this.verdict, this.mirror))
    }
  }

  showStatus(): void {
    if (!this.page) {
      this.page = vscode.window.createWebviewPanel('hermesClientStatus', 'Hermes Client', vscode.ViewColumn.Active, {
        enableScripts: false
      })
      this.page.onDidDispose(() => {
        this.page = null
      })
    }

    this.page.webview.html = renderPage(statusPage(readSettings(), this.verdict, this.mirror))
    this.page.reveal()
  }

  async openMirrorFolder(): Promise<void> {
    const settings = readSettings()

    if (invalidHostReason(settings.remote.host)) {
      void vscode.window.showWarningMessage('Hermes: no server configured (hermesClient.remote.host).')

      return
    }

    const dir = vscode.Uri.file(mirrorDir(settings, this.context.globalStorageUri.fsPath))

    await vscode.workspace.fs.createDirectory(dir)
    await vscode.commands.executeCommand('revealFileInOS', dir)
  }

  async showTutorRecord(): Promise<void> {
    const settings = readSettings()

    if (!(await this.allowed(settings))) {
      return
    }

    const result = await runRemote(exec, settings.remote, hermesInvocation(settings.remote, ['tutor', 'status']), {
      timeoutMs: 60_000
    })

    const text = result.code === 0 ? result.stdout.trim() : `Could not read the tutor record: ${sshFailureText(result)}`
    const document = await vscode.workspace.openTextDocument({ content: text, language: 'plaintext' })

    await vscode.window.showTextDocument(document, { preview: true })
  }

  async openChat(firstMessage?: string): Promise<void> {
    const settings = readSettings()

    if (!(await this.allowed(settings))) {
      return
    }

    const invalid = invalidHostReason(settings.remote.host)

    if (invalid) {
      void vscode.window.showWarningMessage(`Hermes: ${invalid}`)

      return
    }

    if (this.chat) {
      this.chat.panel.reveal()

      if (firstMessage) {
        void this.chat.panel.webview.postMessage({ text: firstMessage, type: 'send' })
      }

      return
    }

    const panel = vscode.window.createWebviewPanel('hermesClientChat', 'Hermes', vscode.ViewColumn.Beside, {
      enableScripts: true,
      retainContextWhenHidden: true
    })

    const chat = { panel, session: null as AcpChat | null, wire: null as LiveWire | null }
    let answerPermission: ((id: null | string) => void) | null = null
    let closed = false

    // The connection can outlive the panel by a moment (ssh reports its exit after the tab is gone).
    const post = (message: Record<string, unknown>) => {
      this.noteChatProgress(message)

      if (!closed) {
        void panel.webview.postMessage(message)
      }
    }

    const askPermission = (ask: PermissionAsk) =>
      new Promise<null | string>(resolve => {
        answerPermission = resolve
        post({ options: ask.options, title: ask.title, type: 'ask' })
      })

    const connect = async () => {
      post({ text: `Connecting to ${settings.remote.host}…`, type: 'status' })

      const cwd = await chatWorkingDirectory(settings, exec)

      chat.wire = spawnWire(settings.remote.sshPath, sshArgv(settings.remote, hermesInvocation(settings.remote, ['acp']), 15))
      chat.wire.wire.onClose(reason => post({ text: `Disconnected: ${reason}`, type: 'error' }))
      chat.session = new AcpChat(new AcpConnection(chat.wire.wire), event => post(event), askPermission)

      const { agent } = await chat.session.start(cwd, String(this.context.extension.packageJSON.version))

      post({ text: `${agent} on ${settings.remote.host} · ${cwd}`, type: 'status' })

      if (firstMessage) {
        post({ text: firstMessage, type: 'send' })
      }
    }

    const handlers: Record<string, (message: { id?: null | string; text?: string }) => Promise<void> | void> = {
      cancel: () => chat.session?.cancel(),
      permission: message => {
        answerPermission?.(message.id ?? null)
        answerPermission = null
      },
      practice: () => this.startTutor('practice'),
      prompt: async message => {
        try {
          const stopReason = await chat.session?.prompt(message.text ?? '')

          if (stopReason && stopReason !== 'end_turn') {
            post({ text: `(${stopReason})`, type: 'note' })
          }

          post({ type: 'done' })
        } catch (error) {
          post({ text: error instanceof Error ? error.message : String(error), type: 'error' })
        }
      },
      ready: () => connect().catch(error => post({ text: `Could not start the chat: ${error instanceof Error ? error.message : String(error)}`, type: 'error' })),
      tutor: () => this.startTutor('teach')
    }

    panel.webview.html = chatHtml(randomBytes(16).toString('base64'))
    panel.webview.onDidReceiveMessage((message: { id?: null | string; text?: string; type: string }) => void handlers[message.type]?.(message))
    panel.onDidDispose(() => {
      closed = true
      chat.wire?.kill()
      this.chat = null
    })
    this.chat = chat
  }

  /**
   * Tutor mode in the client: ask what to learn, then hand `/tutor …` to the chat. A topic passed
   * with the command (a keybinding's `args`) skips the question.
   */
  async startTutor(kind: 'practice' | 'teach', given?: unknown): Promise<void> {
    const topic =
      typeof given === 'string'
        ? given
        : await vscode.window.showInputBox(
            kind === 'teach'
              ? { placeHolder: 'e.g. why TCP needs a three-way handshake', prompt: 'What do you want to understand? (empty: continue the open lesson)' }
              : { placeHolder: 'e.g. derivatives', prompt: 'What do you want to practise? (empty: whatever is due today)' }
          )

    if (topic === undefined) {
      return
    }

    await this.openChat(`/${kind === 'teach' ? 'tutor' : 'tutor-practice'} ${topic.trim()}`.trim())
  }

  private readonly chatProgress = { agentChars: 0, status: '', turns: 0 }

  private noteChatProgress(message: Record<string, unknown>): void {
    if (message.type === 'status') {
      this.chatProgress.status = String(message.text)
    } else if (message.type === 'agent') {
      this.chatProgress.agentChars += String(message.text).length
    } else if (message.type === 'done') {
      this.chatProgress.turns += 1
    }
  }

  /** What the client currently knows, for another extension or a test to read. */
  snapshot(): ClientSnapshot {
    return { blocked: this.blocked(), chat: { ...this.chatProgress }, mirror: this.mirror, verdict: this.verdict }
  }
}

/** The extension's `exports`: read-only state. */
export interface ClientSnapshot {
  blocked: boolean
  chat: { agentChars: number; status: string; turns: number }
  mirror: MirrorState | null
  verdict: null | Verdict
}

export function activate(context: vscode.ExtensionContext): { snapshot(): ClientSnapshot } {
  const client = new HermesClient(context)

  const commands: Record<string, (argument?: unknown) => unknown> = {
    checkIntegrations: () => client.refreshMirror(),
    openChat: () => client.openChat(),
    openMirror: () => client.openMirrorFolder(),
    refreshMirror: () => client.refreshMirror(),
    runKillswitch: () => client.runKillswitch(),
    showStatus: () => client.showStatus(),
    showTutorRecord: () => client.showTutorRecord(),
    startFromWork: () => client.openChat('/tutor-from-work'),
    startPractice: topic => client.startTutor('practice', topic),
    startTutor: topic => client.startTutor('teach', topic)
  }

  context.subscriptions.push(
    client,
    ...Object.entries(commands).map(([name, run]) => vscode.commands.registerCommand(`${SECTION}.${name}`, run))
  )
  void client.startup()

  return { snapshot: () => client.snapshot() }
}

export function deactivate(): void {}
