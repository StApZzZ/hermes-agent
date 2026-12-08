import type { BlockAction, CheckKind, CheckSpec, KillswitchSettings, Severity, TableColumn, TableShow } from './types'

const KINDS: readonly CheckKind[] = ['cli', 'http', 'remote-cli', 'tcp']
const SEVERITIES: readonly Severity[] = ['block', 'info', 'warn']
const SHOW: readonly TableShow[] = ['always', 'never', 'onProblem']
const BLOCK_ACTIONS: readonly BlockAction[] = ['ask', 'disable', 'warnOnly']

export const ALL_COLUMNS: readonly TableColumn[] = [
  'status',
  'check',
  'group',
  'kind',
  'target',
  'severity',
  'latency',
  'detail',
  'hint'
]

export const DEFAULT_COLUMNS: readonly TableColumn[] = ['status', 'check', 'kind', 'target', 'severity', 'detail']

/**
 * The checks a fresh install runs. The server rows are skipped until a server is configured; the
 * API rows are warnings because which provider a user depends on is theirs to say (raise the one
 * they use to `block` in settings).
 */
export const DEFAULT_CHECKS: readonly CheckSpec[] = [
  {
    group: 'PC',
    hint: 'Install OpenSSH: the client reaches the server through it.',
    id: 'local-ssh',
    kind: 'cli',
    args: ['-V'],
    severity: 'block',
    target: 'ssh',
    title: 'ssh'
  },
  { group: 'PC', id: 'local-hermes', kind: 'cli', severity: 'info', target: 'hermes', title: 'hermes (this PC)' },
  {
    group: 'Server',
    hint: 'Check the SSH alias in hermesClient.remote.host and that Hermes is installed there.',
    id: 'remote-hermes',
    kind: 'remote-cli',
    severity: 'block',
    target: 'hermes',
    title: 'hermes (server)'
  },
  { group: 'Server', id: 'remote-claude', kind: 'remote-cli', severity: 'warn', target: 'claude', title: 'claude CLI' },
  { group: 'Server', id: 'remote-codex', kind: 'remote-cli', severity: 'warn', target: 'codex', title: 'codex CLI' },
  { group: 'Server', id: 'remote-gemini', kind: 'remote-cli', severity: 'info', target: 'gemini', title: 'gemini CLI' },
  {
    group: 'API',
    id: 'api-anthropic',
    kind: 'http',
    severity: 'warn',
    target: 'https://api.anthropic.com',
    title: 'Anthropic API'
  },
  { group: 'API', id: 'api-openai', kind: 'http', severity: 'warn', target: 'https://api.openai.com', title: 'OpenAI API' },
  {
    group: 'API',
    id: 'api-telegram',
    kind: 'http',
    severity: 'info',
    target: 'https://api.telegram.org',
    title: 'Telegram Bot API'
  }
]

export const DEFAULT_SETTINGS: KillswitchSettings = {
  checks: [...DEFAULT_CHECKS],
  enabled: true,
  onBlock: 'disable',
  runOnStartup: true,
  table: { columns: [...DEFAULT_COLUMNS], rows: 'all', show: 'onProblem' }
}

/** The raw shape of the `hermesClient.killswitch` settings object, as a user may have typed it. */
export interface RawKillswitchSettings {
  checks?: unknown
  disabledChecks?: unknown
  enabled?: unknown
  onBlock?: unknown
  runOnStartup?: unknown
  table?: unknown
  useDefaultChecks?: unknown
}

export interface ParsedSettings {
  settings: KillswitchSettings
  /** One line per entry that was dropped or corrected, for the table's footer. */
  problems: string[]
}

function oneOf<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return typeof value === 'string' && (allowed as readonly string[]).includes(value) ? (value as T) : fallback
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
}

