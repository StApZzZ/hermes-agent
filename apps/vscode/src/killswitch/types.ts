/**
 * The killswitch: a startup gate that probes the APIs and CLIs this client depends on and decides
 * whether the client may start. Everything here is data; the probes themselves are injected
 * (`ProbeRunners`), so the same core runs in the extension host and in tests.
 */

/** Where a check looks: an HTTP(S) endpoint, a TCP port, a CLI on this PC, or a CLI on the server. */
export type CheckKind = 'cli' | 'http' | 'remote-cli' | 'tcp'

/**
 * What a failed check means: `block` stops the client (the kill), `warn` is shown but lets it
 * start, `info` is shown only as a row.
 */
export type Severity = 'block' | 'info' | 'warn'

export interface CheckSpec {
  /** Stable key; a user entry with the same id replaces the built-in one. */
  id: string
  kind: CheckKind
  /** URL for `http`, `host:port` for `tcp`, the executable name for `cli` and `remote-cli`. */
  target: string
  severity: Severity
  /** Row label; defaults to the id. */
  title?: string
  /** Arguments for `cli` and `remote-cli`; defaults to `--version`. */
  args?: string[]
  /** `http` only: the statuses that count as available. Default: any HTTP answer at all. */
  expectStatus?: number[]
  /** Shown in the table when the check fails: what to do about it. */
  hint?: string
  /** Free-form group label, the table's default sort key ("API", "CLI", "Server"). */
  group?: string
  timeoutMs?: number
  enabled?: boolean
}

export type CheckState = 'fail' | 'ok' | 'skipped'

export interface ProbeOutcome {
  ok: boolean
  /** One line: the version a CLI printed, the HTTP status, or the error. */
  detail: string
}

export interface CheckResult {
  spec: CheckSpec
  state: CheckState
  detail: string
  latencyMs: number
}

export interface Verdict {
  /** True when at least one `block` check failed: the client must not start. */
  blocked: boolean
  failed: CheckResult[]
  results: CheckResult[]
  startedAt: string
}

/** The side effects a check needs. Each resolves (never rejects) within the given timeout. */
export interface ProbeRunners {
  cli(command: string, args: string[], timeoutMs: number): Promise<ProbeOutcome>
  http(url: string, timeoutMs: number): Promise<{ detail: string; status: null | number }>
  /** Null when no server is configured: `remote-cli` checks are then skipped, not failed. */
  remoteCli: ((command: string, args: string[], timeoutMs: number) => Promise<ProbeOutcome>) | null
  tcp(host: string, port: number, timeoutMs: number): Promise<ProbeOutcome>
}

export type TableColumn = 'check' | 'detail' | 'group' | 'hint' | 'kind' | 'latency' | 'severity' | 'status' | 'target'

/** When the table opens after the startup run. */
export type TableShow = 'always' | 'never' | 'onProblem'

/**
 * What a blocked verdict does: `disable` refuses chat and sync until a re-run passes, `ask` offers
 * a one-session override, `warnOnly` never blocks.
 */
export type BlockAction = 'ask' | 'disable' | 'warnOnly'

export interface KillswitchSettings {
  enabled: boolean
  runOnStartup: boolean
  checks: CheckSpec[]
  onBlock: BlockAction
  table: {
    columns: TableColumn[]
    /** `all` lists every row; `problems` only the rows that failed. */
    rows: 'all' | 'problems'
    show: TableShow
  }
}
