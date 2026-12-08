import { describe, expect, it } from 'vitest'

import { hostFolder, parseClientSettings } from './config'

const target = (settings: ReturnType<typeof parseClientSettings>, id: string) =>
  settings.killswitch.settings.checks.find(check => check.id === id)?.target

describe('client settings', () => {
  it('points the built-in checks at the commands the client is configured to run', () => {
    const settings = parseClientSettings({
      local: { hermesCommand: '/opt/pc/hermes' },
      remote: { hermesCommand: '/srv/bin/hermes', host: 'srv', sshPath: 'C:\\OpenSSH\\ssh.exe' }
    })

    expect(target(settings, 'remote-hermes')).toBe('/srv/bin/hermes')
    expect(target(settings, 'local-hermes')).toBe('/opt/pc/hermes')
    expect(target(settings, 'local-ssh')).toBe('C:\\OpenSSH\\ssh.exe')
    expect(target(settings, 'remote-claude')).toBe('claude')
  })

  it('keeps the target of a built-in check the user redefined', () => {
    const settings = parseClientSettings({
      killswitch: { checks: [{ id: 'remote-hermes', kind: 'remote-cli', target: 'hermes-nightly' }] },
      remote: { hermesCommand: '/srv/bin/hermes', host: 'srv' }
    })

    expect(target(settings, 'remote-hermes')).toBe('hermes-nightly')
  })

  it('gives each server its own mirror folder name', () => {
    expect(hostFolder('hermes@10.0.0.5')).toBe('hermes_10.0.0.5')
    expect(hostFolder('hermes-dev')).toBe('hermes-dev')
  })
})