function parseCheck(raw: unknown, index: number, problems: string[]): CheckSpec | null {
  if (typeof raw !== 'object' || raw === null) {
    problems.push(`checks[${index}]: not an object, ignored`)

    return null
  }

  const entry = raw as Record<string, unknown>
  const id = typeof entry.id === 'string' ? entry.id.trim() : ''
  const target = typeof entry.target === 'string' ? entry.target.trim() : ''

  if (!id || !target) {
    problems.push(`checks[${index}]: needs both "id" and "target", ignored`)

    return null
  }

  if (typeof entry.kind !== 'string' || !(KINDS as readonly string[]).includes(entry.kind)) {
    problems.push(`checks[${index}] (${id}): "kind" must be one of ${KINDS.join(', ')}, ignored`)

    return null
  }

  const spec: CheckSpec = {
    id,
    kind: entry.kind as CheckKind,
    severity: oneOf(entry.severity, SEVERITIES, 'warn'),
    target
  }

  if (typeof entry.title === 'string') {
    spec.title = entry.title
  }

  if (typeof entry.hint === 'string') {
    spec.hint = entry.hint
  }

  if (typeof entry.group === 'string') {
    spec.group = entry.group
  }

  if (Array.isArray(entry.args)) {
    spec.args = stringList(entry.args)
  }

  if (Array.isArray(entry.expectStatus)) {
    spec.expectStatus = entry.expectStatus.filter((status): status is number => Number.isInteger(status))
  }

  if (typeof entry.timeoutMs === 'number' && entry.timeoutMs > 0) {
    spec.timeoutMs = entry.timeoutMs
  }

  if (entry.enabled === false) {
    spec.enabled = false
  }

  return spec
}

function parseColumns(value: unknown, problems: string[]): TableColumn[] {
  if (!Array.isArray(value)) {
    return [...DEFAULT_COLUMNS]
  }

  const columns: TableColumn[] = []

  for (const item of value) {
    if (typeof item === 'string' && (ALL_COLUMNS as readonly string[]).includes(item)) {
      if (!columns.includes(item as TableColumn)) {
        columns.push(item as TableColumn)
      }
    } else {
      problems.push(`table.columns: unknown column ${JSON.stringify(item)}, ignored`)
    }
  }

  return columns.length > 0 ? columns : [...DEFAULT_COLUMNS]
}

/**
 * Turn the user's settings object into the settings the gate runs with. A user check replaces the
 * built-in check of the same id; `useDefaultChecks: false` starts from an empty list;
 * `disabledChecks` switches rows off by id without restating them. A malformed entry is dropped and
 * reported, never fatal: a typo in settings must not be what keeps the gate from running.
 */
export function parseKillswitchSettings(raw: RawKillswitchSettings | undefined): ParsedSettings {
  const problems: string[] = []
  const source = raw ?? {}
  const byId = new Map<string, CheckSpec>()

  if (source.useDefaultChecks !== false) {
    for (const check of DEFAULT_CHECKS) {
      byId.set(check.id, { ...check })
    }
  }

  if (Array.isArray(source.checks)) {
    source.checks.forEach((entry, index) => {
      const spec = parseCheck(entry, index, problems)

      if (spec) {
        byId.set(spec.id, spec)
      }
    })
  } else if (source.checks !== undefined) {
    problems.push('checks: must be a list, ignored')
  }

  for (const id of stringList(source.disabledChecks)) {
    const spec = byId.get(id)

    if (spec) {
      spec.enabled = false
    } else {
      problems.push(`disabledChecks: no check with id ${JSON.stringify(id)}`)
    }
  }

  const table = (typeof source.table === 'object' && source.table !== null ? source.table : {}) as Record<
    string,
    unknown
  >

  return {
    problems,
    settings: {
      checks: [...byId.values()],
      enabled: source.enabled !== false,
      onBlock: oneOf(source.onBlock, BLOCK_ACTIONS, DEFAULT_SETTINGS.onBlock),
      runOnStartup: source.runOnStartup !== false,
      table: {
        columns: parseColumns(table.columns, problems),
        rows: oneOf(table.rows, ['all', 'problems'] as const, 'all'),
        show: oneOf(table.show, SHOW, DEFAULT_SETTINGS.table.show)
      }
    }
  }
}
