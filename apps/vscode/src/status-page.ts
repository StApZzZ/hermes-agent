import type { ClientSettings } from './config'
import { summarizeVerdict } from './killswitch/run'
import { buildTable } from './killswitch/table'
import type { Verdict } from './killswitch/types'
import { integrationsTable, summarizeIntegrations } from './remote/integrations'
import type { Inventory } from './remote/inventory'
import { summarizeMirror } from './remote/mirror'
import type { MirrorState } from './startup'
import type { Page, PageSection } from './ui/page'

function inventoryTable(inventory: Inventory): PageSection['table'] {
  const count = (value: unknown) => (Array.isArray(value) ? String(value.length) : value ? String(Object.keys(value).length) : '?')

  const rows: [string, string][] = [
    ['Hermes', `${inventory.hermes?.version ?? '?'} (profile ${inventory.hermes?.profile ?? '?'})`],
    ['Model', `${inventory.model?.default ?? '?'} via ${inventory.model?.provider ?? '?'}`],
    ['Gateway', inventory.gateway?.running ? 'running' : 'not running'],
    ['Messaging platforms', (inventory.platforms?.connected ?? []).join(', ') || 'none'],
    ['MCP servers', Object.keys(inventory.mcp_servers ?? {}).join(', ') || 'none'],
    ['Plugins enabled', String((inventory.plugins ?? []).filter(plugin => plugin.status === 'enabled').length)],
    ['Skills', count(inventory.skills)],
    ['Scheduled jobs', count(inventory.cron_jobs)],
    ['Profiles', (inventory.profiles ?? []).join(', ') || '?'],
    ['Memory provider', inventory.memory?.provider ?? '?'],
    ['Secrets in .env', `${count(inventory.env_keys)} keys (names only are mirrored)`],
    ['Tutor', `${inventory.tutor?.open_sessions?.length ?? 0} open session(s), ${inventory.tutor?.due_today ?? 0} review(s) due`]
  ]

  return { headers: ['On the server', ''], rows: rows.map(cells => ({ cells, tone: 'ok' as const })) }
}

function mirrorSection(settings: ClientSettings, mirror: MirrorState | null): PageSection[] {
  if (!settings.remote.host) {
    return [
      {
        empty: 'No server configured. Set hermesClient.remote.host to an SSH alias to mirror a server.',
        heading: 'Server mirror',
        table: { headers: [], rows: [] }
      }
    ]
  }

  if (!mirror) {
    return [{ empty: 'Not refreshed yet in this session.', heading: 'Server mirror', table: { headers: [], rows: [] } }]
  }

  const note = [
    mirror.report ? summarizeMirror(mirror.report) : '',
    mirror.error ? `Not read from the server: ${mirror.error}` : '',
    mirror.error && mirror.remote ? `Showing the inventory from ${mirror.inventoryAt ?? 'an earlier run'}.` : ''
  ]
    .filter(Boolean)
    .join(' ')

  const sections: PageSection[] = [
    {
      empty: 'Nothing has been mirrored from this server yet.',
      heading: `Server mirror: ${settings.remote.host}`,
      note,
      table: mirror.remote ? inventoryTable(mirror.remote) : { headers: [], rows: [] }
    }
  ]

  if (mirror.remote) {
    sections.push({
      empty: 'Nothing to reconcile.',
      heading: 'Integrations: this PC and the server',
      note: summarizeIntegrations(mirror.rows),
      table: integrationsTable(mirror.rows)
    })
  }

  return sections
}

export function overallTone(verdict: null | Verdict, mirror: MirrorState | null): Page['tone'] {
  if (verdict?.blocked || mirror?.rows.some(row => row.status === 'conflict')) {
    return 'block'
  }

  const warned = (verdict?.failed.some(result => result.spec.severity !== 'info') ?? false) || (mirror?.rows.some(row => row.status === 'warn') ?? false)

  return warned || mirror?.error ? 'warn' : 'ok'
}

/** The client's status page: the killswitch table, the mirror, and how the integrations agree. */
export function statusPage(settings: ClientSettings, verdict: null | Verdict, mirror: MirrorState | null): Page {
  const killswitch = settings.killswitch.settings

  const gate: PageSection = verdict
    ? {
        empty: 'No failed checks.',
        heading: 'Killswitch',
        note: verdict.blocked ? 'A blocking check failed: chat and sync stay off until a run passes.' : undefined,
        table: buildTable(verdict, killswitch.table)
      }
    : {
        empty: killswitch.enabled ? 'Not run yet.' : 'Switched off (hermesClient.killswitch.enabled).',
        heading: 'Killswitch',
        table: { headers: [], rows: [] }
      }

  return {
    footer: [
      ...settings.killswitch.problems.map(problem => `Settings: ${problem}`),
      ...(verdict ? [`Checked at ${verdict.startedAt}`] : []),
      'Change the checks, the columns and when this page opens under Settings → Hermes Client.'
    ],
    sections: [gate, ...mirrorSection(settings, mirror)],
    summary: verdict ? summarizeVerdict(verdict) : 'Killswitch has not run',
    title: 'Hermes Client',
    tone: overallTone(verdict, mirror)
  }
}

/** Whether the settings ask for the page to open by itself after a startup run. */
export function shouldOpenPage(settings: ClientSettings, verdict: null | Verdict, mirror: MirrorState | null): boolean {
  const show = settings.killswitch.settings.table.show

  return show === 'always' || (show === 'onProblem' && overallTone(verdict, mirror) !== 'ok')
}
