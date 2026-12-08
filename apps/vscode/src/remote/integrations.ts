/**
 * Do the integrations on this PC and on the server agree? Two Hermes installs that each look fine
 * alone can still be wrong together: both polling one Telegram bot, both firing the same scheduled
 * job, a provider configured on the server whose CLI is not installed there. This compares the two
 * inventories and names each such case. With no Hermes on the PC there is nothing to disagree with,
 * and only the server's own consistency is checked.
 */

import type { TableModel } from '../killswitch/table'

import type { Inventory } from './inventory'

export type Agreement = 'conflict' | 'info' | 'ok' | 'warn'

export interface IntegrationRow {
  area: string
  item: string
  note: string
  pc: string
  server: string
  status: Agreement
}

interface Sides {
  host: string
  /** Null: no Hermes on this PC. */
  local: Inventory | null
  remote: Inventory
}

const ABSENT = '—'

function versions({ local, remote }: Sides): IntegrationRow[] {
  const server = remote.hermes?.version ?? '?'

  if (!local) {
    return [
      {
        area: 'Hermes',
        item: 'version',
        note: 'No Hermes on this PC: the server is the only installation, nothing to reconcile.',
        pc: 'not installed',
        server,
        status: 'info'
      }
    ]
  }

  const pc = local.hermes?.version ?? '?'
  const same = pc === server

  return [
    {
      area: 'Hermes',
      item: 'version',
      note: same ? '' : 'Different versions: settings one side writes may not be read by the other. Update the older one.',
      pc,
      server,
      status: same ? 'ok' : 'warn'
    }
  ]
}

function botTokens({ local, remote }: Sides): IntegrationRow[] {
  const rows: IntegrationRow[] = []
  const remotePrints = remote.platforms?.bot_token_fingerprints ?? {}
  const localPrints = local?.platforms?.bot_token_fingerprints ?? {}

  for (const [platform, print] of Object.entries(remotePrints)) {
    if (localPrints[platform] !== print) {
      continue
    }

    const pollingHere = local?.gateway?.running === true
    const pollingThere = remote.gateway?.running === true

    rows.push({
      area: 'Messaging',
      item: `${platform} bot token`,
      note:
        pollingHere && pollingThere
          ? 'The same bot is polled by both gateways right now: each takes messages the other never sees. Stop the gateway on one machine or give this PC its own bot.'
          : 'Both machines hold the same bot token. Only one gateway may run with it; starting the second one splits the messages between them.',
      pc: pollingHere ? 'same token, gateway running' : 'same token',
      server: pollingThere ? 'same token, gateway running' : 'same token',
      status: pollingHere && pollingThere ? 'conflict' : 'warn'
    })
  }

  return rows
}

function serverProviders({ remote }: Sides): IntegrationRow[] {
  const clis = remote.subscription_clis ?? {}
  const wanted = [remote.model?.provider, ...(remote.model?.fallbacks ?? []).map(entry => entry.provider)]
  const rows: IntegrationRow[] = []

  for (const provider of new Set(wanted)) {
    const cli = provider ? clis[provider] : undefined

    if (!provider || !cli) {
      continue
    }

    rows.push({
      area: 'Model',
      item: provider,
      note: cli.installed ? '' : `The server is set to use ${provider}, but its \`${cli.command}\` CLI is not installed there.`,
      pc: ABSENT,
      server: cli.installed ? 'CLI installed' : 'CLI missing',
      status: cli.installed ? 'ok' : 'conflict'
    })
  }

  return rows
}

function mcpServers({ local, remote }: Sides): IntegrationRow[] {
  if (!local?.mcp_servers || !remote.mcp_servers) {
    return []
  }

  const here = local.mcp_servers ?? {}
  const there = remote.mcp_servers ?? {}
  const rows: IntegrationRow[] = []

  for (const name of [...new Set([...Object.keys(here), ...Object.keys(there)])].sort()) {
    const pc = here[name]
    const server = there[name]

    const describe = (entry?: { target?: string; transport?: string }) =>
      entry ? `${entry.transport ?? '?'}: ${entry.target ?? '?'}` : ABSENT

    if (pc && server && describe(pc) !== describe(server)) {
      rows.push({
        area: 'MCP',
        item: name,
        note: 'One name, two different servers: a skill or prompt that names it gets different tools on each machine.',
        pc: describe(pc),
        server: describe(server),
        status: 'warn'
      })
    } else if (!pc || !server) {
      rows.push({
        area: 'MCP',
        item: name,
        note: pc ? 'Configured on this PC only.' : 'Configured on the server only (MCP servers are per machine and are not synced).',
        pc: describe(pc),
        server: describe(server),
        status: 'info'
      })
    }
  }

  return rows
}

function cronJobs({ local, remote }: Sides): IntegrationRow[] {
  if (!local?.cron_jobs || !remote.cron_jobs) {
    return []
  }

  const active = (inventory: Inventory | null) =>
    new Set((inventory?.cron_jobs ?? []).filter(job => job.state !== 'paused' && job.name).map(job => job.name as string))

  const there = active(remote)

  return [...active(local)]
    .filter(name => there.has(name))
    .sort()
    .map(name => ({
      area: 'Schedule',
      item: name,
      note: 'The same job is active on both machines and will run twice. Pause it on one.',
      pc: 'active',
      server: 'active',
      status: 'warn' as const
    }))
}

function memory({ local, remote }: Sides): IntegrationRow[] {
  const pc = local?.memory?.provider
  const server = remote.memory?.provider

  if (!pc || !server || pc === server) {
    return []
  }

  return [
    {
      area: 'Memory',
      item: 'provider',
      note: 'Different memory providers: what the agent remembers on one machine is not what it recalls on the other.',
      pc,
      server,
      status: 'warn'
    }
  ]
}

