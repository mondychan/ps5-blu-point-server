const prefix = document.documentElement.dataset.prefix
const $ = (id) => document.getElementById(id)
let revision,
  busy = false,
  csrf,
  timer,
  dirty = false,
  previous = ''
function toast(message) {
  const out = document.querySelector('output')
  out.hidden = false
  out.textContent = message
  clearTimeout(timer)
  timer = setTimeout(() => (out.hidden = true), 3500)
}
function signedOut() {
  window.projectsPanel?.reset()
  csrf = null
  $('newpass').value = ''
  $('expected').value = ''
  $('packageStatus').textContent = ''
  $('verification').textContent = 'The file stays in your browser.'
  $('exploitNotice').textContent = ''
  selected = []
  previous = ''
  revision = undefined
  dirty = false
  $('loading').hidden = true
  $('dashboard').hidden = $('exit').hidden = true
  $('login').hidden = Boolean(prefix)
  if (prefix) {
    $('loading').textContent = 'Home Assistant session unavailable. Reopen Blu-Point from Home Assistant.'
    $('loading').hidden = false
  }
}
async function request(path, data, method = 'POST') {
  const r = await fetch(
    prefix + '/api/' + path,
    data === undefined
      ? { signal: AbortSignal.timeout(12000) }
      : {
          method,
          headers: {
            'X-Manager': '1',
            ...(revision === undefined ? {} : { 'If-Match': String(revision) }),
            'X-CSRF': csrf || '',
            'Content-Type': data instanceof File ? 'application/octet-stream' : 'application/json',
          },
          body: data instanceof File ? data : JSON.stringify(data),
        },
  )
  if (r.status === 401) signedOut()
  if (!r.ok) {
    const detail = (await r.json().catch(() => ({}))).detail
    throw Error(
      typeof detail === 'string'
        ? detail
        : r.status === 413
          ? 'File too large'
          : 'Request rejected. Check your input.',
    )
  }
  if (r.headers.get('content-type')?.startsWith('text/plain')) return r.text()
  return path === 'archive/export' ? r : r.json()
}
function node(tag, text) {
  const el = document.createElement(tag)
  el.textContent = text
  return el
}
function item(...children) {
  const el = document.createElement('div')
  el.className = 'item'
  el.append(...children)
  return el
}
function render(s) {
  $('loading').hidden = true
  csrf = s.csrf
  window.projectsPanel?.load(s)
  $('dashboard').hidden = false
  $('exit').hidden = $('account').hidden = Boolean(prefix)
  $('login').hidden = true
  $('notice').hidden = !s.initial
  $('version').textContent = 'SERVER / V' + s.version
  $('status').textContent = '● Online'
  $('live').textContent = '3s refresh'
  const p = s.process,
    u = s.updates
  const minutes = Math.floor(p.uptime / 60)
  $('uptime').textContent = Math.floor(minutes / 60) + 'h ' + (minutes % 60) + 'm'
  $('process').textContent =
    'PID ' + p.pid + ' · ' + p.state + ' · Firmware ' + (s.config.firmware || 'unset')
  $('memory').textContent = 'FastAPI · ' + (p.rss / 1048576).toFixed(1) + ' MiB resident'
  renderJob(s.worker)
  renderExploit(s)
  $('tag').textContent = s.pin.release || 'No release'
  $('sha').title = s.pin.commit
  $('sha').textContent = s.pin.commit.slice(0, 12)
  $('checked').textContent =
    '' +
    (u.checked
      ? 'Last synchronized ' + new Date(u.checked * 1000).toLocaleString()
      : 'No checks yet')
  const changed =
    u.latest && (u.latest.commit !== s.pin.commit || u.latest.release !== s.pin.release)
  $('update').textContent = !s.config.check_updates
    ? 'Checks disabled'
    : u.error
      ? 'Check failed'
      : !u.latest
        ? 'Waiting for GitHub'
        : changed
          ? 'Update available'
          : 'Pin is current'
  $('current').textContent = u.latest
    ? 'Latest · ' + (u.latest.release || '—') + ' / ' + u.latest.commit.slice(0, 12)
    : 'Manual approval required for releases'
  $('update').className = changed || u.error ? 'warn' : ''
  if (!dirty) {
    revision = s.revision
    $('firmware').value = s.config.firmware
    $('check').checked = s.config.check_updates
    const names = new Set(s.networks.map((n) => n.name))
    if (s.config.interface) names.add(s.config.interface)
    $('network').replaceChildren(
      new Option('Unassigned', ''),
      ...[...names].map((n) => new Option(n, n)),
    )
    $('network').value = s.config.interface
  }
  $('sample').textContent =
    'Container · ' +
    new Date(s.updated * 1000).toLocaleTimeString() +
    ' · ' +
    (s.selected || 'No selection')
  $('warnings').replaceChildren(...s.warnings.map((text) => node('div', text)))
  $('interfaces').replaceChildren(
    ...s.networks.map((n) => {
      const block = node('div', '')
      const label = node('b', n.name + (n.name === s.selected ? ' · selected' : ''))
      block.append(item(label, node('small', (n.up ? 'Up' : 'Down') + ' · MTU ' + n.mtu)))
      for (const [key, value] of [
        ['MAC', n.mac],
        ['IPv4', n.ipv4.join(', ')],
        ['IPv6', n.ipv6.join(', ')],
      ]) {
        const row = node('div', '')
        row.append(node('small', key), node('code', value || '—'))
        block.append(row)
      }
      return block
    }),
  )
  $('capacity').textContent =
    s.files.length +
    ' / 128 files · ' +
    (s.files.reduce((a, f) => a + f.size, 0) / 1048576).toFixed(2) +
    ' / 32 MiB · Storage only'
  if (previous !== JSON.stringify(s.files)) {
    previous = JSON.stringify(s.files)
    drawFiles(s.files)
  }
  $('logs').textContent = s.logs
    .map(
      (e) =>
        new Date(e.time * 1000).toLocaleString() + '  ' + e.level.toUpperCase() + '  ' + e.message,
    )
    .join('\n')
}
let refreshing = false
async function refresh() {
  refreshing = true
  try {
    render(await request('state'))
  } catch {
    $('status').textContent = 'Disconnected'
    $('live').textContent = 'Paused'
    $('jobState').textContent = 'Status unavailable'
    $('start').disabled = $('cancel').disabled = true
    if (!csrf) signedOut()
  } finally {
    refreshing = false
  }
}
async function run(path, data) {
  if (busy) return
  busy = true
  document.querySelector('output').hidden = true
  document.body.inert = true
  try {
    const response = await request(path, data)
    if (path === 'archive/export') await download(response)
    if (path.startsWith('jobs/')) renderJob(response)
    if (path.startsWith('exploit/')) { /* refresh() will pick up exploit state */ }
    if (['logout', 'password'].includes(path)) {
      location.replace(prefix + '/')
      return
    }
    if (['config', 'config/import', 'restore', 'login'].includes(path)) dirty = false
    if (path === 'restore') window.projectsPanel.reset()
    await refresh()
    if (path !== 'login' && !path.startsWith('jobs/') && !path.startsWith('exploit/') && path !== 'archive/export')
      toast('Changes saved')
  } catch (e) {
    if (path === 'archive/export') $('packageStatus').textContent = e.message
    toast(e.message)
  } finally {
    busy = false
    document.body.inert = false
  }
}
$('login').onsubmit = (e) => {
  e.preventDefault()
  run('login', { password: $('pass').value })
  $('pass').value = ''
}
$('exit').onclick = () => run('logout', {})
$('password').onsubmit = (e) => {
  e.preventDefault()
  run('password', { password: $('newpass').value })
  $('newpass').value = ''
}
$('settings').oninput = () => (dirty = true)
$('settings').onsubmit = (e) => {
  e.preventDefault()
  run('config', {
    firmware: $('firmware').value,
    interface: $('network').value,
    check_updates: $('check').checked,
  })
}
$('add').onclick = () => $('file').click()
$('restore').onclick = () => $('backup').click()
for (const id of ['file', 'backup'])
  $(id).onchange = (e) => {
    const file = e.target.files[0]
    if (file && (id === 'file' || confirm('Replace settings, archived files and any included project library with this backup?')))
      run(id === 'file' ? 'upload?name=' + encodeURIComponent(file.name) : 'restore', file)
    e.target.value = ''
  }

