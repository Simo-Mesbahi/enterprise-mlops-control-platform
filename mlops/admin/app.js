const status = document.getElementById('status')
const workspace = document.getElementById('workspace')
const details = document.getElementById('details')
const tokenInput = document.getElementById('token')
let token = ''

async function request(path, body) {
  const options = {headers: {Authorization: 'Bearer ' + token}, signal: AbortSignal.timeout(8000)}
  if (body) {
    options.method = 'POST'
    options.headers['Content-Type'] = 'application/json'
    options.body = JSON.stringify(body)
  }
  const response = await fetch(path, options)
  const data = await response.json()
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Request rejected.')
  return data
}

async function refresh(path = '/v1/models') {
  details.textContent = JSON.stringify(await request(path), null, 2)
}

async function update(action) {
  try {
    await action()
    status.textContent = 'Request completed.'
  } catch (error) {
    status.textContent = error.message
  }
}

document.getElementById('session').addEventListener('submit', event => {
  event.preventDefault()
  token = tokenInput.value
  tokenInput.value = ''
  workspace.hidden = true
  details.textContent = ''
  void update(async () => {
    await refresh()
    workspace.hidden = false
  })
})
document.getElementById('disconnect').addEventListener('click', () => {
  token = ''
  workspace.hidden = true
  details.textContent = ''
  status.textContent = 'Disconnected.'
})
document.getElementById('refresh').addEventListener('click', () => void update(() => refresh()))
document.getElementById('audit').addEventListener('click', () => void update(() => refresh('/v1/audit')))
document.getElementById('decision').addEventListener('submit', event => {
  event.preventDefault()
  const form = Object.fromEntries(new FormData(event.currentTarget))
  const target = Number(form.target)
  const body = form.action === 'rollback' ? {expected_generation: target} : {version: target}
  body.reason = form.reason
  if (form.action === 'deploy') {
    body.strategy = form.strategy
    body.percent = Number(form.percent)
  }
  void update(async () => {
    await request('/v1/models/' + encodeURIComponent(form.model) + '/' + encodeURIComponent(form.action), body)
    await refresh()
  })
})
