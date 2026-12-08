import type { ExecResult } from '../remote/ssh'
import { shq, sshFailureText } from '../remote/ssh'

import type { ProbeOutcome } from './types'

const MARK = '@@hermes-check'

interface Pending {
  args: string[]
  command: string
  resolve: (outcome: ProbeOutcome) => void
  timeoutMs: number
}

/** The server-side script answering every queued check: one marked line per check. */
export function batchScript(checks: { args: string[]; command: string; timeoutMs: number }[]): string {
  return checks
    .map((check, index) => {
      const seconds = Math.max(1, Math.ceil(check.timeoutMs / 1000))
      const run = ['timeout', String(seconds), check.command, ...check.args].map(shq).join(' ')

      return (
        `if command -v ${shq(check.command)} >/dev/null 2>&1; then ` +
        `o=$(${run} 2>&1 </dev/null); rc=$?; ` +
        `printf '${MARK}\\t%s\\t%s\\t%s\\n' ${index} "$rc" "$(printf '%s' "$o" | head -n 1)"; ` +
        `else printf '${MARK}\\t%s\\t127\\t\\n' ${index}; fi`
      )
    })
    .join('\n')
}

export function parseBatchOutput(stdout: string, count: number): (null | ProbeOutcome)[] {
  const outcomes: (null | ProbeOutcome)[] = Array.from({ length: count }, () => null)

  for (const line of stdout.split(/\r?\n/)) {
    const [mark, index, code, ...rest] = line.split('\t')
    const position = Number(index)

    if (mark !== MARK || !Number.isInteger(position) || position < 0 || position >= count) {
      continue
    }

    const text = rest.join('\t').trim()
    const exit = Number(code)

    if (exit === 0) {
      outcomes[position] = { detail: text || 'ok', ok: true }
    } else if (exit === 127) {
      outcomes[position] = { detail: 'not found on the server PATH', ok: false }
    } else if (exit === 124) {
      outcomes[position] = { detail: 'timed out on the server', ok: false }
    } else {
      outcomes[position] = { detail: text ? `exit ${exit}: ${text}` : `exit ${exit}`, ok: false }
    }
  }

  return outcomes
}

/**
 * A `remoteCli` runner that answers every check queued in the same tick over ONE ssh connection.
 * The gate starts all its checks at once, and a hardened sshd drops connections that arrive in a
 * burst, so one connection per check would fail the checks it was meant to run.
 */
export function createBatchedRemoteCli(
  runScript: (script: string, timeoutMs: number) => Promise<ExecResult>
): (command: string, args: string[], timeoutMs: number) => Promise<ProbeOutcome> {
  let queue: Pending[] = []

  async function flush(): Promise<void> {
    const batch = queue
    queue = []

    // Connection setup rides on top of the slowest check's own budget.
    const budget = Math.max(...batch.map(item => item.timeoutMs)) + 15_000
    const result = await runScript(batchScript(batch), budget)
    const outcomes = parseBatchOutput(result.stdout, batch.length)
    const unreachable = `server unreachable: ${sshFailureText(result)}`

    batch.forEach((item, index) => item.resolve(outcomes[index] ?? { detail: unreachable, ok: false }))
  }

  return (command, args, timeoutMs) =>
    new Promise<ProbeOutcome>(resolve => {
      queue.push({ args, command, resolve, timeoutMs })

      if (queue.length === 1) {
        queueMicrotask(() => void flush())
      }
    })
}
