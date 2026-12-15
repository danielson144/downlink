'use strict'
let uiFault = ''
window.addEventListener('error', () => { uiFault = 'script' })
window.addEventListener('unhandledrejection', () => { uiFault = 'promise' })
const el = id => document.getElementById(id)
let token = localStorage.keyToken || sessionStorage.keyToken
let online = false, busy = false, writable = false
let pending = '', generation = 0

function message(text, error = false) {
  el('message').textContent = text
  el('message').classList.toggle('error', error)
}
function refresh() {
  const ready = online && writable && !busy && !!el('destination').value
  el('drop').disabled = !ready
  el('destination').disabled = el('paused').disabled = busy
  el('drop').textContent = busy ? 'Submitting…' : el('paused').checked
    ? 'Drop a .torrent here to add paused' : 'Drop a .torrent here to start'
}
function connection(text, up = false) {
  online = up
  el('state').textContent = text
  el('state').classList.toggle('online', up)
  refresh()
}
function login() {
  generation++
  token = ''
  el('list').replaceChildren()
  el('controls').hidden = true
  el('login').hidden = false
  connection('Sign in')
}
async function request(route, body) {
  const headers = token ? {Authorization: 'Bearer ' + token} : {'X-Downlink-Device':localStorage.manualLogin?'lan':'1'}
  if (uiFault) headers['X-Downlink-UI'] = uiFault
  const result = await fetch('/api/v1/' + route, {
    headers,
    method: body ? 'POST' : 'GET', body,
    signal: route === 'events' ? undefined : AbortSignal.timeout(15000)
  })
  if (result.ok && uiFault === headers['X-Downlink-UI']) uiFault = uiFault === 'stream' ? 'recovered' : ''
  if (result.status === 401 && token) {
    if (localStorage.keyToken === token) delete localStorage.keyToken
    if (sessionStorage.keyToken === token) delete sessionStorage.keyToken
    token = ''
    if (route === 'health') return request(route)
  }
  if (result.status === 401 && !token) login()
  if (!result.ok) throw Error((await result.json()).detail || 'Request failed.')
  return result
}
function render(data) {
  if (data.detail) {
    connection('Engine offline')
    el('list').replaceChildren()
    message(data.detail, true)
    return
  }
  if (!online && writable && el('destination').value) message('Drop one file or click to choose.')
  connection(data.items.length + (data.items.length === 1 ? ' transfer' : ' transfers'), true)
  const found = data.items.find(t => t.id === pending)
  if (found) {
    message('Added ' + found.name)
    pending = ''
  }
  const visible = data.items.slice().sort((a,b) => b.added - a.added)
  el('list').replaceChildren(...visible.map(t => {
    const row = document.createElement('article')
    const line = document.createElement('div')
    const name = document.createElement('span')
    const status = document.createElement('small')
    const bar = document.createElement('progress')
    name.textContent = name.title = t.name
    status.textContent = t.status + ' · ' + Math.floor(t.progress * 100) + '%'
    bar.value = t.progress
    line.append(name, status)
    row.append(line, bar)
    return row
  }))
}
async function watch(id) {
  while (id === generation) {
    try {
      const reader = (await request('events')).body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer = ''
      while (id === generation) {
        const {value, done} = await reader.read()
        if (done) break
        const frames = (buffer + value).split('\n\n')
        buffer = frames.pop()
        for (const frame of frames) if (frame.startsWith('data: ')) render(JSON.parse(frame.slice(6)))
      }
    } catch (error) {
      if (id !== generation) return message(error.message, true)
    }
    if (id !== generation) return
    uiFault ||= 'stream'
    connection('Reconnecting…')
    await new Promise(resolve => setTimeout(resolve, 4000))
  }
}
async function connect(initial = false) {
  try {
    if (initial && token) {
      const probe = await fetch('/api/v1/health', { headers: { 'X-Downlink-Device': 'lan' } })
      if (probe.ok && (await probe.json()).lan) token = ''
    }
    const info = await (await request('health')).json()
    writable = info.scope === 'write'
    const drives = await (await request('storage')).json()
    el('destination').replaceChildren(...drives.map(d => {
      const option = new Option(d.label + (d.free == null ? ' · offline' :
        ' · ' + Math.floor(d.free / 1024**3) + ' GiB free'), d.label)
      option.disabled = d.free == null
      return option
    }))
    el('destination').selectedIndex = drives[0]?.free != null ? 0 : -1
    if (token) {
      if (el('trust').checked) localStorage.keyToken = token
      else if (!localStorage.keyToken) sessionStorage.keyToken = token
    }
    el('key').value = ''
    el('login').hidden = true
    el('controls').hidden = !writable
    if (!writable) message('Read-only access. Use a write key to add torrents.')
    else if (!el('destination').value) message('Select an available destination.', true)
    watch(++generation)
  } catch (error) {
    if (initial && el('login').hidden) {
      connection('Reconnecting…')
      setTimeout(() => connect(true), 4000)
      return
    }
    login()
    message(error.message, true)
  }
}
async function submit(files) {
  if (busy) return
  if (!online || !writable || !el('destination').value) return message('Connect with write access and choose a destination first.', true)
  if (files.length !== 1 || !/\.torrent$/i.test(files[0].name) || !files[0].size)
    return message('Choose one nonempty .torrent file.', true)
  if (files[0].size >= 5 * 1024**2) return message('Torrent exceeds the 5 MiB upload limit.', true)
  busy = true
  refresh()
  pending = ''
  const body = new FormData()
  body.append('file', files[0])
  body.append('destination', el('destination').value)
  body.append('paused', el('paused').checked)
  try {
    const result = await (await request('transfers', body)).json()
    pending = result.id
    message('Submitted. Waiting for the engine…')
    render(await (await request('transfers')).json())
  } catch (error) {
    message(error.message + ' Original file kept. Check transfers before retrying.', true)
  } finally {
    busy = false
    refresh()
  }
}
el('login').onsubmit = event => {
  event.preventDefault()
  token = el('key').value.trim()
  connect()
}
el('drop').onclick = () => el('file').click()
el('file').onchange = () => {
  submit(Array.from(el('file').files))
  el('file').value = ''
}
el('paused').onchange = el('destination').onchange = refresh
document.ondragover = event => {
  event.preventDefault()
  event.dataTransfer.dropEffect = el('drop').disabled ? 'none' : 'copy'
  document.body.classList.add('over')
}
document.ondragleave = event => {
  if (!event.relatedTarget) document.body.classList.remove('over')
}
document.ondrop = event => {
  event.preventDefault()
  document.body.classList.remove('over')
  submit(Array.from(event.dataTransfer.files))
}
window.addEventListener('storage', event => {
  if (event.key === 'keyToken') location.reload()
})
connect(true)
