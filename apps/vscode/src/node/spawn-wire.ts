import { spawn } from 'node:child_process'

import type { Wire } from '../acp/connection'

export interface LiveWire {
  kill(): void
  wire: Wire
}

/** A long-lived child process as an ACP wire: frames on stdout, the reason it ended from stderr. */
export function spawnWire(command: string, args: string[]): LiveWire {
  const child = spawn(command, args, { stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true })
  const closeListeners: ((reason: string) => void)[] = []
  let stderrTail = ''
  let ended = false

  const end = (reason: string) => {
    if (!ended) {
      ended = true
      closeListeners.forEach(listener => listener(reason))
    }
  }

  child.stdout.setEncoding('utf8')
  child.stderr.setEncoding('utf8')
  child.stderr.on('data', (chunk: string) => {
    stderrTail = (stderrTail + chunk).slice(-2000)
  })
  child.stdin.on('error', () => undefined)
  child.on('error', error => end(error.message))
  child.on('close', code => {
    const lastLine = stderrTail.split(/\r?\n/).map(line => line.trim()).filter(Boolean).at(-1)

    end(lastLine ?? `exit ${code}`)
  })

  return {
    kill: () => child.kill(),
    wire: {
      onClose: listener => closeListeners.push(listener),
      onData: listener => child.stdout.on('data', listener),
      write: line => {
        if (!ended) {
          child.stdin.write(line)
        }
      }
    }
  }
}
