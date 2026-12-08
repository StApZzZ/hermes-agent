import { describe, expect, it } from 'vitest'

import { parseClientSettings } from './config'
import { runKillswitch } from './killswitch/run'
import type { ProbeRunners } from './killswitch/types'
import type { MirrorState } from './startup'
import { shouldOpenPage, statusPage } from './status-page'
import { renderPage } from './ui/page'

const up: ProbeRunners = {
  cli: async () => ({ detail: 'v1', ok: true }),
  http: async () => ({ detail: 'HTTP 200', status: 200 }),
  remoteCli: async () => ({ detail: 'v1', ok: true }),
  tcp: async () => ({ detail: 'open', ok: true })
}

const down: ProbeRunners = { ...up, http: async () => ({ detail: '<script>alert(1)</script>', status: null }) }

function settings(show: string) {
  return parseClientSettings({ killswitch: { table: { show } }, remote: { host: 'srv' } })
}

describe('status page', () => {
  it('opens by itself according to killswitch.table.show', async () => {
    const quiet = settings('onProblem')
    const passed = await runKillswitch(quiet.killswitch.settings, up)
    const failed = await runKillswitch(quiet.killswitch.settings, down)

    expect(shouldOpenPage(quiet, passed, null)).toBe(false)
    expect(shouldOpenPage(quiet, failed, null)).toBe(true)
    expect(shouldOpenPage(settings('always'), passed, null)).toBe(true)
    expect(shouldOpenPage(settings('never'), failed, null)).toBe(false)
  })

  it('opens for an integration conflict even when every check passed', async () => {
    const quiet = settings('onProblem')
    const passed = await runKillswitch(quiet.killswitch.settings, up)

    const mirror: MirrorState = {
      error: null,
      inventoryAt: null,
      local: null,
      remote: { schema: 1 },
      report: null,
      rows: [{ area: 'Messaging', item: 'telegram bot token', note: '', pc: '', server: '', status: 'conflict' }]
    }

    expect(shouldOpenPage(quiet, passed, mirror)).toBe(true)
    expect(statusPage(quiet, passed, mirror).tone).toBe('block')
  })

  it('renders with no script allowed and with probe output escaped', async () => {
    const config = settings('always')
    const html = renderPage(statusPage(config, await runKillswitch(config.killswitch.settings, down), null))

    expect(html).toContain("default-src 'none'")
    expect(html).not.toContain('<script')
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;')
  })
})
