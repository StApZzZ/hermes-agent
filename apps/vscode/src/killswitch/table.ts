import type { CheckResult, KillswitchSettings, TableColumn, Verdict } from './types'

const HEADERS: Record<TableColumn, string> = {
  check: 'Check',
  detail: 'Result',
  group: 'Group',
  hint: 'What to do',
  kind: 'Kind',
  latency: 'Time',
  severity: 'If it fails',
  status: '',
  target: 'Target'
}

const SEVERITY_LABEL = { block: 'blocks the client', info: 'note only', warn: 'warning' } as const

/** The row's verdict as the table shows it: a failed `info` check is a note, not an alarm. */
export type RowTone = 'block' | 'note' | 'ok' | 'skipped' | 'warn'

export function rowTone(result: CheckResult): RowTone {
  if (result.state === 'ok') {
    return 'ok'
  }

  if (result.state === 'skipped') {
    return 'skipped'
  }

  return result.spec.severity === 'info' ? 'note' : result.spec.severity
}

const TONE_MARK: Record<RowTone, string> = { block: '⛔', note: 'ℹ', ok: '✓', skipped: '–', warn: '⚠' }

const CELLS: Record<TableColumn, (result: CheckResult) => string> = {
  check: result => result.spec.title ?? result.spec.id,
  detail: result => result.detail,
  group: result => result.spec.group ?? '',
  // The hint is advice for a failure; on a passing row it is noise.
  hint: result => (result.state === 'fail' ? (result.spec.hint ?? '') : ''),
  kind: result => result.spec.kind,
  latency: result => (result.state === 'skipped' ? '' : `${result.latencyMs} ms`),
  severity: result => SEVERITY_LABEL[result.spec.severity],
  status: result => TONE_MARK[rowTone(result)],
  target: result => result.spec.target
}

export interface TableModel {
  headers: string[]
  rows: { cells: string[]; tone: RowTone }[]
}

const TONE_ORDER: Record<RowTone, number> = { block: 0, warn: 1, note: 2, ok: 3, skipped: 4 }

/** The table the settings ask for: chosen columns, chosen rows, the failures first. */
export function buildTable(verdict: Verdict, table: KillswitchSettings['table']): TableModel {
  const visible = table.rows === 'problems' ? verdict.failed : verdict.results

  const ordered = visible
    .map((result, index) => ({ index, result, tone: rowTone(result) }))
    .sort((a, b) => TONE_ORDER[a.tone] - TONE_ORDER[b.tone] || a.index - b.index)

  return {
    headers: table.columns.map(column => HEADERS[column]),
    rows: ordered.map(({ result, tone }) => ({ cells: table.columns.map(column => CELLS[column](result)), tone }))
  }
}

export function escapeHtml(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}

/** The `<table>` element alone; the webview wraps it in a page. Every cell is escaped text. */
export function renderTableHtml(model: TableModel): string {
  const head = model.headers.map(header => `<th>${escapeHtml(header)}</th>`).join('')

  const body = model.rows
    .map(row => `<tr class="tone-${row.tone}">${row.cells.map(cell => `<td>${escapeHtml(cell)}</td>`).join('')}</tr>`)
    .join('\n')

  return `<table class="killswitch"><thead><tr>${head}</tr></thead>\n<tbody>\n${body}\n</tbody></table>`
}

/** The same table as aligned plain text, for the output channel and the log. */
export function renderTableText(model: TableModel): string {
  const lines = [model.headers, ...model.rows.map(row => row.cells)]
  const widths = model.headers.map((_, column) => Math.max(...lines.map(line => [...line[column]].length)))
  const format = (cells: string[]) => cells.map((cell, column) => cell.padEnd(widths[column])).join('  ').trimEnd()

  return [format(model.headers), widths.map(width => '-'.repeat(Math.max(width, 1))).join('  '), ...model.rows.map(row => format(row.cells))].join('\n')
}
