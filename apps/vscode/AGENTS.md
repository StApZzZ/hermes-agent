# apps/vscode — Hermes Client, the VS Code extension

Applies on top of the root `AGENTS.md`. User docs: `README.md` here and `docs/HERMES-RU.md` §13-14.

The extension runs on the PC (`extensionKind: ["ui"]`, also inside a Remote-SSH window) and reaches
the server through the PC's own `ssh`. On startup: killswitch → mirror of the server → integration
check. It also hosts a chat over ACP and the entry points of tutor mode.

## Layout

- `src/killswitch/`: the gate. `settings.ts` (user settings → checks, never throws on a typo),
  `run.ts` (verdict), `table.ts` (the configurable table), `probes-node.ts` (real probes),
  `remote-batch.ts` (all server checks over ONE ssh: a hardened sshd drops a burst of connections).
- `src/remote/`: `ssh.ts` (argv builder, the same hardened options as `hermes sync`), `mirror.ts`
  (read-only client of `hermes sync agent`: `hello`/`scan`/`read`), `inventory.ts` (the shape of
  `hermes inventory --json`), `legacy-inventory.ts` (the same document for an install without
  `hermes inventory`, from older commands and its home; a bot token is hashed where it lies), `integrations.ts`
  (PC vs server comparison; a section either side does not report is "not compared", never "absent").
- `src/acp/`: `connection.ts` (NDJSON JSON-RPC), `chat.ts` (one ACP session as view events).
- `src/startup.ts`: the startup sequence with no `vscode` import. `src/extension.ts` (editor) and
  `src/cli.ts` (the standalone client; `--chat` adds `terminal-chat.ts`, the same ACP session on a
  terminal's lines) are two faces of it.
- `src/ui/`: static HTML. Pages allow no script; the chat page allows one nonce'd script.

## Rules

- **Only `extension.ts` imports `vscode`.** Everything else takes its side effects as arguments
  (`Exec`, `ProbeRunners`, `SyncCall`, `Wire`) and is tested with vitest. No VS Code test host.
- **Every setting is `"scope": "machine"`.** A check runs a program and `remote.host` names where
  commands go, so a workspace's `.vscode/settings.json` must not be able to set either.
- **Text from the server or from a command is data.** Tables escape every cell; the chat page uses
  `textContent`; a path from the sync agent is written only after `isSafeRelativePath`.
- **Two contracts are shared with Python and change on both sides together:** the inventory document
  (`hermes_cli/installation_inventory.py::SCHEMA` ↔ `src/remote/inventory.ts`) and the sync agent
  protocol (`hermes_cli/home_sync_store.py::PROTOCOL`, `REPLY_MARKER` ↔ `src/remote/mirror.ts`).
- **The mirror never writes to the server.** Two-way sync is `hermes sync`'s job.
- **No runtime dependencies.** The bundle is the standard library plus `vscode`; packaging is
  `scripts/package-vsix.mjs` with the in-tree ZIP writer. A new dependency goes through
  `pnpm-lock.yaml` and the release-age policy (`pm/AGENTS.md`); `.npmrc` here keeps npm refused.

## Check

In a real editor: install the `.vsix` into a scratch VS Code (`code --install-extension … --extensions-dir
… --user-data-dir …`) and drive it with `--extensionTestsPath` from a throwaway host extension; the
extension's `exports.snapshot()` gives the verdict, the mirror state and the chat's progress.

`pnpm --dir apps/vscode run check` (typecheck, vitest, eslint) and `run package` (dist + .vsix).
An end-to-end run without a server: point `remote.sshPath` at a script that runs its last argument
with `bash -c` under a second `HERMES_HOME`, then `node dist/cli.js --settings <file>`.
