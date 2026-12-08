import { describe, expect, it } from 'vitest'

import { runKillswitch, summarizeVerdict } from './run'
import { parseKillswitchSettings } from './settings'
import { buildTable, renderTableHtml, renderTableText } from './table'
import type { CheckSpec, ProbeRunners } from './types'

function runners(overrides: Partial<ProbeRunners> = {}): ProbeRunners {
  return {
    cli: async () => ({ detail: 'v1.0', ok: true }),
    http: async () => ({ detail: 'HTTP 200', status: 200 }),
    remoteCli: async () => ({ detail: 'v2.0', ok: true }),
    tcp: async () => ({ detail: 'port open', ok: true }),
    ...overrides
  }
}

function only(checks: Partial<CheckSpec>[], extra: Record<string, unknown> = {}) {
  return parseKillswitchSettings({ checks, useDefaultChecks: false, ...extra })
}

describe('killswitch settings', () => {
  it('lets a user check replace the built-in one with the same id', () => {
    const { settings } = parseKillswitchSettings({
      checks: [{ id: 'api-openai', kind: 'http', severity: 'block', target: 'https://llm.internal' }]
    })

    const openai = settings.checks.filter(check => check.id === 'api-openai')

    expect(openai).toHaveLength(1)
    expect(openai[0]).toMatchObject({ severity: 'block', target: 'https://llm.internal' })
    expect(settings.checks.some(check => check.id === 'remote-hermes')).toBe(true)
  })

  it('drops a malformed check and says why, keeping the rest', () => {
    const { problems, settings } = only([
      { id: 'good', kind: 'tcp', target: 'db:5432' },
      { id: 'no-target', kind: 'http' },
      { id: 'bad-kind', kind: 'ping' as never, target: 'x' }
    ])

    expect(settings.checks.map(check => check.id)).toEqual(['good'])
    expect(problems).toHaveLength(2)
    expect(problems.join('\n')).toContain('bad-kind')
  })

  it('switches a check off by id without restating it', async () => {
    const { settings } = parseKillswitchSettings({ disabledChecks: ['remote-hermes'] })
    const verdict = await runKillswitch(settings, runners({ remoteCli: async () => ({ detail: 'down', ok: false }) }))
    const hermes = verdict.results.find(result => result.spec.id === 'remote-hermes')

    expect(hermes?.state).toBe('skipped')
    expect(verdict.blocked).toBe(false)
  })

  it('ignores unknown table columns and keeps the chosen order', () => {
    const { problems, settings } = parseKillswitchSettings({ table: { columns: ['detail', 'bogus', 'check'] } })

    expect(settings.table.columns).toEqual(['detail', 'check'])
    expect(problems.join()).toContain('bogus')
  })
})

describe('killswitch verdict', () => {
  it('blocks when a block-severity check fails, and not when only a warning does', async () => {
    const failing = runners({ http: async () => ({ detail: 'ECONNREFUSED', status: null }) })
    const blocking = only([{ id: 'api', kind: 'http', severity: 'block', target: 'https://api' }])
    const warning = only([{ id: 'api', kind: 'http', severity: 'warn', target: 'https://api' }])

    expect((await runKillswitch(blocking.settings, failing)).blocked).toBe(true)

    const warned = await runKillswitch(warning.settings, failing)

    expect(warned.blocked).toBe(false)
    expect(warned.failed).toHaveLength(1)
    expect(summarizeVerdict(warned)).toContain('1 of 1 checks failed')
  })

  it('never blocks under onBlock: warnOnly', async () => {
    const { settings } = only([{ id: 'cli', kind: 'cli', severity: 'block', target: 'hermes' }], { onBlock: 'warnOnly' })
    const verdict = await runKillswitch(settings, runners({ cli: async () => ({ detail: 'not found on PATH', ok: false }) }))

    expect(verdict.blocked).toBe(false)
    expect(verdict.failed).toHaveLength(1)
  })

  it('counts any HTTP answer as available unless expectStatus narrows it', async () => {
    const unauthorized = runners({ http: async () => ({ detail: 'HTTP 401', status: 401 }) })
    const open = only([{ id: 'api', kind: 'http', severity: 'block', target: 'https://api' }])
    const strict = only([{ expectStatus: [200], id: 'api', kind: 'http', severity: 'block', target: 'https://api' }])

    expect((await runKillswitch(open.settings, unauthorized)).blocked).toBe(false)
    expect((await runKillswitch(strict.settings, unauthorized)).blocked).toBe(true)
  })

  it('skips server checks when no server is configured instead of failing them', async () => {
    const { settings } = only([{ id: 'srv', kind: 'remote-cli', severity: 'block', target: 'hermes' }])
    const verdict = await runKillswitch(settings, runners({ remoteCli: null }))

    expect(verdict.results[0].state).toBe('skipped')
    expect(verdict.blocked).toBe(false)
  })

  it('turns a probe that throws into a failed check, not a crashed run', async () => {
    const { settings } = only([{ id: 'db', kind: 'tcp', severity: 'block', target: 'db:5432' }])

    const verdict = await runKillswitch(
      settings,
      runners({
        tcp: async () => {
          throw new Error('boom')
        }
      })
    )

    expect(verdict.blocked).toBe(true)
    expect(verdict.failed[0].detail).toBe('boom')
  })
})

describe('killswitch table', () => {
  const failing = runners({ cli: async () => ({ detail: '<b>not found</b>', ok: false }) })

  it('shows the chosen columns, failures first', async () => {
    const { settings } = only(
      [
        { id: 'api', kind: 'http', severity: 'warn', target: 'https://api', title: 'API' },
        { id: 'tool', kind: 'cli', severity: 'block', target: 'tool', title: 'Tool' }
      ],
      { table: { columns: ['check', 'detail'] } }
    )

    const table = buildTable(await runKillswitch(settings, failing), settings.table)

    expect(table.headers).toEqual(['Check', 'Result'])
    expect(table.rows.map(row => row.cells[0])).toEqual(['Tool', 'API'])
    expect(table.rows[0].tone).toBe('block')
  })

  it('lists only failed checks under rows: problems', async () => {
    const { settings } = only(
      [
        { id: 'api', kind: 'http', target: 'https://api' },
        { id: 'tool', kind: 'cli', target: 'tool' }
      ],
      { table: { rows: 'problems' } }
    )

    const table = buildTable(await runKillswitch(settings, failing), settings.table)

    expect(table.rows).toHaveLength(1)
    expect(renderTableText(table)).toContain('tool')
  })

  it('renders probe output as text, never as markup', async () => {
    const { settings } = only([{ id: 'tool', kind: 'cli', target: 'tool' }])
    const html = renderTableHtml(buildTable(await runKillswitch(settings, failing), settings.table))

    expect(html).toContain('&lt;b&gt;not found&lt;/b&gt;')
    expect(html).not.toContain('<b>not found')
  })
})