$('import').onclick = () => $('settingsFile').click()
$('settingsFile').onchange = (e) => {
  const file = e.target.files[0]
  if (file && confirm('Replace the current settings?')) run('config/import', file)
  e.target.value = ''
}

let activeJob,
  selected = []
function renderJob(job) {
  const active = ['starting', 'running'].includes(job.state)
  activeJob = active ? job.id : null
  $('start').disabled = $('cancel').disabled = false
  $('jobState').textContent = job.state
  $('jobState').dataset.state = job.state
  $('start').hidden = active
  $('cancel').hidden = !active
  $('add').disabled = $('restore').disabled = $('import').disabled = active
  $('settings').querySelector('button').disabled = active
  $('files')
    .querySelectorAll('button')
    .forEach((button) => (button.disabled = active))
  $('progress').value = job.progress
  $('progressText').textContent = job.id
    ? job.progress + '%' + (job.exit_status === null ? '' : ' · Exit ' + job.exit_status)
    : 'No test run yet'
  $('lastLine').textContent = job.output.at(-1) || ''
  $('jobDetails').hidden = !job.id
  const stamp = (value) => (value ? new Date(value * 1000).toLocaleString() : '—')
  $('jobMeta').textContent = [
    job.id,
    'Created ' + stamp(job.created),
    'Started ' + stamp(job.started),
    'Finished ' + stamp(job.finished),
  ].join(' · ')
  $('jobOutput').textContent = job.output.join('\n')
}
$('start').onclick = () => run('jobs/self-test', {})
$('cancel').onclick = () => activeJob && run('jobs/' + activeJob + '/cancel', {})

