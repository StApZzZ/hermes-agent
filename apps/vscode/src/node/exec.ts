import { spawn } from 'node:child_process'
import { delimiter, join } from 'node:path'

import type { Exec } from '../remote/ssh'

const MAX_OUTPUT_BYTES = 64 * 1024 * 1024

interface PathEnv {
  PATH?: string
  PATHEXT?: string
  Path?: string
}

/**
 * Where `command` would run from, the way the OS shell would find it. Takes the platform and a
 * file-exists predicate as data so both lookups (POSIX, and Windows with PATHEXT) are plain logic.
 */
export function findOnPath(
  command: string,
  env: PathEnv,
  isWindows: boolean,
  exists: (path: string) => boolean
): null | string {
  if (/[\\/]/.test(command)) {
    return exists(command) ? command : null
  }

  const dirs = (env.PATH ?? env.Path ?? '').split(isWindows ? ';' : delimiter).filter(Boolean)
  const hasExtension = /\.[A-Za-z0-9]+$/.test(command)

  const names =
    isWindows && !hasExtension
      ? (env.PATHEXT ?? '.COM;.EXE;.BAT;.CMD').split(';').filter(Boolean).map(ext => command + ext.toLowerCase())
      : [command]

  for (const dir of dirs) {
    for (const name of names) {
      const candidate = isWindows ? `${dir.replace(/[\\/]+$/, '')}\\${name}` : join(dir, name)

      if (exists(candidate)) {
        return candidate
      }
    }
  }

  return null
}

/** A `.cmd`/`.bat` shim (how npm installs `claude`, `codex`, `gemini` on Windows) needs cmd.exe. */
export function needsWindowsShell(resolved: string): boolean {
  return /\.(cmd|bat)$/i.test(resolved)
}

/** cmd.exe has no safe quoting for these; a check that needs them is refused, never guessed at. */
export function unsafeForCmd(args: string[]): boolean {
  return args.some(arg => /["%&|<>^!\r\n]/.test(arg))
}

/** Run a process to completion, output captured, killed at the timeout. Never rejects. */
export const exec: Exec = (command, args, options) =>
  new Promise(resolve => {
    const viaShell = process.platform === 'win32' && needsWindowsShell(command)

    if (viaShell && unsafeForCmd(args)) {
      resolve({ code: null, stderr: 'arguments contain characters cmd.exe cannot quote', stdout: '' })

      return
    }

    const child = spawn(viaShell ? `"${command}"` : command, viaShell ? args.map(arg => `"${arg}"`) : args, {
      shell: viaShell,
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true
    })

    const stdout: Buffer[] = []
    const stderr: Buffer[] = []
    let size = 0
    let settled = false

    const finish = (code: null | number, extra = '') => {
      if (settled) {
        return
      }

      settled = true
      clearTimeout(timer)
      resolve({ code, stderr: Buffer.concat(stderr).toString('utf8') + extra, stdout: Buffer.concat(stdout).toString('utf8') })
    }

    const timer = setTimeout(() => {
      child.kill()
      finish(null, `\ntimed out after ${Math.round(options.timeoutMs / 1000)} s`)
    }, options.timeoutMs)

    const collect = (into: Buffer[]) => (chunk: Buffer) => {
      size += chunk.length

      if (size > MAX_OUTPUT_BYTES) {
        child.kill()
        finish(null, '\noutput exceeded the size limit')
      } else {
        into.push(chunk)
      }
    }

    child.stdout.on('data', collect(stdout))
    child.stderr.on('data', collect(stderr))
    child.on('error', error => finish(null, error.message))
    child.on('close', code => finish(code))
    child.stdin.on('error', () => undefined)
    child.stdin.end(options.input ?? '')
  })
