import { describe, expect, it } from 'vitest'

import { findOnPath, needsWindowsShell, unsafeForCmd } from './exec'

describe('findOnPath', () => {
  it('finds a Windows .cmd shim through PATHEXT', () => {
    const files = new Set(['C:\\Users\\me\\AppData\\Roaming\\npm\\claude.cmd'])

    const found = findOnPath(
      'claude',
      { PATHEXT: '.COM;.EXE;.BAT;.CMD', Path: 'C:\\Windows\\System32;C:\\Users\\me\\AppData\\Roaming\\npm\\' },
      true,
      path => files.has(path)
    )

    expect(found).toBe('C:\\Users\\me\\AppData\\Roaming\\npm\\claude.cmd')
    expect(needsWindowsShell(found as string)).toBe(true)
  })

  it('walks PATH in order on POSIX and returns null when absent', () => {
    const files = new Set(['/usr/local/bin/hermes', '/usr/bin/hermes'])
    const exists = (path: string) => files.has(path)

    expect(findOnPath('hermes', { PATH: '/usr/local/bin:/usr/bin' }, false, exists)).toBe('/usr/local/bin/hermes')
    expect(findOnPath('codex', { PATH: '/usr/local/bin:/usr/bin' }, false, exists)).toBeNull()
  })

  it('refuses arguments cmd.exe cannot quote safely', () => {
    expect(unsafeForCmd(['--version'])).toBe(false)
    expect(unsafeForCmd(['a & calc'])).toBe(true)
    expect(unsafeForCmd(['%PATH%'])).toBe(true)
  })
})
