/**
 * The standalone client: the startup sequence in a terminal, without VS Code (killswitch table,
 * server mirror, integration check), and with `--chat` a chat with Hermes on the server after it.
 * The same code the extension runs, for a PC without VS Code, a script, or a look at what the
 * extension would decide.
 *
 *   node cli.js --host hermes-dev [--chat] [--settings client.json] [--storage DIR] [--no-mirror]
 *
 * `--settings` is a JSON file shaped like the `hermesClient` settings (remote, killswitch, mirror…).
 * Exit code: 0 clear, 1 warnings, 2 blocked by the killswitch, 3 integrations in conflict,
 * 69 the chat lost its connection.
 */

import { existsSync, readFileSync } from 'node:fs'
import { createInterface } from 'node:readline'

import manifest from '../package.json'

import { parseArgs } from './cli-args'
import type { RawClientSettings } from './config'
import type { ClientSettings } from './config'
import { parseClientSettings } from './config'
import { summarizeVerdict } from './killswitch/run'
import { buildTable, renderTableText } from './killswitch/table'
import type { Verdict } from './killswitch/types'
import { exec, findOnPath } from './node/exec'
import { spawnWire } from './node/spawn-wire'
import { integrationsTable, summarizeIntegrations } from './remote/integrations'
import { summarizeMirror } from './remote/mirror'
import { hermesInvocation, invalidHostReason, sshArgv } from './remote/ssh'
import { chatWorkingDirectory, mirrorDir, refreshFromServer, runGate } from './startup'
import { overallTone } from './status-page'
import type { TerminalIo } from './terminal-chat'
import { runTerminalChat } from './terminal-chat'

async function main(): Promise<number> {
  const options = parseArgs(process.argv.slice(2))

  if (typeof options === 'string') {
    console.error(`${options}\nusage: cli.js [--host SSH_ALIAS] [--chat] [--settings FILE.json] [--storage DIR] [--no-mirror]`)

    return 64
  }

  const raw: RawClientSettings = options.settings ? (JSON.parse(readFileSync(options.settings, 'utf8')) as RawClientSettings) : {}

  if (options.host) {
    raw.remote = { ...raw.remote, host: options.host }
  }

  const settings = parseClientSettings(raw)
  const gate = settings.killswitch.settings
  const verdict = gate.enabled ? await runGate(settings, exec) : null

  if (verdict) {
    console.log(renderTableText(buildTable(verdict, gate.table)))
    console.log(`\n${summarizeVerdict(verdict)}`)
  }

  settings.killswitch.problems.forEach(problem => console.log(`settings: ${problem}`))

  if (verdict?.blocked) {
    return 2
  }

  const code = options.mirror && settings.remote.host ? await mirrorAndCompare(settings, options.storage, verdict) : verdict && overallTone(verdict, null) !== 'ok' ? 1 : 0

  if (!options.chat) {
    return code
  }

  if (invalidHostReason(settings.remote.host)) {
    console.error(`chat: ${invalidHostReason(settings.remote.host)}`)

    return 64
  }

  return (await chat(settings)) ?? code
}

function terminalIo(): TerminalIo & { close(): void } {
  const reader = createInterface({ input: process.stdin, terminal: false })
  const lines = reader[Symbol.asyncIterator]()

  return {
    close: () => reader.close(),
    nextLine: async prompt => {
      if (process.stdin.isTTY) {
        process.stdout.write(prompt)
      }

      const next = await lines.next()

      return next.done ? null : next.value
    },
    write: text => void process.stdout.write(text)
  }
}

/** The chat; resolves with an exit code when it ended badly, undefined when it simply ended. */
async function chat(settings: ClientSettings): Promise<number | undefined> {
  const cwd = await chatWorkingDirectory(settings, exec)
  const live = spawnWire(settings.remote.sshPath, sshArgv(settings.remote, hermesInvocation(settings.remote, ['acp']), 15))
  const io = terminalIo()

  console.log(`\nChat with Hermes on ${settings.remote.host} (${cwd})`)

  try {
    const { lost } = await runTerminalChat({ clientVersion: manifest.version, cwd, io, wire: live.wire })

    if (lost) {
      console.error(`\nDisconnected: ${lost}`)

      return 69
    }

    return undefined
  } finally {
    live.kill()
    io.close()
  }
}

async function mirrorAndCompare(settings: ClientSettings, storage: string, verdict: null | Verdict): Promise<number> {
  const find = (command: string) => findOnPath(command, process.env, process.platform === 'win32', existsSync)
  const mirror = await refreshFromServer(settings, exec, storage, find)

  console.log(`\nMirror of ${settings.remote.host}: ${mirrorDir(settings, storage)}`)

  if (mirror.report) {
    console.log(summarizeMirror(mirror.report))
  }

  if (mirror.error) {
    console.log(`Not read from the server: ${mirror.error}`)
  }

  if (mirror.remote) {
    console.log(`\n${renderTableText(integrationsTable(mirror.rows))}`)
    console.log(`\n${summarizeIntegrations(mirror.rows)}`)
  }

  const tone = overallTone(verdict, mirror)

  return tone === 'block' ? 3 : tone === 'warn' ? 1 : 0
}

main().then(
  code => process.exit(code),
  error => {
    console.error(error instanceof Error ? error.message : String(error))
    process.exit(70)
  }
)
