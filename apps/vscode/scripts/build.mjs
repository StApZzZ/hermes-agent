// Bundle the extension and the terminal runner. `vscode` is provided by the editor at run time.
import { build } from 'esbuild'
import { rm } from 'node:fs/promises'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')

await rm(resolve(root, 'dist'), { force: true, recursive: true })

const shared = { bundle: true, format: 'cjs', logLevel: 'info', platform: 'node', sourcemap: false, target: 'node20' }

await build({
  ...shared,
  entryPoints: [resolve(root, 'src/extension.ts')],
  external: ['vscode'],
  outfile: resolve(root, 'dist/extension.js')
})
await build({
  ...shared,
  banner: { js: '#!/usr/bin/env node' },
  entryPoints: [resolve(root, 'src/cli.ts')],
  outfile: resolve(root, 'dist/cli.js')
})
