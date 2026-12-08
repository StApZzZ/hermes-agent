/**
 * The local mirror of the server's Hermes home: a read-only copy, kept on this PC, of everything
 * the server has set up, so the client can show it (and work from it) when the server is away.
 *
 * Two things are mirrored. The FILES come over the endpoint `hermes sync` already speaks
 * (`hermes sync agent`: config.yaml, SOUL.md, memory, skills, spaces; never .env, auth, sessions
 * or logs, by the server's own allowlist). The INVENTORY (`hermes inventory --json`) is the list of
 * what is installed and switched on. Only what changed since the last run is fetched.
 */

import { mkdir, readFile, rename, rm, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'

export const SYNC_PROTOCOL = 1
export const REPLY_MARKER = 'HERMES-SYNC-REPLY '
const MANIFEST_SCHEMA = 1
const READ_BATCH = 40

export interface RemoteFile {
  hash: string
  mtime?: number
}

export interface MirrorManifest {
  fetchedAt: string
  files: Record<string, RemoteFile>
  host: string
  schema: number
}

export interface MirrorReport {
  added: string[]
  fetchedAt: string
  /** Paths the server listed that are not safe to write under the mirror folder; never written. */
  refused: string[]
  removed: string[]
  total: number
  unchanged: number
  updated: string[]
}

export class MirrorError extends Error {}

/** One request to the server's sync agent; resolves with the reply object or throws MirrorError. */
export type SyncCall = (request: Record<string, unknown>) => Promise<Record<string, unknown>>

/** The agent's reply out of ssh's stdout: the marked line (a login shell may print banners first). */
export function parseSyncReply(stdout: string, failure: string): Record<string, unknown> {
  const line = stdout
    .split(/\r?\n/)
    .reverse()
    .find(candidate => candidate.startsWith(REPLY_MARKER))

  if (!line) {
    throw new MirrorError(
      `no reply from \`hermes sync agent\`${failure ? ` (${failure})` : ''}. ` +
        'The server needs prompt-free SSH access and a Hermes that has `hermes sync`.'
    )
  }

  let reply: unknown

  try {
    reply = JSON.parse(line.slice(REPLY_MARKER.length))
  } catch {
    throw new MirrorError('the sync agent sent a reply that is not JSON')
  }

  if (typeof reply !== 'object' || reply === null || (reply as { ok?: unknown }).ok !== true) {
    throw new MirrorError(`the server refused: ${String((reply as { error?: unknown } | null)?.error ?? 'unknown error')}`)
  }

  return reply as Record<string, unknown>
}

/**
 * A server-supplied path is written under the mirror folder only when it cannot leave it: relative,
 * forward slashes, no `..`, no drive or stream colon, no NUL. The server is the user's own, but a
 * path is still data from the network and this is where it would turn into a write.
 */
export function isSafeRelativePath(rel: string): boolean {
  if (!rel || rel.length > 1024 || rel.startsWith('/') || /[\\:\0]/.test(rel)) {
    return false
  }

  return rel.split('/').every(part => part !== '' && part !== '.' && part !== '..')
}

export async function readManifest(dir: string): Promise<MirrorManifest | null> {
  try {
    const manifest = JSON.parse(await readFile(join(dir, 'manifest.json'), 'utf8')) as MirrorManifest

    return manifest.schema === MANIFEST_SCHEMA && typeof manifest.files === 'object' ? manifest : null
  } catch {
    return null
  }
}

async function writeAtomic(path: string, data: Buffer | string): Promise<void> {
  await mkdir(dirname(path), { recursive: true })
  await writeFile(`${path}.part`, data)
  await rename(`${path}.part`, path)
}

function remoteFiles(reply: Record<string, unknown>): Record<string, RemoteFile> {
  const files = reply.files

  if (typeof files !== 'object' || files === null) {
    throw new MirrorError('the sync agent sent no file list')
  }

  const listed: Record<string, RemoteFile> = {}

  for (const [rel, meta] of Object.entries(files as Record<string, unknown>)) {
    const hash = (meta as { hash?: unknown } | null)?.hash

    if (typeof hash === 'string') {
      listed[rel] = { hash, mtime: Number((meta as { mtime?: unknown }).mtime) || undefined }
    }
  }

  return listed
}

/**
 * Bring the mirror in `dir` up to date with the server. Files live under `dir/files/`, the list of
 * what was mirrored in `dir/manifest.json`, written last: a run that dies midway leaves the old
 * manifest, and the next run fetches again whatever the manifest does not vouch for.
 */
export async function refreshMirror(options: {
  call: SyncCall
  dir: string
  host: string
  now?: () => Date
  profiles?: string[]
}): Promise<MirrorReport> {
  const { call, dir, host } = options
  const hello = await call({ op: 'hello' })

  if (hello.protocol !== SYNC_PROTOCOL) {
    throw new MirrorError(
      `the server speaks sync protocol ${String(hello.protocol)}, this client ${SYNC_PROTOCOL}: update the older side`
    )
  }

  const listed = remoteFiles(await call({ op: 'scan', profiles: options.profiles ?? [] }))
  const previous = (await readManifest(dir))?.files ?? {}
  const report: MirrorReport = { added: [], fetchedAt: '', refused: [], removed: [], total: 0, unchanged: 0, updated: [] }
  const wanted: string[] = []
  const kept: Record<string, RemoteFile> = {}

  for (const [rel, meta] of Object.entries(listed)) {
    if (!isSafeRelativePath(rel)) {
      report.refused.push(rel)
    } else if (previous[rel]?.hash === meta.hash) {
      kept[rel] = meta
      report.unchanged += 1
    } else {
      wanted.push(rel)
    }
  }

  for (let start = 0; start < wanted.length; start += READ_BATCH) {
    const batch = wanted.slice(start, start + READ_BATCH)
    const contents = (await call({ op: 'read', paths: batch })).files as Record<string, null | string> | undefined

    for (const rel of batch) {
      const encoded = contents?.[rel]

      // Null: the file went away between the scan and the read. The copy already here stays
      // vouched for, so the next run (which will not see the file listed) removes it.
      if (typeof encoded !== 'string') {
        if (rel in previous) {
          kept[rel] = previous[rel]
        }

        continue
      }

      await writeAtomic(join(dir, 'files', ...rel.split('/')), Buffer.from(encoded, 'base64'))
      kept[rel] = listed[rel]
      ;(rel in previous ? report.updated : report.added).push(rel)
    }
  }

  for (const rel of Object.keys(previous)) {
    if (!(rel in listed) && isSafeRelativePath(rel)) {
      await rm(join(dir, 'files', ...rel.split('/')), { force: true })
      report.removed.push(rel)
    }
  }

  report.fetchedAt = (options.now?.() ?? new Date()).toISOString()
  report.total = Object.keys(kept).length

  const manifest: MirrorManifest = { fetchedAt: report.fetchedAt, files: kept, host, schema: MANIFEST_SCHEMA }

  await writeAtomic(join(dir, 'manifest.json'), JSON.stringify(manifest, null, 2))

  return report
}

export function summarizeMirror(report: MirrorReport): string {
  const changed = report.added.length + report.updated.length + report.removed.length

  return changed === 0
    ? `Mirror is current: ${report.total} files`
    : `Mirror updated: ${report.total} files (+${report.added.length} new, ${report.updated.length} changed, ${report.removed.length} removed)`
}
