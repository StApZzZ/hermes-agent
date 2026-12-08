import { describe, expect, it } from 'vitest'

import { batchScript, createBatchedRemoteCli } from './remote-batch'

describe('batched server checks', () => {
  it('answers every check queued together over one connection', async () => {
    const scripts: string[] = []

    const remoteCli = createBatchedRemoteCli(async script => {
      scripts.push(script)

      return {
        code: 0,
        stderr: '',
        stdout: 'Welcome to the server\n@@hermes-check\t0\t0\tHermes 1.2\n@@hermes-check\t1\t127\t\n@@hermes-check\t2\t3\tboom\n'
      }
    })

    const outcomes = await Promise.all([
      remoteCli('hermes', ['--version'], 5000),
      remoteCli('codex', ['--version'], 5000),
      remoteCli('claude', ['--version'], 5000)
    ])

    expect(scripts).toHaveLength(1)
    expect(outcomes).toEqual([
      { detail: 'Hermes 1.2', ok: true },
      { detail: 'not found on the server PATH', ok: false },
      { detail: 'exit 3: boom', ok: false }
    ])
  })

  it('fails every check with the ssh error when the server does not answer', async () => {
    const remoteCli = createBatchedRemoteCli(async () => ({
      code: 255,
      stderr: 'ssh: connect to host example port 22: Connection timed out\n',
      stdout: ''
    }))

    const outcome = await remoteCli('hermes', ['--version'], 5000)

    expect(outcome.ok).toBe(false)
    expect(outcome.detail).toContain('Connection timed out')
  })

  it('quotes what it runs on the server', () => {
    const script = batchScript([{ args: ['--flag', "it's; rm -rf /"], command: 'tool', timeoutMs: 2500 }])

    expect(script).toContain(`'it'\\''s; rm -rf /'`)
    expect(script).toContain('timeout 3 tool --flag')
  })
})
