import { existsSync } from 'node:fs'
import { request as httpRequest } from 'node:http'
import { request as httpsRequest } from 'node:https'
import { connect } from 'node:net'

import { findOnPath } from '../node/exec'
import type { Exec, RemoteTarget } from '../remote/ssh'
import { invalidHostReason, runRemote } from '../remote/ssh'

import { createBatchedRemoteCli } from './remote-batch'
import type { ProbeOutcome, ProbeRunners } from './types'

function firstLine(text: string): string {
  return text.split(/\r?\n/).map(line => line.trim()).find(Boolean) ?? ''
}

function probeHttp(url: string, timeoutMs: number): Promise<{ detail: string; status: null | number }> {
  return new Promise(resolve => {
    let parsed: URL

    try {
      parsed = new URL(url)
    } catch {
      resolve({ detail: 'not a URL', status: null })

      return
    }

    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
      resolve({ detail: `unsupported scheme ${parsed.protocol}`, status: null })

      return
    }

    const send = parsed.protocol === 'https:' ? httpsRequest : httpRequest

    // HEAD and no credentials: the gate asks "does it answer", never anything about an account.
    const request = send(parsed, { method: 'HEAD', timeout: timeoutMs }, response => {
      response.resume()
      resolve({ detail: `HTTP ${response.statusCode}`, status: response.statusCode ?? null })
    })

    request.on('timeout', () => request.destroy(new Error(`no answer in ${Math.round(timeoutMs / 1000)} s`)))
    request.on('error', error => resolve({ detail: error.message || String(error), status: null }))
    request.end()
  })
}

function probeTcp(host: string, port: number, timeoutMs: number): Promise<ProbeOutcome> {
  return new Promise(resolve => {
    const socket = connect({ host, port })

    const finish = (outcome: ProbeOutcome) => {
      socket.destroy()
      resolve(outcome)
    }

    socket.setTimeout(timeoutMs, () => finish({ detail: `no answer in ${Math.round(timeoutMs / 1000)} s`, ok: false }))
    socket.once('connect', () => finish({ detail: 'port open', ok: true }))
    socket.once('error', error => finish({ detail: error.message, ok: false }))
  })
}

/** The real probes: this PC's network and PATH, and the server over ssh when one is configured. */
export function createNodeRunners(exec: Exec, remote: null | RemoteTarget): ProbeRunners {
  const reachable = remote && invalidHostReason(remote.host) === null ? remote : null

  return {
    async cli(command, args, timeoutMs) {
      const resolved = findOnPath(command, process.env, process.platform === 'win32', existsSync)

      if (!resolved) {
        return { detail: 'not found on PATH', ok: false }
      }

      const result = await exec(resolved, args, { timeoutMs })
      const said = firstLine(result.stdout) || firstLine(result.stderr)

      return result.code === 0
        ? { detail: said || 'ok', ok: true }
        : { detail: said || (result.code === null ? 'did not finish' : `exit ${result.code}`), ok: false }
    },
    http: probeHttp,
    remoteCli: reachable
      ? createBatchedRemoteCli((script, timeoutMs) => runRemote(exec, reachable, script, { timeoutMs }))
      : null,
    tcp: probeTcp
  }
}
