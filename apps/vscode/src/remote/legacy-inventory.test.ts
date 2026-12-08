import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'

import { describe, expect, it } from 'vitest'

import { nodeHomeReader } from '../node/home-reader'

import { checkIntegrations } from './integrations'
import { fingerprintEnv, legacyInventory, legacyScript, localLegacyOutputs, splitLegacyOutput, tokenFingerprint } from './legacy-inventory'

const TOKEN = '123456:AAH-bot-token'

const OLD_SERVER = [
  'Last login: Mon Dec  7',
  '',
  '@@hermes-inv\tversion',
  'Hermes Agent vgit.e697f28 (2026.9.24) · fork 2026.12.03 · upstream e697f285',
  'Install directory: /home/hermes/repos/hermes-agent',
  '',
  '@@hermes-inv\tmodel',
  '{"provider": "claude-cli", "default": "default"}',
  '',
  '@@hermes-inv\tmcp_servers',
  '{"docs": {"url": "https://mcp.example.com/sse", "headers": {"Authorization": "Bear...cret"}}, "loc": {"command": "/usr/bin/npx", "args": ["--token", "x"]}}',
  '',
  '@@hermes-inv\tmemory',
  '',
  '@@hermes-inv\tsync',
  '{"hosts": [], "profiles": []}',
  '',
  '@@hermes-inv\tplugins',
  '[{"name": "secondbrain", "status": "enabled", "version": "1.2.0", "source": "user"}]',
  '',
  '@@hermes-inv\tgateway',
  '✓ Gateway is running (PID: 812)',
  '',
  '@@hermes-inv\thome',
  '/home/hermes/.hermes/config.yaml',
  '',
  '@@hermes-inv\tclis',
  'claude',
  'gemini',
  '',
  '@@hermes-inv\tskills',
  'media/image-recognition',
  'note-taking/secondbrain-notes',
  '',
  '@@hermes-inv\tcron_jobs',
  '{"jobs": [{"id": "a1", "name": "digest", "enabled": true, "state": "paused", "prompt": "secret plans"},',
  ' {"id": "b2", "name": "old", "enabled": false}]}',
  '',
  '@@hermes-inv\tbot_tokens',
  `TELEGRAM_BOT_TOKEN\t${tokenFingerprint(TOKEN)}`,
  ''
].join('\n')

describe('inventory of a Hermes without `hermes inventory`', () => {
  it('is built from the older commands and the home, with nothing left unknown', () => {
    const inventory = legacyInventory(splitLegacyOutput(OLD_SERVER))

    expect(inventory).toMatchObject({
      cron_jobs: [
        { name: 'digest', state: 'scheduled' },
        { name: 'old', state: 'paused' }
      ],
      gateway: { running: true },
      hermes: { version: 'git.e697f28' },
      mcp_servers: { docs: { target: 'mcp.example.com', transport: 'http' }, loc: { target: 'npx', transport: 'stdio' } },
      memory: { provider: 'built-in' },
      model: { default: 'default', provider: 'claude-cli' },
      platforms: { bot_token_fingerprints: { telegram: tokenFingerprint(TOKEN) } },
      plugins: [{ name: 'secondbrain' }],
      skills: [{ category: 'media', name: 'image-recognition' }, { name: 'secondbrain-notes' }],
      subscription_clis: { 'claude-cli': { installed: true }, 'codex-cli': { installed: false } }
    })
    expect(inventory?.errors).toEqual({})
    // What the sources carried beyond names stays out: masked headers, job prompts.
    expect(JSON.stringify(inventory)).not.toMatch(/Bear|secret plans/)
  })

  it('finds the shared bot token and the job active on both sides against a PC of the same vintage', () => {
    const remote = legacyInventory(splitLegacyOutput(OLD_SERVER))!
    const local = legacyInventory(splitLegacyOutput(OLD_SERVER.replace('note-taking/secondbrain-notes', 'custom/pc-only')))!
    const rows = checkIntegrations({ host: 'srv', local, remote })
    const row = (item: string) => rows.find(candidate => candidate.item === item)

    expect(rows[0]).toMatchObject({ item: 'telegram bot token', status: 'conflict' })
    expect(row('digest')?.status).toBe('warn')
    expect(row('old')).toBeUndefined()
    expect(row('installed set')).toMatchObject({ pc: 'only here: pc-only', server: 'only there: secondbrain-notes' })
    expect(rows.some(candidate => candidate.area === 'Inventory')).toBe(false)
  })

  it('says "not compared" for what depends on a home it could not locate', () => {
    const outputs = splitLegacyOutput(OLD_SERVER)

    delete outputs.home

    const inventory = legacyInventory(outputs)!

    expect(Object.keys(inventory.errors ?? {}).sort()).toEqual(['cron_jobs', 'platforms', 'skills'])
    expect(inventory.skills).toBeUndefined()

    const rows = checkIntegrations({ host: 'srv', local: { schema: 1, skills: [{ name: 'x' }] }, remote: inventory })

    expect(rows.find(row => row.area === 'Inventory')).toMatchObject({ server: 'unknown', status: 'warn' })
    expect(rows.find(row => row.item === 'installed set')).toBeUndefined()
  })

  it('gives nothing when there is no Hermes to answer', () => {
    expect(legacyInventory(splitLegacyOutput('bash: hermes: command not found\n'))).toBeNull()
  })

  it('addresses the configured Hermes and profile on the server', () => {
    const script = legacyScript({ hermesCommand: '/opt/hermes', host: 'srv', profile: 'work', sshArgs: [], sshPath: 'ssh' })

    expect(script).toContain('/opt/hermes -p work config get model --json')
    expect(script).toContain('/opt/hermes -p work config env-path')
  })
})

