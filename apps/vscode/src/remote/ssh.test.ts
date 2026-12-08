import { describe, expect, it } from 'vitest'

import type { Exec, RemoteTarget } from './ssh'
import { hermesInvocation, invalidHostReason, runRemote, shq, sshArgv } from './ssh'

const target: RemoteTarget = { hermesCommand: 'hermes', host: 'hermes-dev', profile: '', sshArgs: [], sshPath: 'ssh' }

describe('ssh command lines', () => {
  it('quotes a word so the remote shell reads it back unchanged', () => {
    expect(shq('plain-word_1.2')).toBe('plain-word_1.2')
    expect(shq("it's $HOME")).toBe(`'it'\\''s $HOME'`)
  })

  it('refuses a destination ssh would read as an option', () => {
    expect(invalidHostReason('-oProxyCommand=calc')).not.toBeNull()
    expect(invalidHostReason('two words')).not.toBeNull()
    expect(invalidHostReason('')).not.toBeNull()
    expect(invalidHostReason('user@host.example')).toBeNull()
  })

  it('never lets ssh prompt, and ends options before the destination', () => {
    const argv = sshArgv({ ...target, sshArgs: ['-p', '2222'] }, 'hermes --version', 10)

    expect(argv).toContain('BatchMode=yes')
    expect(argv.slice(-3)).toEqual(['--', 'hermes-dev', 'bash -lc \'hermes --version\''])
    expect(argv.indexOf('-p')).toBeLessThan(argv.indexOf('--'))
  })

  it('addresses a named profile', () => {
    expect(hermesInvocation({ ...target, profile: 'work' }, ['inventory', '--json'])).toBe('hermes -p work inventory --json')
  })
})

describe('runRemote', () => {
  it('retries once when sshd drops the connection, and returns the second answer', async () => {
    const answers = [
      { code: 255, stderr: 'Connection closed by 203.0.113.7 port 22', stdout: '' },
      { code: 0, stderr: '', stdout: 'ok' }
    ]

    let calls = 0

    const exec: Exec = async () => answers[calls++]
    const result = await runRemote(exec, target, 'true', { sleep: async () => undefined, timeoutMs: 5000 })

    expect(calls).toBe(2)
    expect(result.stdout).toBe('ok')
  })

  it('does not retry a command that ran and failed', async () => {
    let calls = 0

    const exec: Exec = async () => {
      calls++

      return { code: 1, stderr: 'no such command', stdout: '' }
    }

    await runRemote(exec, target, 'false', { sleep: async () => undefined, timeoutMs: 5000 })

    expect(calls).toBe(1)
  })

  it('does not start ssh for an invalid destination', async () => {
    let calls = 0

    const exec: Exec = async () => {
      calls++

      return { code: 0, stderr: '', stdout: '' }
    }

    const result = await runRemote(exec, { ...target, host: '-oProxyCommand=x' }, 'true', { timeoutMs: 5000 })

    expect(calls).toBe(0)
    expect(result.code).toBeNull()
  })
})
