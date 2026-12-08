/**
 * How the client reaches the server: the PC's own `ssh`, with the user's ssh config (aliases, keys,
 * jump hosts) doing the addressing. This module only builds command lines and reads results; the
 * process spawn is injected.
 */

export interface RemoteTarget {
  /** An ssh destination: a config alias (`hermes-dev`) or `user@host`. */
  host: string
  /** The Hermes executable on the server. */
  hermesCommand: string
  /** Extra arguments placed before the destination (`-p 2222`, `-J jump`). */
  sshArgs: string[]
  sshPath: string
  /** A named Hermes profile on the server; empty for the default profile. */
  profile: string
}

export interface ExecResult {
  /** Null when the process could not be started or was killed by the timeout. */
  code: null | number
  stderr: string
  stdout: string
}

export type Exec = (command: string, args: string[], options: { input?: string; timeoutMs: number }) => Promise<ExecResult>

/** Quote one word for a POSIX shell. */
export function shq(word: string): string {
  return /^[A-Za-z0-9_@%+=:,./-]+$/.test(word) ? word : `'${word.replace(/'/g, `'\\''`)}'`
}

/**
 * An ssh destination that starts with `-` would be read by ssh as an option (`-oProxyCommand=…`),
 * and one with whitespace is two arguments' worth of typo. Returns the reason, or null when fine.
 */
export function invalidHostReason(host: string): null | string {
  if (!host.trim()) {
    return 'no server configured (hermesClient.remote.host is empty)'
  }

  if (host.startsWith('-') || /\s/.test(host)) {
    return `"${host}" is not an ssh destination`
  }

  return null
}

/**
 * The argv for running `script` on the server. The script runs under `bash -lc`: a non-login ssh
 * shell has no `~/.local/bin` on PATH, which is where Hermes and the subscription CLIs live.
 * The options are the ones `hermes sync` and `hermes remote` use: BatchMode so a missing key fails
 * at once (nothing here can answer a prompt), a known host key required, and no agent or port
 * forwarding an ssh config entry may have switched on.
 */
export function sshArgv(target: RemoteTarget, script: string, connectTimeoutSec: number): string[] {
  return [
    '-T',
    ...target.sshArgs,
    '-o',
    `ConnectTimeout=${Math.max(1, Math.round(connectTimeoutSec))}`,
    '-o',
    'ServerAliveInterval=15',
    '-o',
    'ServerAliveCountMax=3',
    '-o',
    'ForwardAgent=no',
    '-o',
    'ClearAllForwardings=yes',
    '-o',
    'RemoteCommand=none',
    '-o',
    'BatchMode=yes',
    '-o',
    'StrictHostKeyChecking=yes',
    '-e',
    'none',
    '--',
    target.host,
    `bash -lc ${shq(script)}`
  ]
}

/** The server-side Hermes invocation for `args`, profile included. */
export function hermesInvocation(target: RemoteTarget, args: string[]): string {
  const profile = target.profile ? ['-p', target.profile] : []

  return [target.hermesCommand, ...profile, ...args].map(shq).join(' ')
}

const SSH_OWN_FAILURE = 255

/**
 * Run a script on the server. ssh exits 255 for its own failures (refused, closed, no route); a
 * hardened sshd drops a connection that arrives too soon after the last one, so that one case is
 * retried once after a pause. The script's own non-zero exit is returned as is.
 */
export async function runRemote(
  exec: Exec,
  target: RemoteTarget,
  script: string,
  options: { input?: string; retryDelayMs?: number; sleep?: (ms: number) => Promise<void>; timeoutMs: number }
): Promise<ExecResult> {
  const invalid = invalidHostReason(target.host)

  if (invalid) {
    return { code: null, stderr: invalid, stdout: '' }
  }

  const argv = sshArgv(target, script, Math.min(15, options.timeoutMs / 1000))
  const sleep = options.sleep ?? (ms => new Promise<void>(resolve => setTimeout(resolve, ms)))
  let result = await exec(target.sshPath, argv, { input: options.input, timeoutMs: options.timeoutMs })

  if (result.code === SSH_OWN_FAILURE && /Connection (closed|reset)/i.test(result.stderr)) {
    await sleep(options.retryDelayMs ?? 1500)
    result = await exec(target.sshPath, argv, { input: options.input, timeoutMs: options.timeoutMs })
  }

  return result
}

/** The last non-empty line of ssh's stderr: the one that says why. */
export function sshFailureText(result: ExecResult): string {
  if (result.code === null && !result.stderr.trim()) {
    return 'timed out or could not start ssh'
  }

  const lines = result.stderr.split(/\r?\n/).map(line => line.trim()).filter(Boolean)

  return lines.at(-1) ?? `exit ${result.code}`
}
