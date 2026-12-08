/** The document `hermes inventory --json` prints (hermes_cli/installation_inventory.py). */
export interface Inventory {
  cron_jobs?: { deliver?: null | string; id?: string; name?: string; schedule?: string; state?: string }[]
  env_keys?: string[]
  /** Sections the server could not read, by name. */
  errors?: Record<string, string>
  gateway?: { manager?: string; running?: boolean }
  generated_at?: string
  hermes?: { config_version?: number; home?: string; os?: string; profile?: string; python?: string; version?: string }
  mcp_servers?: Record<string, { enabled?: boolean; target?: string; transport?: string }>
  memory?: { provider?: string }
  model?: { default?: string; fallbacks?: { model?: string; provider?: string }[]; provider?: string }
  platforms?: { bot_token_fingerprints?: Record<string, string>; connected?: string[] }
  plugins?: { name: string; source?: string; status?: string; version?: string }[]
  profiles?: string[]
  schema: number
  skills?: { category?: string; enabled?: boolean; name: string }[]
  spaces?: string[]
  subscription_clis?: Record<string, { auth_verified?: boolean; command?: string; installed?: boolean }>
  sync?: { hosts?: string[]; profiles?: string[] }
  toolsets?: string[]
  tutor?: {
    closed_sessions?: number
    due_today?: number
    in_review?: number
    open_sessions?: { goal: string; id: string; kind: string; phase: string; position?: { current?: null | string } | null }[]
    propositions?: number
  }
}

export const INVENTORY_SCHEMA = 1

/**
 * The inventory out of a command's stdout. A login shell may print a banner before it, so the
 * document is taken from the first line that opens a JSON object. Null when there is none or it is
 * a schema this client does not know.
 */
export function parseInventory(stdout: string): Inventory | null {
  const lines = stdout.split(/\r?\n/)
  const start = lines.findIndex(line => line.startsWith('{'))

  if (start < 0) {
    return null
  }

  try {
    const document = JSON.parse(lines.slice(start).join('\n')) as Inventory

    return typeof document === 'object' && document !== null && document.schema === INVENTORY_SCHEMA ? document : null
  } catch {
    return null
  }
}
