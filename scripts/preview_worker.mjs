import http from 'node:http'
import { Readable } from 'node:stream'
import { pathToFileURL } from 'node:url'

const worker = (await import(pathToFileURL(process.argv[2]))).default
const port = Number(process.argv[3] || 4173)
http.createServer(async (req, res) => {
  try {
    const options = { method: req.method, headers: req.headers }
    if (req.method !== 'GET' && req.method !== 'HEAD') {
      options.body = Readable.toWeb(req)
      options.duplex = 'half'
    }
    const result = await worker.fetch(new Request('http://127.0.0.1:' + port + req.url, options))
    res.writeHead(result.status, Object.fromEntries(result.headers))
    if (result.body) Readable.fromWeb(result.body).pipe(res)
    else res.end()
  } catch {
    res.writeHead(500).end()
  }
}).listen(port, '127.0.0.1')
