import type { ParsedSettings, RawKillswitchSettings } from './killswitch/settings'
import { DEFAULT_CHECKS, parseKillswitchSettings } from './killswitch/settings'
import type { RemoteTarget } from './remote/ssh'

/** The `hermesClient.*` settings as VS Code (or the terminal runner's JSON file) hands them over. */
export interface RawClientSettings {
  chat?: { workingDirectory?: unknown }
  killswitch?: RawKillswitchSettings
  local?: { hermesCommand?: unknown }
  mirror?: { directory?: unknown; onStartup?: unknown; profiles?: unknown }
  remote?: { hermesCommand?: unknown; host?: unknown; profile?: unknown; sshArgs?: unknown; sshPath?: unknown }
}

export interface ClientSettings {
  chat: { workingDirectory: string }
  killswitch: ParsedSettings
  local: { hermesCommand: string }
  mirror: {
    /** Empty: the client's own storage folder. */
    directory: string
    onStartup: boolean
    /** Named profiles to mirror besides the default one. */
    profiles: string[]
  }
  remote: RemoteTarget
}

function text(value: unknown, fallback: string): string {
  return typeof value === 'string' && value.trim() ? value.trim() : fallback
}

function texts(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string' && item.length > 0) : []
}

/**
 * The built-in checks probe the executables the client itself will run, so they follow the
 * configured commands: a server whose Hermes is not called `hermes` must not fail the gate for it.
 * A check the user redefined keeps the target they gave it.
 */
function bindBuiltInTargets(killswitch: ParsedSettings, commands: Record<string, string>): ParsedSettings {
  for (const check of killswitch.settings.checks) {
    const builtIn = DEFAULT_CHECKS.find(candidate => candidate.id === check.id)

    if (builtIn && check.target === builtIn.target && commands[check.id]) {
      check.target = commands[check.id]
    }
  }

  return killswitch
}

export function parseClientSettings(raw: RawClientSettings | undefined): ClientSettings {
  const source = raw ?? {}
  const local = { hermesCommand: text(source.local?.hermesCommand, 'hermes') }

  const remote = {
    hermesCommand: text(source.remote?.hermesCommand, 'hermes'),
    host: text(source.remote?.host, ''),
    profile: text(source.remote?.profile, ''),
    sshArgs: texts(source.remote?.sshArgs),
    sshPath: text(source.remote?.sshPath, 'ssh')
  }

  return {
    chat: { workingDirectory: text(source.chat?.workingDirectory, '~') },
    killswitch: bindBuiltInTargets(parseKillswitchSettings(source.killswitch), {
      'local-hermes': local.hermesCommand,
      'local-ssh': remote.sshPath,
      'remote-hermes': remote.hermesCommand
    }),
    local,
    mirror: {
      directory: text(source.mirror?.directory, ''),
      onStartup: source.mirror?.onStartup !== false,
      profiles: texts(source.mirror?.profiles)
    },
    remote
  }
}

/** A folder name for a host: the mirror of each server lives in its own folder. */
export function hostFolder(host: string): string {
  return host.replace(/[^A-Za-z0-9._-]+/g, '_') || 'server'
}
