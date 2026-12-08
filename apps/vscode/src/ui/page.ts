import type { TableModel } from '../killswitch/table'
import { escapeHtml, renderTableHtml } from '../killswitch/table'

export interface PageSection {
  heading: string
  /** Shown instead of the table when there are no rows. */
  empty?: string
  note?: string
  table: TableModel
}

export interface Page {
  /** Lines under the tables: dropped settings entries, the time of the run. */
  footer: string[]
  sections: PageSection[]
  /** The one-line verdict; `tone` colours it. */
  summary: string
  title: string
  tone: 'block' | 'ok' | 'warn'
}

const STYLE = `
  body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); padding: 12px 20px; }
  h1 { font-size: 1.3em; margin: 0 0 6px; }
  h2 { font-size: 1.05em; margin: 22px 0 6px; }
  .summary { padding: 8px 12px; border-left: 4px solid; margin: 10px 0 4px; }
  .summary.ok { border-color: var(--vscode-testing-iconPassed, #3fb950); }
  .summary.warn { border-color: var(--vscode-editorWarning-foreground, #d29922); }
  .summary.block { border-color: var(--vscode-editorError-foreground, #f85149); font-weight: 600; }
  table { border-collapse: collapse; width: 100%; }
  th, td { text-align: left; padding: 4px 10px; border-bottom: 1px solid var(--vscode-editorWidget-border, #8884); vertical-align: top; }
  th { font-weight: 600; opacity: .8; }
  tr.tone-block td { color: var(--vscode-editorError-foreground, #f85149); }
  tr.tone-warn td { color: var(--vscode-editorWarning-foreground, #d29922); }
  tr.tone-skipped td, tr.tone-note td { opacity: .75; }
  .note, .footer { opacity: .75; margin: 4px 0; }
  .footer { margin-top: 18px; font-size: .9em; }
`

/**
 * A static page for a webview: tables only, every cell escaped text, and a policy that allows no
 * script and no network at all. What the page shows came from a server and from command output.
 */
export function renderPage(page: Page): string {
  const sections = page.sections
    .map(section => {
      const body = section.table.rows.length > 0 ? renderTableHtml(section.table) : `<p class="note">${escapeHtml(section.empty ?? 'Nothing to show.')}</p>`
      const note = section.note ? `<p class="note">${escapeHtml(section.note)}</p>` : ''

      return `<h2>${escapeHtml(section.heading)}</h2>\n${note}\n${body}`
    })
    .join('\n')

  const footer = page.footer.map(line => `<div>${escapeHtml(line)}</div>`).join('\n')

  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>${escapeHtml(page.title)}</title>
<style>${STYLE}</style>
</head>
<body>
<h1>${escapeHtml(page.title)}</h1>
<div class="summary ${page.tone}">${escapeHtml(page.summary)}</div>
${sections}
<div class="footer">${footer}</div>
</body>
</html>`
}
