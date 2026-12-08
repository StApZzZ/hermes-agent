import { describe, expect, it } from 'vitest'

import { checkIntegrations, integrationsTable, summarizeIntegrations } from './integrations'
import type { Inventory } from './inventory'
import { parseInventory } from './inventory'

function inventory(extra: Partial<Inventory> = {}): Inventory {
  return { hermes: { version: '1.0' }, schema: 1, ...extra }
}

const find = (rows: ReturnType<typeof checkIntegrations>, item: string) => rows.find(row => row.item === item)

describe('integration check', () => {
  it('calls two running gateways on one bot token a conflict, and lists it first', () => {
    const side = (running: boolean) =>
      inventory({ gateway: { running }, platforms: { bot_token_fingerprints: { telegram: 'abc' }, connected: ['telegram'] } })

    const rows = checkIntegrations({ host: 'srv', local: side(true), remote: side(true) })

    expect(rows[0]).toMatchObject({ item: 'telegram bot token', status: 'conflict' })
    expect(summarizeIntegrations(rows)).toContain('1 conflict')

    const idle = checkIntegrations({ host: 'srv', local: side(false), remote: side(true) })

    expect(find(idle, 'telegram bot token')?.status).toBe('warn')
  })

  it('sees no token problem when each machine has its own bot', () => {
    const rows = checkIntegrations({
      host: 'srv',
      local: inventory({ gateway: { running: true }, platforms: { bot_token_fingerprints: { telegram: 'pc' } } }),
      remote: inventory({ gateway: { running: true }, platforms: { bot_token_fingerprints: { telegram: 'server' } } })
    })

    expect(find(rows, 'telegram bot token')).toBeUndefined()
  })

  it('flags a server provider whose CLI is not installed there, even with no Hermes on the PC', () => {
    const rows = checkIntegrations({
      host: 'srv',
      local: null,
      remote: inventory({
        model: { fallbacks: [{ provider: 'codex-cli' }], provider: 'claude-cli' },
        subscription_clis: { 'claude-cli': { command: 'claude', installed: false }, 'codex-cli': { command: 'codex', installed: true } }
      })
    })

    expect(find(rows, 'claude-cli')?.status).toBe('conflict')
    expect(find(rows, 'codex-cli')?.status).toBe('ok')
    expect(find(rows, 'version')).toMatchObject({ pc: 'not installed', status: 'info' })
  })

  it('warns about one MCP name pointing at two different servers and a job active on both sides', () => {
    const rows = checkIntegrations({
      host: 'srv',
      local: inventory({
        cron_jobs: [{ name: 'digest', state: 'scheduled' }, { name: 'pc-only', state: 'scheduled' }],
        mcp_servers: { docs: { target: 'localhost', transport: 'http' }, mine: { target: 'npx', transport: 'stdio' } }
      }),
      remote: inventory({
        cron_jobs: [{ name: 'digest', state: 'scheduled' }, { name: 'paused-one', state: 'paused' }],
        mcp_servers: { docs: { target: 'mcp.example.com', transport: 'http' } }
      })
    })

    expect(find(rows, 'docs')?.status).toBe('warn')
    expect(find(rows, 'mine')).toMatchObject({ server: '—', status: 'info' })
    expect(find(rows, 'digest')?.status).toBe('warn')
    expect(find(rows, 'pc-only')).toBeUndefined()
  })

  it('reports a section the server could not read instead of comparing it silently', () => {
    const rows = checkIntegrations({ host: 'srv', local: null, remote: inventory({ errors: { plugins: 'OSError: boom' } }) })

    expect(find(rows, 'plugins')).toMatchObject({ server: 'unknown', status: 'warn' })
    expect(integrationsTable(rows).rows.length).toBe(rows.length)
  })

  it('reports different Hermes versions', () => {
    const rows = checkIntegrations({ host: 'srv', local: inventory(), remote: inventory({ hermes: { version: '2.0' } }) })

    expect(find(rows, 'version')).toMatchObject({ pc: '1.0', server: '2.0', status: 'warn' })
  })
})

describe('inventory parsing', () => {
  it('reads the document past a shell banner and rejects an unknown schema', () => {
    expect(parseInventory('motd line\n{\n  "schema": 1,\n  "profiles": ["default"]\n}\n')?.profiles).toEqual(['default'])
    expect(parseInventory('{"schema": 99}')).toBeNull()
    expect(parseInventory('hermes: unknown command')).toBeNull()
  })
})