describe('a PC install read directly', () => {
  it('reads skills, jobs and the token fingerprint from the home the install names', async () => {
    const home = mkdtempSync(join(tmpdir(), 'hermes-pc-home-'))

    try {
      mkdirSync(join(home, 'skills', 'custom', 'mine'), { recursive: true })
      mkdirSync(join(home, 'skills', '.archive', 'gone'), { recursive: true })
      mkdirSync(join(home, 'cron'))
      writeFileSync(join(home, 'skills', 'custom', 'mine', 'SKILL.md'), '# mine')
      writeFileSync(join(home, 'skills', '.archive', 'gone', 'SKILL.md'), '# archived')
      writeFileSync(join(home, 'cron', 'jobs.json'), String.fromCharCode(0xfeff) + '{"jobs": [{"name": "digest"}]}')
      writeFileSync(join(home, '.env'), `OPENAI_API_KEY=sk-x\nexport TELEGRAM_BOT_TOKEN="${TOKEN}"\n`)

      const answers: Record<string, string> = {
        '--version': 'Hermes Agent v1.2.3 (2026.9.24)\n',
        'config env-path': `${join(home, '.env')}\n`,
        'config path': `${join(home, 'config.yaml')}\n`,
        'gateway status': '✗ Gateway is not running\n'
      }

      const outputs = await localLegacyOutputs(async args => answers[args.join(' ')] ?? '', name => name === 'codex', nodeHomeReader, dirname)
      const inventory = legacyInventory(outputs)

      expect(inventory).toMatchObject({
        cron_jobs: [{ name: 'digest', state: 'scheduled' }],
        gateway: { running: false },
        hermes: { version: '1.2.3' },
        platforms: { bot_token_fingerprints: { telegram: tokenFingerprint(TOKEN) } },
        skills: [{ category: 'custom', name: 'mine' }],
        subscription_clis: { 'codex-cli': { installed: true } }
      })
      expect(JSON.stringify(inventory)).not.toContain(TOKEN)
    } finally {
      rmSync(home, { force: true, recursive: true })
    }
  })

  it('fingerprints the token whichever way the line is written, and nothing else', () => {
    const print = `TELEGRAM_BOT_TOKEN\t${tokenFingerprint(TOKEN)}`

    expect(fingerprintEnv(`TELEGRAM_BOT_TOKEN=${TOKEN}\n`)).toBe(print)
    expect(fingerprintEnv(`export TELEGRAM_BOT_TOKEN='${TOKEN}'\r\n`)).toBe(print)
    expect(fingerprintEnv('OPENAI_API_KEY=sk-x\nTELEGRAM_BOT_TOKEN=\n')).toBe('')
  })
})
