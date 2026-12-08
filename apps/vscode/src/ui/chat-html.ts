/**
 * The chat webview's page. Its script only moves text: everything from the agent is put into the
 * page with `textContent`, never as HTML, and the policy allows no network and only this script.
 */
export function chatHtml(nonce: string): string {
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}'">
<title>Hermes</title>
<style>
  html, body { height: 100%; margin: 0; }
  body { display: flex; flex-direction: column; font-family: var(--vscode-font-family); color: var(--vscode-foreground); }
  #bar { display: flex; gap: 6px; align-items: center; padding: 6px 10px; border-bottom: 1px solid var(--vscode-editorWidget-border, #8884); }
  #status { flex: 1; opacity: .75; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  #log { flex: 1; overflow-y: auto; padding: 10px 14px; }
  .msg { white-space: pre-wrap; word-wrap: break-word; margin: 0 0 12px; line-height: 1.45; }
  .user { border-left: 3px solid var(--vscode-focusBorder, #58a6ff); padding-left: 8px; }
  .thought, .tool, .note { opacity: .7; font-size: .92em; }
  .tool::before { content: '⚙ '; }
  .error { color: var(--vscode-editorError-foreground, #f85149); }
  #ask { padding: 8px 14px; border-top: 1px solid var(--vscode-editorWidget-border, #8884); display: none; }
  #ask button { margin: 4px 6px 0 0; }
  #compose { display: flex; gap: 6px; padding: 8px 10px; border-top: 1px solid var(--vscode-editorWidget-border, #8884); }
  textarea { flex: 1; resize: vertical; min-height: 44px; font: inherit; color: var(--vscode-input-foreground); background: var(--vscode-input-background); border: 1px solid var(--vscode-input-border, #8884); padding: 6px; }
  button { font: inherit; color: var(--vscode-button-foreground); background: var(--vscode-button-background); border: 0; padding: 5px 10px; cursor: pointer; }
  button.quiet { color: var(--vscode-button-secondaryForeground); background: var(--vscode-button-secondaryBackground); }
  button:disabled { opacity: .5; cursor: default; }
</style>
</head>
<body>
<div id="bar">
  <span id="status">Connecting…</span>
  <button class="quiet" id="tutor" title="Teach me something: /tutor">Tutor</button>
  <button class="quiet" id="practice" title="Drill what I was taught: /tutor-practice">Practice</button>
  <button class="quiet" id="work" title="Teach me the ideas behind the work just done: /tutor-from-work">From work</button>
</div>
<div id="log"></div>
<div id="ask"></div>
<div id="compose">
  <textarea id="input" placeholder="Message Hermes. Enter sends, Shift+Enter adds a line. /tutor <topic> starts a lesson."></textarea>
  <button id="send">Send</button>
  <button class="quiet" id="stop" disabled>Stop</button>
</div>
<script nonce="${nonce}">
  const vscode = acquireVsCodeApi()
  const log = document.getElementById('log')
  const input = document.getElementById('input')
  const send = document.getElementById('send')
  const stop = document.getElementById('stop')
  const ask = document.getElementById('ask')
  const status = document.getElementById('status')
  const tools = new Map()
  let streaming = null

  function add(kind, text) {
    const node = document.createElement('div')
    node.className = 'msg ' + kind
    node.textContent = text
    log.appendChild(node)
    log.scrollTop = log.scrollHeight
    return node
  }

  function stream(kind, text) {
    if (!streaming || streaming.kind !== kind) {
      streaming = { kind, node: add(kind, '') }
    }
    streaming.node.textContent += text
    log.scrollTop = log.scrollHeight
  }

  function busy(on) {
    send.disabled = on
    stop.disabled = !on
  }

  function submit(text) {
    const message = (text ?? input.value).trim()
    if (!message || send.disabled) { return }
    add('user', message)
    streaming = null
    if (text === undefined) { input.value = '' }
    busy(true)
    vscode.postMessage({ type: 'prompt', text: message })
  }

  send.addEventListener('click', () => submit())
  stop.addEventListener('click', () => vscode.postMessage({ type: 'cancel' }))
  document.getElementById('tutor').addEventListener('click', () => vscode.postMessage({ type: 'tutor' }))
  document.getElementById('practice').addEventListener('click', () => vscode.postMessage({ type: 'practice' }))
  document.getElementById('work').addEventListener('click', () => submit('/tutor-from-work'))
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  })

  const handlers = {
    agent: m => stream('agent', m.text),
    thought: m => stream('thought', m.text),
    tool: m => {
      streaming = null
      const line = (m.title || 'tool') + ' — ' + m.status
      const known = tools.get(m.id)
      if (known) {
        known.textContent = (known.dataset.title || m.title || 'tool') + ' — ' + m.status
      } else {
        const node = add('tool', line)
        node.dataset.title = m.title || ''
        tools.set(m.id, node)
      }
    },
    plan: m => { streaming = null; add('note', 'Plan:\\n' + m.entries.map(e => '  [' + e.status + '] ' + e.content).join('\\n')) },
    status: m => { status.textContent = m.text },
    note: m => { streaming = null; add('note', m.text) },
    error: m => { streaming = null; add('error', m.text); busy(false) },
    done: () => { streaming = null; busy(false) },
    send: m => submit(m.text),
    ask: m => {
      ask.textContent = ''
      ask.style.display = 'block'
      const title = document.createElement('div')
      title.textContent = 'Hermes asks to run: ' + m.title
      ask.appendChild(title)
      const answer = id => { ask.style.display = 'none'; vscode.postMessage({ type: 'permission', id }) }
      for (const option of m.options) {
        const button = document.createElement('button')
        button.textContent = option.name
        if (option.kind.startsWith('reject')) { button.className = 'quiet' }
        button.addEventListener('click', () => answer(option.optionId))
        ask.appendChild(button)
      }
    }
  }

  window.addEventListener('message', event => handlers[event.data.type]?.(event.data))
  vscode.postMessage({ type: 'ready' })
</script>
</body>
</html>`
}