# ── Exploit control panel ──────────────────────────────────────────
let exploitPolling = null

function exploitActive() {
  return ['starting', 'running'].includes($('exploitState').dataset.state)
}

function renderExploit(s) {
  const e = s.exploit
  const active = ['starting', 'running'].includes(e.state)
  $('exploitState').textContent = e.state
  $('exploitState').dataset.state = e.state
  $('exploitStartForever').disabled = $('exploitStartSingle').disabled = active
  $('exploitStop').hidden = !active
  // Populate interface dropdown from networks
  const names = new Set(s.networks.map((n) => n.name))
  if (s.config.interface) names.add(s.config.interface)
  const current = $('exploitIface').value
  $('exploitIface').replaceChildren(
    ...[...names].sort().map((n) => new Option(n, n)),
  )
  if (current && names.has(current)) $('exploitIface').value = current
  else if (s.config.interface) $('exploitIface').value = s.config.interface
  // Pre-fill firmware from settings if empty
  if (!$('exploitFw').value && s.config.firmware) $('exploitFw').value = s.config.firmware
  // Payload checkboxes — use digest as value, display name
  const payloads = s.files.filter((f) => f.status === 'present')
  const checkedDigests = new Set(
    [...$('exploitPayloads').querySelectorAll('input:checked')].map((i) => i.value),
  )
  $('exploitPayloads').replaceChildren(
    ...payloads.map((f) => {
      const label = node('label', '')
      const box = node('input', '')
      box.type = 'checkbox'
      box.value = f.digest
      box.checked = checkedDigests.has(f.digest)
      label.append(box, node('span', f.name + ' (' + (f.size / 1024).toFixed(0) + ' KiB)'))
      return label
    }),
  )
  if (!payloads.length)
    $('exploitPayloads').textContent = 'No ELF payloads in archive yet.'
  // Output panel
  if (e.state !== 'idle' && e.stdout_tail) {
    $('exploitOutput').hidden = false
    $('exploitStdout').textContent = e.stdout_tail
    $('exploitStderr').textContent = e.stderr_tail || ''
  } else if (e.state === 'idle') {
    $('exploitOutput').hidden = true
  }
}

function exploitBody() {
  const sends = [...$('exploitPayloads').querySelectorAll('input:checked')].map((i) => i.value)
  return {
    firmware: $('exploitFw').value,
    interface: $('exploitIface').value,
    payload: $('exploitPayload').value || 'relapse',
    ra_interval: parseInt($('exploitRaInterval').value) || 4,
    ra_dst: $('exploitRaDst').value || 'ff02::1',
    peer_mac: $('exploitPeerMac').value || null,
    kernel_base: $('exploitKernelBase').value || null,
    spray_mode: $('exploitSpray').value || null,
    dry_run: $('exploitDryRun').checked,
    verbose: parseInt($('exploitVerbose').value) || 0,
    send: sends,
  }
}

$('exploitStartForever').onclick = async () => {
  $('exploitNotice').textContent = ''
  try {
    await request('exploit/forever', exploitBody())
    $('exploitNotice').textContent = 'Exploit started in forever mode.'
  } catch (e) {
    $('exploitNotice').textContent = e.message
  }
}

$('exploitStartSingle').onclick = async () => {
  $('exploitNotice').textContent = ''
  try {
    await request('exploit/single', exploitBody())
    $('exploitNotice').textContent = 'Exploit fired (one-shot).'
  } catch (e) {
    $('exploitNotice').textContent = e.message
  }
}

$('exploitStop').onclick = async () => {
  $('exploitNotice').textContent = ''
  try {
    await request('exploit/stop', {})
    $('exploitNotice').textContent = 'Exploit stopped.'
  } catch (e) {
    $('exploitNotice').textContent = e.message
  }
}

