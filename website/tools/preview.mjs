import { preview } from 'vite'
import { execFile } from 'node:child_process'
const url = 'http://127.0.0.1:5197/Forma-WorldAgent/'
const up = await fetch(url, { signal: AbortSignal.timeout(1500) })
  .then((r) => r.text())
  .then((t) => t.includes('Forma-WorldAgent'))
  .catch(() => false)
if (!up) {
  const server = await preview({ base: '/Forma-WorldAgent/', preview: { host: '127.0.0.1', port: 5197, strictPort: true } })
  server.printUrls()
}
if (!process.argv.includes('--serve')) execFile('explorer.exe', [url])

