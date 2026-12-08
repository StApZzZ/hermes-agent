/**
 * An inventory for a Hermes that has no `hermes inventory` yet, put together from what every
 * install already has: a few commands (`--version`, `config get --json`, `plugins list --json`,
 * `gateway status`) and three places in its home (the skills folder, the job store, `.env`).
 * A secret never leaves its machine this way either: a bot token is hashed where it lies and only
 * the fingerprint is printed, the same one `hermes inventory` computes.
 *
 * What a side cannot report (no home found, an unreadable job store) is listed under `errors`,
 * so the integration check says "not compared" instead of comparing against nothing.
 */

import { createHash } from 'node:crypto'

import type { Inventory } from './inventory'
import { INVENTORY_SCHEMA } from './inventory'
import type { RemoteTarget } from './ssh'
import { hermesInvocation, shq } from './ssh'

const MARK = '@@hermes-inv'
const CLIS = ['claude', 'codex', 'gemini'] as const

const BOT_TOKEN_KEYS: Record<string, string> = {
  DISCORD_BOT_TOKEN: 'discord',
  SLACK_BOT_TOKEN: 'slack',
  TELEGRAM_BOT_TOKEN: 'telegram'
}

type Section =
  | 'bot_tokens'
  | 'clis'
  | 'cron_jobs'
  | 'gateway'
  | 'home'
  | 'mcp_servers'
  | 'memory'
  | 'model'
  | 'plugins'
  | 'skills'
  | 'sync'
  | 'version'

/** What each source printed, by section. A missing key means it gave nothing. */
export type LegacyOutputs = Partial<Record<Section, string>>

const QUERIES: [Section, string[]][] = [
  ['version', ['--version']],
  ['model', ['config', 'get', 'model', '--json']],
  ['mcp_servers', ['config', 'get', 'mcp_servers', '--json']],
  ['memory', ['config', 'get', 'memory.provider', '--json']],
  ['sync', ['config', 'get', 'sync', '--json']],
  ['plugins', ['plugins', 'list', '--json']],
  ['gateway', ['gateway', 'status']],
  ['home', ['config', 'path']]
]

/** The fingerprint `hermes inventory` gives a bot token (installation_inventory.token_fingerprint). */
export function tokenFingerprint(value: string): string {
  return createHash('sha256').update(`hermes-inventory-v1\0${value.trim()}`, 'utf8').digest('hex').slice(0, 16)
}

/** One script for the server: every source's output after its own marker line. */
export function legacyScript(target: RemoteTarget): string {
  const mark = (section: Section) => `printf '\\n${MARK}\\t%s\\n' ${section}`
  const hermes = (args: string[]) => `${hermesInvocation(target, args)} 2>/dev/null`
  const lines = QUERIES.map(([section, args]) => `${mark(section)}; ${hermes(args)}`)

  lines.push(
    `${mark('clis')}; for c in ${CLIS.map(shq).join(' ')}; do command -v "$c" >/dev/null 2>&1 && echo "$c"; done`,
    `home=$(dirname "$(${hermes(['config', 'path'])} | tail -n 1)")`,
    `envf=$(${hermes(['config', 'env-path'])} | tail -n 1)`,
    // Skill folders by path; hidden folders (.archive, .hub) are bookkeeping, not skills.
    `${mark('skills')}; [ -d "$home/skills" ] && (cd "$home/skills" && find . -name SKILL.md -not -path '*/.*' | sed 's#^\\./##; s#/SKILL\\.md$##')`,
    `${mark('cron_jobs')}; [ -f "$home/cron/jobs.json" ] && cat "$home/cron/jobs.json"`,
    // The token is hashed on the server; only "KEY<tab>fingerprint" crosses the wire.
    `${mark('bot_tokens')}; for k in ${Object.keys(BOT_TOKEN_KEYS).join(' ')}; do ` +
      `v=$(sed -n "s/^\\(export \\)\\{0,1\\}$k=//p" "$envf" 2>/dev/null | tail -n 1 | tr -d "\\"'\\r"); ` +
      `[ -n "$v" ] && printf '%s\\t%s\\n' "$k" "$(printf 'hermes-inventory-v1\\0%s' "$v" | sha256sum | cut -c1-16)"; done`,
    'true'
  )

  return lines.join('\n')
}

