import type { CheckResult, CheckSpec, CheckState, KillswitchSettings, ProbeRunners, Verdict } from './types'

const DEFAULT_TIMEOUT_MS = 8_000

interface Probed {
  detail: string
  state: CheckState
}

function splitHostPort(target: string): { host: string; port: number } | null {
  const at = target.lastIndexOf(':')
  const port = Number(target.slice(at + 1))

  if (at <= 0 || !Number.isInteger(port) || port < 1 || port > 65_535) {
    return null
  }

  return { host: target.slice(0, at).replace(/^\[|\]$/g, ''), port }
}

async function probeHttp(spec: CheckSpec, runners: ProbeRunners, timeoutMs: number): Promise<Probed> {
  const { detail, status } = await runners.http(spec.target, timeoutMs)

  if (status === null) {
    return { detail, state: 'fail' }
  }

  // Without expectStatus any answer counts: a bare API root answering 401 or 404 is still an API
  // that is reachable, which is the question this gate asks.
  const accepted = spec.expectStatus?.length ? spec.expectStatus.includes(status) : true

  return { detail: accepted ? `HTTP ${status}` : `HTTP ${status} (expected ${spec.expectStatus?.join('/')})`, state: accepted ? 'ok' : 'fail' }
}

async function probeTcp(spec: CheckSpec, runners: ProbeRunners, timeoutMs: number): Promise<Probed> {
  const address = splitHostPort(spec.target)

  if (!address) {
    return { detail: 'target must be host:port', state: 'fail' }
  }

  const outcome = await runners.tcp(address.host, address.port, timeoutMs)

  return { detail: outcome.detail, state: outcome.ok ? 'ok' : 'fail' }
}

async function probeCli(spec: CheckSpec, runners: ProbeRunners, timeoutMs: number): Promise<Probed> {
  const outcome = await runners.cli(spec.target, spec.args ?? ['--version'], timeoutMs)

  return { detail: outcome.detail, state: outcome.ok ? 'ok' : 'fail' }
}

async function probeRemoteCli(spec: CheckSpec, runners: ProbeRunners, timeoutMs: number): Promise<Probed> {
  if (!runners.remoteCli) {
    return { detail: 'no server configured', state: 'skipped' }
  }

  const outcome = await runners.remoteCli(spec.target, spec.args ?? ['--version'], timeoutMs)

  return { detail: outcome.detail, state: outcome.ok ? 'ok' : 'fail' }
}

const PROBES: Record<CheckSpec['kind'], (spec: CheckSpec, runners: ProbeRunners, timeoutMs: number) => Promise<Probed>> =
  {
    cli: probeCli,
    http: probeHttp,
    'remote-cli': probeRemoteCli,
    tcp: probeTcp
  }

export async function runCheck(spec: CheckSpec, runners: ProbeRunners, now: () => number = Date.now): Promise<CheckResult> {
  if (spec.enabled === false) {
    return { detail: 'disabled in settings', latencyMs: 0, spec, state: 'skipped' }
  }

  const started = now()
  let probed: Probed

  try {
    probed = await PROBES[spec.kind](spec, runners, spec.timeoutMs ?? DEFAULT_TIMEOUT_MS)
  } catch (error) {
    // A runner is meant to resolve; one that throws anyway is a failed check, not a crashed gate.
    probed = { detail: error instanceof Error ? error.message : String(error), state: 'fail' }
  }

  return { detail: probed.detail, latencyMs: Math.max(0, now() - started), spec, state: probed.state }
}

/** Run every check concurrently and decide: blocked when a `block` check failed. */
export async function runKillswitch(
  settings: KillswitchSettings,
  runners: ProbeRunners,
  now: () => number = Date.now
): Promise<Verdict> {
  const startedAt = new Date(now()).toISOString()
  const results = await Promise.all(settings.checks.map(spec => runCheck(spec, runners, now)))
  const failed = results.filter(result => result.state === 'fail')

  return {
    blocked: settings.onBlock !== 'warnOnly' && failed.some(result => result.spec.severity === 'block'),
    failed,
    results,
    startedAt
  }
}

/** One line for the status bar and the notification. */
export function summarizeVerdict(verdict: Verdict): string {
  const total = verdict.results.filter(result => result.state !== 'skipped').length

  if (verdict.failed.length === 0) {
    return `Killswitch: all ${total} checks passed`
  }

  const blocking = verdict.failed.filter(result => result.spec.severity === 'block').length
  const names = verdict.failed.map(result => result.spec.title ?? result.spec.id).join(', ')

  return verdict.blocked
    ? `Killswitch: blocked by ${blocking} of ${total} checks (${names})`
    : `Killswitch: ${verdict.failed.length} of ${total} checks failed (${names})`
}
