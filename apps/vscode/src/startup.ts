/**
 * What the client does when it starts, with no VS Code in it: run the killswitch, and when it lets
 * the client through, refresh the mirror of the server and check that the integrations agree.
 * The extension and the terminal runner are two faces of this one sequence.
 */

import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'

import type { ClientSettings } from './config'
import { hostFolder } from './config'
import { createNodeRunners } from './killswitch/probes-node'
import { runKillswitch } from './killswitch/run'
import type { Verdict } from './killswitch/types'
import { nodeHomeReader } from './node/home-reader'
import type { IntegrationRow } from './remote/integrations'
import { checkIntegrations } from './remote/integrations'
import type { Inventory } from './remote/inventory'
import { parseInventory } from './remote/inventory'
import { legacyInventory, legacyScript, localLegacyOutputs, splitLegacyOutput } from './remote/legacy-inventory'
import type { MirrorReport, SyncCall } from './remote/mirror'
import { parseSyncReply, refreshMirror } from './remote/mirror'
import type { Exec } from './remote/ssh'
import { hermesInvocation, invalidHostReason, runRemote, sshFailureText } from './remote/ssh'

const SYNC_TIMEOUT_MS = 300_000
const INVENTORY_TIMEOUT_MS = 120_000

export interface MirrorState {
  /** Why the server could not be read this time; the mirror then shows what was fetched before. */
  error: null | string
  /** When the inventory on disk was fetched (this run or an earlier one). */
  inventoryAt: null | string
  local: Inventory | null
  remote: Inventory | null
  report: MirrorReport | null
  rows: IntegrationRow[]
}

export async function runGate(settings: ClientSettings, exec: Exec, now: () => number = Date.now): Promise<Verdict> {
  const remote = invalidHostReason(settings.remote.host) === null ? settings.remote : null

  return runKillswitch(settings.killswitch.settings, createNodeRunners(exec, remote), now)
}

export function mirrorDir(settings: ClientSettings, storageDir: string): string {
  return join(settings.mirror.directory || join(storageDir, 'mirror'), hostFolder(settings.remote.host))
}

function syncCall(settings: ClientSettings, exec: Exec): SyncCall {
  return async request => {
    const result = await runRemote(exec, settings.remote, hermesInvocation(settings.remote, ['sync', 'agent']), {
      input: JSON.stringify(request),
      timeoutMs: SYNC_TIMEOUT_MS
    })

    return parseSyncReply(result.stdout, result.code === 0 ? '' : sshFailureText(result))
  }
}

async function remoteInventory(settings: ClientSettings, exec: Exec): Promise<Inventory> {
  const result = await runRemote(exec, settings.remote, hermesInvocation(settings.remote, ['inventory', '--json']), {
    timeoutMs: INVENTORY_TIMEOUT_MS
  })

  const inventory = parseInventory(result.stdout)

  if (inventory) {
    return inventory
  }

  // A server one update behind still answers the older commands; compare what those can tell.
  const legacy = await runRemote(exec, settings.remote, legacyScript(settings.remote), { timeoutMs: INVENTORY_TIMEOUT_MS })
  const fallback = legacyInventory(splitLegacyOutput(legacy.stdout))

  if (!fallback) {
    throw new Error(`could not read what is installed on the server (${sshFailureText(legacy.code === 0 ? result : legacy)})`)
  }

  return { ...fallback, generated_at: new Date().toISOString() }
}

/** This PC's own inventory; null when there is no Hermes here. */
export async function localInventory(settings: ClientSettings, exec: Exec, find: (command: string) => null | string): Promise<Inventory | null> {
  const resolved = find(settings.local.hermesCommand)

  if (!resolved) {
    return null
  }

  const run = async (args: string[]) => (await exec(resolved, args, { timeoutMs: INVENTORY_TIMEOUT_MS })).stdout

  return parseInventory(await run(['inventory', '--json'])) ?? legacyInventory(await localLegacyOutputs(run, name => find(name) !== null, nodeHomeReader, dirname))
}

async function cachedInventory(dir: string): Promise<{ at: null | string; inventory: Inventory | null }> {
  try {
    const inventory = parseInventory(await readFile(join(dir, 'inventory.json'), 'utf8'))

    return { at: inventory?.generated_at ?? null, inventory }
  } catch {
    return { at: null, inventory: null }
  }
}

/**
 * Refresh the mirror and compare the two sides. A server that cannot be reached is not an error
 * of this step: it reports why, and answers from the copy made last time, which is what the copy
 * is for.
 */
export async function refreshFromServer(
  settings: ClientSettings,
  exec: Exec,
  storageDir: string,
  find: (command: string) => null | string
): Promise<MirrorState> {
  const dir = mirrorDir(settings, storageDir)
  const state: MirrorState = { error: null, inventoryAt: null, local: null, remote: null, report: null, rows: [] }

  try {
    state.report = await refreshMirror({
      call: syncCall(settings, exec),
      dir,
      host: settings.remote.host,
      profiles: settings.mirror.profiles
    })
    state.remote = await remoteInventory(settings, exec)
    state.inventoryAt = state.remote.generated_at ?? null
    await mkdir(dir, { recursive: true })
    await writeFile(join(dir, 'inventory.json'), JSON.stringify(state.remote, null, 2))
  } catch (error) {
    state.error = error instanceof Error ? error.message : String(error)

    if (!state.remote) {
      const cached = await cachedInventory(dir)
      state.remote = cached.inventory
      state.inventoryAt = cached.at
    }
  }

  if (state.remote) {
    state.local = await localInventory(settings, exec, find)
    state.rows = checkIntegrations({ host: settings.remote.host, local: state.local, remote: state.remote })
  }

  return state
}

/** The folder on the server a chat session works in: the configured one, or the home folder for `~`. */
export async function chatWorkingDirectory(settings: ClientSettings, exec: Exec): Promise<string> {
  if (settings.chat.workingDirectory !== '~') {
    return settings.chat.workingDirectory
  }

  const home = await runRemote(exec, settings.remote, 'printf %s "$HOME"', { timeoutMs: 30_000 })

  return home.stdout.trim().split(/\r?\n/).at(-1) || '/'
}
