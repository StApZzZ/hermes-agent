// Package dist/ into hermes-client-<version>.vsix. Install it with:
//   code --install-extension hermes-client-<version>.vsix
import { readFile, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'

import { zip } from './zip.mjs'

const root = resolve(import.meta.dirname, '..')
const manifest = JSON.parse(await readFile(resolve(root, 'package.json'), 'utf8'))
const xml = text => String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

// The installed manifest carries what VS Code reads; build-only fields stay in the repository.
const installed = { ...manifest }

for (const key of ['devDependencies', 'scripts', 'private']) {
  delete installed[key]
}

delete installed.engines.npm

const vsixManifest = `<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="${xml(manifest.name)}" Version="${xml(manifest.version)}" Publisher="${xml(manifest.publisher)}"/>
    <DisplayName>${xml(manifest.displayName)}</DisplayName>
    <Description xml:space="preserve">${xml(manifest.description)}</Description>
    <Tags></Tags>
    <Categories>${xml(manifest.categories.join(','))}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="${xml(manifest.engines.vscode)}"/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="${xml(manifest.extensionKind.join(','))}"/>
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value=""/>
    </Properties>
    <License>extension/LICENSE.txt</License>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true"/>
  </Assets>
</PackageManifest>
`

const contentTypes = `<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension=".json" ContentType="application/json"/><Default Extension=".js" ContentType="application/javascript"/><Default Extension=".md" ContentType="text/markdown"/><Default Extension=".txt" ContentType="text/plain"/><Default Extension=".vsixmanifest" ContentType="text/xml"/></Types>
`

const entries = [
  { data: Buffer.from(vsixManifest), name: 'extension.vsixmanifest' },
  { data: Buffer.from(contentTypes), name: '[Content_Types].xml' },
  { data: Buffer.from(JSON.stringify(installed, null, 2)), name: 'extension/package.json' },
  { data: await readFile(resolve(root, 'README.md')), name: 'extension/README.md' },
  { data: await readFile(resolve(root, '../../LICENSE')), name: 'extension/LICENSE.txt' },
  { data: await readFile(resolve(root, 'dist/extension.js')), name: 'extension/dist/extension.js' },
  { data: await readFile(resolve(root, 'dist/cli.js')), name: 'extension/dist/cli.js' }
]

const out = resolve(root, `${manifest.name}-${manifest.version}.vsix`)

await writeFile(out, zip(entries))
console.log(`${out} (${entries.length} files)`)
