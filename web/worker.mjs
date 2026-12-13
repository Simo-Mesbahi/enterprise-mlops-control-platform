const securityHeaders = {
  'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
}

function parseObservation(input) {
  const expected = ['month', 'latest', 'lag_1', 'lag_2', 'lag_3', 'lag_12']
  if (input === null || typeof input !== 'object' || Array.isArray(input) ||
      Object.keys(input).length !== expected.length || !expected.every(key => Object.hasOwn(input, key))) {
    throw new Error('schema')
  }
  if (typeof input.month !== 'string' || !/^(?:19[3-9]\d|20\d{2})-(?:0[1-9]|1[0-2])-01$/.test(input.month)) {
    throw new Error('month')
  }
  const [year, month] = input.month.split('-').map(Number)
  if (year < 1939) throw new Error('month')
  const prices = expected.slice(1).map(key => input[key])
  if (prices.some(value => typeof value !== 'number' || !Number.isFinite(value) || value < .1 || value > 5000) ||
      Math.max(...prices) / Math.min(...prices) > 8) throw new Error('prices')
  const [latest, lagOne, lagTwo, lagThree, lagYear] = prices
  const angle = month * (2 * Math.PI) / 12
  const values = [Math.log(latest / lagOne), Math.log(lagOne / lagTwo), Math.log(latest / lagThree),
    Math.log(latest / lagYear), Math.sin(angle), Math.cos(angle)]
  return { latest, values, nextMonth: String(year + Number(month === 12)) + '-' + String(month % 12 + 1).padStart(2, '0') + '-01' }
}

async function boundedJSON(request) {
  const reader = request.body?.getReader()
  if (!reader) throw new Error('body')
  const bytes = new Uint8Array(2048)
  let length = 0
  while (true) {
    const {value, done} = await reader.read()
    if (done) break
    if (length + value.length > bytes.length) {
      await reader.cancel()
      throw new Error('limit')
    }
    bytes.set(value, length)
    length += value.length
  }
  return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes.subarray(0, length)))
}

function json(data, status = 200, headers = {}) {
  return Response.json(data, { status, headers: {...securityHeaders, 'Cache-Control': 'no-store', ...headers} })
}

export function buildWorker(assets, release, model) {
  return {
    async fetch(request) {
      const url = new URL(request.url)
      if (request.method === 'GET' && url.pathname === '/healthz') {
        return json({ status: 'available', model_id: release.model_id, model_version: release.champion })
      }
      if (url.pathname === '/api/v1/forecast') {
        if (request.method !== 'POST') return json({detail: 'POST required'}, 405, {Allow: 'POST'})
        if (request.headers.has('Origin') && request.headers.get('Origin') !== url.origin) {
          return json({detail: 'Origin not allowed'}, 403)
        }
        if (request.headers.get('Content-Type')?.split(';')[0].trim() !== 'application/json') {
          return json({detail: 'JSON required'}, 415)
        }
        if (Number(request.headers.get('Content-Length') || 0) > 2048) return json({detail: 'Payload too large'}, 413)
        try {
          const observation = parseObservation(await boundedJSON(request))
          const linear = model.coefficients.reduce((sum, coefficient, index) => sum + coefficient * observation.values[index], 0) + model.intercept
          const change = Math.max(-model.return_clip, Math.min(model.return_clip, model.blend * linear))
          return json({
            model_id: release.model_id, model_version: release.champion,
            artifact_sha256: release.artifact_sha256, month: observation.nextMonth,
            forecast: observation.latest * Math.exp(change),
          })
        } catch (error) {
          if (error instanceof Error && error.message === 'limit') return json({detail: 'Payload too large'}, 413)
          return json({detail: 'Invalid observation'}, 422)
        }
      }
      if (request.method !== 'GET' && request.method !== 'HEAD') return json({detail: 'Method not allowed'}, 405)
      const location = url.pathname === '/' ? '/index.html' : url.pathname
      if (!Object.hasOwn(assets, location)) return json({detail: 'Not found'}, 404)
      const [encoding, mediaType, content] = assets[location]
      const headers = {...securityHeaders, 'Content-Type': mediaType, 'Cache-Control': location.startsWith('/assets/') ? 'public, max-age=31536000, immutable' : 'public, max-age=60'}
      if (request.method === 'HEAD') return new Response(null, {headers})
      const raw = Uint8Array.from(atob(content), character => character.charCodeAt(0))
      if (encoding === 'gzip') {
        const stream = new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip'))
        return new Response(stream, {headers})
      }
      return new Response(raw, {headers})
    },
  }
}