function plugins({ local, remote }: Sides): IntegrationRow[] {
  if (!local?.plugins || !remote.plugins) {
    return []
  }

  const enabled = (inventory: Inventory) =>
    new Map((inventory.plugins ?? []).filter(plugin => plugin.status === 'enabled').map(plugin => [plugin.name, plugin]))

  const here = enabled(local)
  const there = enabled(remote)
  const rows: IntegrationRow[] = []

  for (const name of [...new Set([...here.keys(), ...there.keys()])].sort()) {
    const pc = here.get(name)
    const server = there.get(name)

    // Bundled plugins come with the Hermes version, which has its own row.
    if (pc?.source === 'bundled' && server?.source === 'bundled') {
      continue
    }

    if (pc && server && pc.version !== server.version) {
      rows.push({
        area: 'Plugins',
        item: name,
        note: 'Enabled on both machines in different versions.',
        pc: pc.version ?? '?',
        server: server.version ?? '?',
        status: 'warn'
      })
    } else if (!pc || !server) {
      rows.push({
        area: 'Plugins',
        item: name,
        note: pc ? 'Enabled on this PC only.' : 'Enabled on the server only.',
        pc: pc ? (pc.version ?? 'enabled') : ABSENT,
        server: server ? (server.version ?? 'enabled') : ABSENT,
        status: 'info'
      })
    }
  }

  return rows
}

function skills({ host, local, remote }: Sides): IntegrationRow[] {
  if (!local?.skills || !remote.skills) {
    return []
  }

  const names = (inventory: Inventory) => new Set((inventory.skills ?? []).map(skill => skill.name))
  const here = names(local)
  const there = names(remote)
  const onlyHere = [...here].filter(name => !there.has(name)).sort()
  const onlyThere = [...there].filter(name => !here.has(name)).sort()

  if (onlyHere.length === 0 && onlyThere.length === 0) {
    return [{ area: 'Skills', item: 'installed set', note: '', pc: String(here.size), server: String(there.size), status: 'ok' }]
  }

  const synced = (local.sync?.hosts ?? []).includes(host)
  const sample = (list: string[]) => (list.length > 4 ? `${list.slice(0, 4).join(', ')} +${list.length - 4}` : list.join(', '))

  return [
    {
      area: 'Skills',
      item: 'installed set',
      note: synced
        ? 'The sets differ although `hermes sync` is enabled with this server: run `hermes sync run`.'
        : `The sets differ. \`hermes sync enable ${host}\` on this PC keeps skills, memory and settings in step.`,
      pc: onlyHere.length ? `only here: ${sample(onlyHere)}` : String(here.size),
      server: onlyThere.length ? `only there: ${sample(onlyThere)}` : String(there.size),
      status: synced ? 'warn' : 'info'
    }
  ]
}

function unreadable({ local, remote }: Sides): IntegrationRow[] {
  const rows: IntegrationRow[] = []

  for (const [side, inventory] of [
    ['server', remote],
    ['pc', local]
  ] as const) {
    // One row per reason: an install one update behind names four sections for the same reason.
    const byReason = new Map<string, string[]>()

    for (const [section, error] of Object.entries(inventory?.errors ?? {})) {
      byReason.set(error, [...(byReason.get(error) ?? []), section])
    }

    for (const [error, sections] of byReason) {
      rows.push({
        area: 'Inventory',
        item: sections.join(', '),
        note: `Not compared, the ${side === 'pc' ? 'PC' : 'server'} could not report it: ${error}`,
        pc: side === 'pc' ? 'unknown' : ABSENT,
        server: side === 'server' ? 'unknown' : ABSENT,
        status: 'warn'
      })
    }
  }

  return rows
}

const CHECKS: ((sides: Sides) => IntegrationRow[])[] = [
  versions,
  botTokens,
  serverProviders,
  mcpServers,
  cronJobs,
  memory,
  plugins,
  skills,
  unreadable
]

const ORDER: Record<Agreement, number> = { conflict: 0, warn: 1, info: 2, ok: 3 }

/** Every finding, conflicts first. */
export function checkIntegrations(sides: Sides): IntegrationRow[] {
  return CHECKS.flatMap(check => check(sides))
    .map((row, index) => ({ index, row }))
    .sort((a, b) => ORDER[a.row.status] - ORDER[b.row.status] || a.index - b.index)
    .map(({ row }) => row)
}

export function summarizeIntegrations(rows: IntegrationRow[]): string {
  const count = (status: Agreement) => rows.filter(row => row.status === status).length
  const conflicts = count('conflict')
  const warnings = count('warn')

  if (conflicts === 0 && warnings === 0) {
    return 'Integrations agree between this PC and the server'
  }

  return `Integrations: ${conflicts} conflict(s), ${warnings} warning(s)`
}

const MARK: Record<Agreement, string> = { conflict: '⛔', info: 'ℹ', ok: '✓', warn: '⚠' }
const TONE = { conflict: 'block', info: 'note', ok: 'ok', warn: 'warn' } as const

/** The findings as the table the killswitch view already knows how to draw. */
export function integrationsTable(rows: IntegrationRow[]): TableModel {
  return {
    headers: ['', 'Area', 'Integration', 'This PC', 'Server', 'What it means'],
    rows: rows.map(row => ({
      cells: [MARK[row.status], row.area, row.item, row.pc, row.server, row.note],
      tone: TONE[row.status]
    }))
  }
}
