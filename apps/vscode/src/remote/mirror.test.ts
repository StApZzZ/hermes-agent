import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import type { SyncCall } from './mirror'
import { isSafeRelativePath, MirrorError, parseSyncReply, readManifest, refreshMirror } from './mirror'

/** A server holding `files`; records the ops it was asked for. */
function server(files: Record<string, string>, protocol = 1) {
  const ops: string[] = []
  const read: string[] = []

  const call: SyncCall = async request => {
    ops.push(String(request.op))

    if (request.op === 'hello') {
      return { ok: true, protocol }
    }

    if (request.op === 'scan') {
      return {
        files: Object.fromEntries(Object.entries(files).map(([rel, text]) => [rel, { hash: `h:${text}`, mtime: 1 }])),
        ok: true
      }
    }

    const paths = request.paths as string[]

    read.push(...paths)

    return {
      files: Object.fromEntries(paths.map(rel => [rel, rel in files ? Buffer.from(files[rel]).toString('base64') : null])),
      ok: true
    }
  }

  return { call, files, ops, read }
}

describe('server mirror', () => {
  let dir: string

  beforeEach(async () => {
    dir = await mkdtemp(join(tmpdir(), 'hermes-mirror-'))
  })

  afterEach(async () => {
    await rm(dir, { force: true, recursive: true })
  })

  const cached = (rel: string) => readFile(join(dir, 'files', ...rel.split('/')), 'utf8')

  it('copies what the server lists, then fetches only what changed', async () => {
    const remote = server({ 'config.yaml': 'model: a\n', 'skills/demo/SKILL.md': '# demo\n' })
    const first = await refreshMirror({ call: remote.call, dir, host: 'srv' })

    expect(first.added.sort()).toEqual(['config.yaml', 'skills/demo/SKILL.md'])
    expect(await cached('skills/demo/SKILL.md')).toBe('# demo\n')

    remote.read.length = 0
    remote.files['config.yaml'] = 'model: b\n'

    const second = await refreshMirror({ call: remote.call, dir, host: 'srv' })

    expect(remote.read).toEqual(['config.yaml'])
    expect(second).toMatchObject({ added: [], unchanged: 1, updated: ['config.yaml'] })
    expect(await cached('config.yaml')).toBe('model: b\n')
  })

  it('removes a file the server no longer has', async () => {
    const remote = server({ 'SOUL.md': 'soul', 'memories/MEMORY.md': 'notes' })

    await refreshMirror({ call: remote.call, dir, host: 'srv' })
    delete remote.files['memories/MEMORY.md']

    const report = await refreshMirror({ call: remote.call, dir, host: 'srv' })

    expect(report.removed).toEqual(['memories/MEMORY.md'])
    await expect(cached('memories/MEMORY.md')).rejects.toThrow()
    expect(Object.keys((await readManifest(dir))?.files ?? {})).toEqual(['SOUL.md'])
  })

  it('never writes a path that would leave the mirror folder', async () => {
    const remote = server({ '../escape.txt': 'x', '/etc/passwd': 'x', 'C:evil': 'x', 'ok.md': 'fine' })
    const report = await refreshMirror({ call: remote.call, dir, host: 'srv' })

    expect(report.refused.sort()).toEqual(['../escape.txt', '/etc/passwd', 'C:evil'])
    expect(remote.read).toEqual(['ok.md'])
    expect(report.total).toBe(1)
  })

  it('refuses a server that speaks another sync protocol, before reading anything', async () => {
    const remote = server({ 'config.yaml': 'x' }, 2)

    await expect(refreshMirror({ call: remote.call, dir, host: 'srv' })).rejects.toThrow(MirrorError)
    expect(remote.ops).toEqual(['hello'])
  })
})

describe('sync agent replies', () => {
  it('reads the marked line past a login banner', () => {
    const reply = parseSyncReply('Last login: yesterday\nHERMES-SYNC-REPLY {"ok": true, "protocol": 1}\n', '')

    expect(reply.protocol).toBe(1)
  })

  it('reports the server error and the missing reply', () => {
    expect(() => parseSyncReply('HERMES-SYNC-REPLY {"ok": false, "error": "path outside the sync scope"}\n', '')).toThrow(
      /outside the sync scope/
    )
    expect(() => parseSyncReply('command not found\n', 'exit 127')).toThrow(/no reply/)
  })

  it('accepts nested relative paths only', () => {
    expect(isSafeRelativePath('skills/a/SKILL.md')).toBe(true)
    expect(isSafeRelativePath('a//b')).toBe(false)
    expect(isSafeRelativePath('a\\b')).toBe(false)
    expect(isSafeRelativePath('a/./b')).toBe(false)
  })
})
