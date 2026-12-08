import { homedir } from 'node:os'
import { join } from 'node:path'

export interface Options {
  chat: boolean
  host: string
  mirror: boolean
  settings: string
  storage: string
}

export function parseArgs(argv: string[]): Options | string {
  const options: Options = { chat: false, host: '', mirror: true, settings: '', storage: join(homedir(), '.hermes-client') }

  for (let index = 0; index < argv.length; index++) {
    const flag = argv[index]

    if (flag === '--no-mirror') {
      options.mirror = false
    } else if (flag === '--chat') {
      options.chat = true
    } else if (flag === '--host' || flag === '--settings' || flag === '--storage') {
      const value = argv[++index]

      if (!value) {
        return `${flag} needs a value`
      }

      options[flag.slice(2) as 'host' | 'settings' | 'storage'] = value
    } else {
      return `unknown argument ${flag}`
    }
  }

  return options
}
