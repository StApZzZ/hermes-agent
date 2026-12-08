import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

import type { HomeReader } from '../remote/legacy-inventory'

const MAX_DEPTH = 5

function walk(dir: string, prefix: string, depth: number, found: string[]): void {
  if (prefix && existsSync(join(dir, 'SKILL.md'))) {
    found.push(prefix)
  }

  if (depth >= MAX_DEPTH) {
    return
  }

  let entries

  try {
    entries = readdirSync(dir, { withFileTypes: true })
  } catch {
    return
  }

  for (const entry of entries) {
    // Hidden folders (.archive, .hub) are bookkeeping, not skills.
    if (entry.isDirectory() && !entry.name.startsWith('.')) {
      walk(join(dir, entry.name), prefix ? `${prefix}/${entry.name}` : entry.name, depth + 1, found)
    }
  }
}

/** A Hermes home on this PC, read directly. */
export const nodeHomeReader: HomeReader = {
  listSkills(home) {
    const found: string[] = []

    walk(join(home, 'skills'), '', 0, found)

    return found.sort()
  },
  readText(path) {
    try {
      return readFileSync(path, 'utf8')
    } catch {
      return null
    }
  }
}