export function splitLegacyOutput(stdout: string): LegacyOutputs {
  const outputs: Record<string, string[]> = {}
  let current: null | string = null

  for (const line of stdout.split(/\r?\n/)) {
    const [mark, section] = line.split('\t')

    if (mark === MARK && section) {
      current = section
      outputs[current] = []
    } else if (current) {
      outputs[current].push(line)
    }
  }

  return Object.fromEntries(Object.entries(outputs).map(([section, lines]) => [section, lines.join('\n').trim()]))
}

/** What a PC install's home holds, read by this process (there may be no shell to script). */
export interface HomeReader {
  /** Skill folders under `<home>/skills`, as slash-separated relative paths. */
  listSkills(home: string): string[]
  /** A file's text, or null when it is absent or unreadable. */
  readText(path: string): null | string
}

/** `KEY=value` lines of a `.env` as "KEY<tab>fingerprint" for the bot tokens it holds. */
export function fingerprintEnv(text: string): string {
  const lines: string[] = []

  for (const key of Object.keys(BOT_TOKEN_KEYS)) {
    const match = [...text.matchAll(new RegExp(`^(?:export\\s+)?${key}=(.*)$`, 'gm'))].at(-1)
    const value = match?.[1].trim().replace(/^["']|["']$/g, '')

    if (value) {
      lines.push(`${key}\t${tokenFingerprint(value)}`)
    }
  }

  return lines.join('\n')
}

/** The same sources on this PC: one process per command, the home read directly. */
export async function localLegacyOutputs(
  run: (args: string[]) => Promise<string>,
  hasCli: (name: string) => boolean,
  reader: HomeReader,
  dirname: (path: string) => string
): Promise<LegacyOutputs> {
  const outputs: LegacyOutputs = { clis: CLIS.filter(hasCli).join('\n') }

  for (const [section, args] of QUERIES) {
    outputs[section] = (await run(args)).trim()
  }

  const config = outputs.home?.split(/\r?\n/).at(-1)?.trim()

  if (config) {
    const home = dirname(config)

    outputs.skills = reader.listSkills(home).join('\n')
    outputs.cron_jobs = reader.readText(`${home}/cron/jobs.json`) ?? ''
    const envPath = (await run(['config', 'env-path'])).trim().split(/\r?\n/).at(-1)?.trim()

    outputs.bot_tokens = fingerprintEnv((envPath && reader.readText(envPath)) || '')
  }

  return outputs
}

function json(text: string | undefined): unknown {
  if (!text) {
    return undefined
  }

  try {
    // A Windows editor may have left a byte-order mark on the job store.
    return JSON.parse(text.charCodeAt(0) === 0xfeff ? text.slice(1) : text)
  } catch {
    return undefined
  }
}

function mcpServers(value: unknown): Inventory['mcp_servers'] {
  const servers: NonNullable<Inventory['mcp_servers']> = {}

  for (const [name, raw] of Object.entries((value as Record<string, unknown> | undefined) ?? {})) {
    const cfg = (raw ?? {}) as { command?: unknown; enabled?: unknown; url?: unknown }

    // The same reduction the real command makes: which server it is, never its arguments.
    if (typeof cfg.url === 'string') {
      let host = ''

      try {
        host = new URL(cfg.url).hostname
      } catch {
        host = ''
      }

      servers[name] = { enabled: cfg.enabled !== false, target: host, transport: 'http' }
    } else {
      servers[name] = {
        enabled: cfg.enabled !== false,
        target: String(cfg.command ?? '').split('/').at(-1) ?? '',
        transport: 'stdio'
      }
    }
  }

  return servers
}

/** Job names and whether each still fires: an enabled job is never "paused", whatever it stores. */
function cronJobs(text: string | undefined): Inventory['cron_jobs'] | undefined {
  if (!text) {
    return []
  }

  const jobs = (json(text) as { jobs?: unknown } | undefined)?.jobs

  if (!Array.isArray(jobs)) {
    return undefined
  }

  return jobs.map(raw => {
    const job = (raw ?? {}) as { enabled?: unknown; id?: unknown; name?: unknown; state?: unknown }
    const stored = typeof job.state === 'string' ? job.state : ''
    const done = stored === 'completed' || stored === 'error'

    return {
      id: typeof job.id === 'string' ? job.id : undefined,
      name: typeof job.name === 'string' ? job.name : undefined,
      state: done ? stored : job.enabled === false ? 'paused' : 'scheduled'
    }
  })
}

function botTokens(text: string | undefined): Record<string, string> {
  const prints: Record<string, string> = {}

  for (const line of (text ?? '').split(/\r?\n/)) {
    const [key, print] = line.split('\t')

    if (BOT_TOKEN_KEYS[key] && /^[0-9a-f]{16}$/.test(print ?? '')) {
      prints[BOT_TOKEN_KEYS[key]] = print
    }
  }

  return prints
}

/**
 * The inventory those outputs amount to; null when not even the version line came back (no Hermes
 * there, or it cannot start).
 */
export function legacyInventory(outputs: LegacyOutputs): Inventory | null {
  const version = /Hermes Agent v(\S+)/.exec(outputs.version ?? '')?.[1]

  if (!version) {
    return null
  }

  const errors: Record<string, string> = {}
  const model = json(outputs.model) as { default?: string; model?: string; provider?: string } | string | undefined
  const installed = new Set((outputs.clis ?? '').split(/\s+/).filter(Boolean))
  const plugins = json(outputs.plugins)
  const sync = json(outputs.sync) as { hosts?: string[]; profiles?: string[] } | undefined
  const memory = json(outputs.memory)
  const jobs = cronJobs(outputs.cron_jobs)
  const homeKnown = Boolean(outputs.home?.trim())

  const inventory: Inventory = {
    errors,
    gateway: { running: /is running/i.test(outputs.gateway ?? '') && !/not running/i.test(outputs.gateway ?? '') },
    hermes: { version },
    // An unset key prints nothing: an install without mcp_servers has none, which is an answer.
    mcp_servers: mcpServers(json(outputs.mcp_servers)),
    memory: { provider: typeof memory === 'string' && memory ? memory : 'built-in' },
    model:
      typeof model === 'object' && model !== null
        ? { default: model.default ?? model.model, fallbacks: [], provider: model.provider }
        : { default: typeof model === 'string' ? model : undefined, fallbacks: [] },
    schema: INVENTORY_SCHEMA,
    subscription_clis: Object.fromEntries(CLIS.map(cli => [`${cli}-cli`, { command: cli, installed: installed.has(cli) }])),
    sync: { hosts: sync?.hosts ?? [], profiles: sync?.profiles ?? [] }
  }

  if (Array.isArray(plugins)) {
    inventory.plugins = plugins as Inventory['plugins']
  } else {
    errors.plugins = '`hermes plugins list --json` gave no list'
  }

  if (homeKnown) {
    inventory.platforms = { bot_token_fingerprints: botTokens(outputs.bot_tokens) }
    inventory.skills = (outputs.skills ?? '')
      .split(/\r?\n/)
      .filter(Boolean)
      .map(path => ({ category: path.split('/').slice(0, -1).join('/'), name: path.split('/').at(-1) as string }))

    if (jobs) {
      inventory.cron_jobs = jobs
    } else {
      errors.cron_jobs = 'the job store could not be read'
    }
  } else {
    for (const section of ['platforms', 'skills', 'cron_jobs']) {
      errors[section] = '`hermes config path` did not say where the home is'
    }
  }

  return inventory
}