function drawFiles(files) {
  const before = selected.length
  selected = selected.filter((f) =>
    files.some((g) => g.name === f.name && g.digest === f.digest && g.status === 'present'),
  )
  if (before !== selected.length) toast('Changed or unavailable files removed from selection')
  $('files').replaceChildren(
    ...files.map((f) => {
      const row = node('div', '')
      const box = node('input', '')
      box.type = 'checkbox'
      box.checked = selected.some((entry) => entry.name === f.name)
      box.disabled = f.status !== 'present'
      box.onchange = () => {
        if (box.checked) selected.push({ name: f.name, size: f.size, digest: f.digest })
        else selected = selected.filter((entry) => entry.name !== f.name)
        drawSelection()
      }
      const label = node('label', '')
      label.append(box, node('b', f.name))
      const del = node('button', 'Delete')
      del.disabled = !!activeJob
      del.onclick = () =>
        confirm('Delete ' + f.name + '?') && run('delete?name=' + encodeURIComponent(f.name), {})
      const info = node(
        'small',
        f.machine
          ? [f.machine, 'ELF' + f.bits, f.endian + ' endian', f.size + ' bytes', f.status].join(
              ' · ',
            )
          : f.status,
      )
      if (!f.machine) info.className = 'warn'
      row.append(item(label, info, del), node('code', 'SHA-256 ' + f.digest))
      return row
    }),
  )
  if (!files.length)
    $('files').replaceChildren(node('p', 'No files yet. Upload an ELF up to 8 MiB to archive it.'))
  drawSelection()
}
function drawSelection() {
  $('selectedCount').textContent = selected.length + ' selected'
  $('export').disabled = $('clear').disabled = !selected.length
  $('selection').replaceChildren(
    ...selected.map((f, index) => {
      const controls = node('div', '')
      for (const direction of [-1, 1]) {
        const target = index + direction
        const button = node('button', direction === 1 ? '↓' : '↑')
        button.setAttribute('aria-label', 'Move ' + f.name + (direction === 1 ? ' down' : ' up'))
        button.disabled = target < 0 || target >= selected.length
        button.onclick = () => {
          selected.splice(target, 0, selected.splice(index, 1)[0])
          drawSelection()
          $('selection').children[target].querySelector('button:not(:disabled)').focus()
        }
        controls.append(button)
      }
      const row = node('div', '')
      row.append(node('span', index + 1 + '. ' + f.name), controls)
      return row
    }),
  )
}
$('clear').onclick = () => {
  selected = []
  drawFiles(JSON.parse(previous))
}
$('export').onclick = () => {
  $('packageStatus').textContent = 'Validating selection…'
  run('archive/export', { files: selected })
}
async function checksum(blob) {
  if (blob.size > 33 * 1024 * 1024) throw Error('File exceeds the maximum export size.')
  if (!window.crypto?.subtle) return window.sha256(await blob.arrayBuffer())
  const bytes = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
  return Array.from(new Uint8Array(bytes), (b) => b.toString(16).padStart(2, '0')).join('')
}
async function download(response) {
  const blob = await response.blob()
  const expected = response.headers.get('X-Package-SHA256')
  if ((await checksum(blob)) !== expected) throw Error('Download blocked. ZIP checksum mismatch.')
  const a = node('a', '')
  a.href = URL.createObjectURL(blob)
  a.download = 'blu-point-files.zip'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
  $('expected').value = expected
  $('verification').textContent = 'Choose the saved copy to check it again.'
  $('packageStatus').textContent = 'ZIP verified · SHA-256 ' + expected
}
$('expected').oninput = () => {
  $('verification').textContent = 'Choose a ZIP to verify.'
}
$('verify').onchange = async (e) => {
  const file = e.target.files[0]
  if (!file) return
  const expected = $('expected').value.trim().toLowerCase()
  const result = $('verification')
  e.target.value = ''
  try {
    if (!/^[0-9a-f]{64}$/.test(expected)) throw Error('Enter the expected SHA-256 first.')
    result.textContent = 'Checking…'
    result.textContent =
      (await checksum(file)) === expected
        ? 'Verified · SHA-256 matches'
        : 'Checksum mismatch · discard this copy'
  } catch (error) {
    result.textContent = error.message
  }
}
refresh()
let last = Date.now()
setInterval(() => {
  if (
    csrf &&
    !busy &&
    !refreshing &&
    !document.hidden &&
    (activeJob || exploitActive() || Date.now() - last >= 3000)
  ) {
    last = Date.now()
    refresh()
  }
}, 400)
