window.projectsPanel = (() => {
  const endpoint = (id) => 'projects/' + id
  const date = (seconds) => new Date(seconds * 1000).toLocaleString()
  const notice = (message) => ($('projectNotice').textContent = message)
  let initialized = false,
    selected,
    script,
    watching,
    polling,
    generation = 0,
    currentInterface = ''

  function action(fn) {
    return async (event) => {
      const control = event?.currentTarget
      if (control) control.disabled = true
      notice('')
      try {
        await fn(event)
      } catch (error) {
        notice(error.message)
        toast(error.message)
      } finally {
        if (control) control.disabled = false
      }
    }
  }

  function closeProject() {
    generation++
    selected = script = null
    $('inspector').hidden = $('launch').hidden = true
    $('source').textContent = ''
    $('arguments').value = '[]'
    $('environment').value = '{}'
    $('tree').replaceChildren()
  }

  async function library() {
    const items = await request('projects')
    $('library').replaceChildren(
      ...items.map((p) => {
        const open = node('button', p.name)
        open.disabled = !p.valid
        open.onclick = action(() => (selected === p.id ? closeProject() : inspect(p.id)))
        const details = node(
          'small',
          [
            p.valid ? 'Validated' : 'Integrity failed',
            p.count + ' files',
            (p.size / 1024).toFixed(1) + ' KiB',
            date(p.uploaded),
            p.id.slice(0, 8),
          ].join(' · '),
        )
        const download = node('a', 'Original ZIP ↓')
        download.href = prefix + '/api/' + endpoint(p.id) + '/download'
        const del = node('button', 'Delete project')
        del.onclick = action(async () => {
          if (!confirm('Delete ' + p.name + ' and its dependencies? Run history will remain.'))
            return
          await request(endpoint(p.id), {}, 'DELETE')
          if (selected === p.id) closeProject()
          await library()
        })
        return item(open, details, download, del)
      }),
    )
    if (!items.length)
      $('library').textContent = 'Upload a ZIP containing a Python script to begin.'
  }

  async function inspect(id) {
    closeProject()
    const token = generation
    const p = await request(endpoint(id) + '/tree')
    if (token !== generation) return
    if (!p.valid) throw Error('Project integrity failed')
    selected = id
    $('inspector').hidden = false
    $('projectName').textContent = p.name + ' · ' + p.id.slice(0, 8)
    $('sourceName').textContent = 'Select a file to preview its contents'
    $('dependencyState').textContent = 'Dependencies · ' + p.dependencies
    $('install').hidden = p.dependencies === 'none'
    const folders = new Map([['', $('tree')]])
    function parent(path) {
      return folders.get(path.substring(0, path.lastIndexOf('/')))
    }
    for (const path of p.directories) {
      const folder = node('details', '')
      folder.open = true
      folder.append(node('summary', path.split('/').pop() + '/'))
      parent(path).append(folder)
      folders.set(path, folder)
    }
    for (const path of p.paths) {
      const file = node('button', path.split('/').pop())
      file.title = path
      parent(path).append(file)
      file.onclick = action(async () => {
        const current = ++generation
        script = null
        $('launch').hidden = true
        $('sourceName').textContent = path
        $('source').textContent = 'Reading…'
        for (const el of $('tree').querySelectorAll('button'))
          el.setAttribute('aria-pressed', String(el === file))
        const content = await request(endpoint(id) + '/file?path=' + encodeURIComponent(path))
        if (current !== generation) return
        $('source').textContent = content || '(empty file)'
        if (path.endsWith('.py')) {
          script = path
          $('launch').hidden = false
          syncArgs()
        }
      })
    }
  }

  $('uploadProject').onclick = () => $('projectZip').click()
  $('projectZip').onchange = action(async (e) => {
    const zip = e.target.files[0]
    e.target.value = ''
    if (!zip) return
    notice('Validating ZIP…')
    const p = await request('projects/upload?name=' + encodeURIComponent(zip.name), zip)
    notice('')
    await library()
    await inspect(p.id)
  })
  $('install').onclick = action(async () => {
    const id = selected
    $('dependencyState').textContent = 'Installing bundled wheels…'
    try {
      await request(endpoint(id) + '/dependencies/install', {})
    } finally {
      if (selected === id) await inspect(id)
    }
  })
  $('launch').onsubmit = action(async (event) => {
    event.preventDefault()
    if (!script || $('runScript').disabled) return
    $('runScript').disabled = true
    try {
      const job = await request(endpoint(selected) + '/run', {
        script,
        timeout: Number($('timeout').value),
        args: JSON.parse($('arguments').value),
        env: JSON.parse($('environment').value),
      })
      await history(job.id)
    } finally {
      $('runScript').disabled = false
    }
  })

  async function display(id) {
    watching = id
    $('result').hidden = !id
    if (!id) return
    const r = await request('runs/' + id)
    if (watching !== id) return
    const active = !r.finished
    const duration = r.started ? Math.max(0, (r.finished || Date.now() / 1000) - r.started) : 0
    $('executionState').textContent = [r.state, r.project, r.script].join(' · ')
    $('executionInfo').textContent = [
      r.id,
      'PID ' + (r.pid ?? '—'),
      r.started ? date(r.started) : active ? 'Waiting' : 'Did not start',
      duration.toFixed(1) + ' s',
      'Exit ' + (r.exit_code ?? '—'),
      r.error,
    ]
      .filter(Boolean)
      .join(' · ')
    $('stopRun').hidden = !active
    for (const key of ['stdout', 'stderr']) {
      $(key).textContent = r[key] + (r[key + '_truncated'] ? '\n[output limit reached]' : '')
    }
    if ($('runList').value === id) $('runList').selectedOptions[0].textContent = label(r)
    if (!active) watching = null
  }
  function label(r) {
    return [date(r.created), r.project, r.script, r.state, r.id.slice(0, 8)].join(' · ')
  }
  async function history(id) {
    const jobs = await request('runs')
    const list = $('runList')
    list.replaceChildren(...jobs.map((r) => new Option(label(r), r.id)))
    if (!jobs.length) list.add(new Option('No executions yet', ''))
    if (jobs.some((r) => r.id === id)) list.value = id
    await display(list.value)
  }
  $('runList').onchange = action(() => display($('runList').value))
  $('refreshRuns').onclick = action(async () => {
    await history($('runList').value)
    await library()
  })
  $('stopRun').onclick = action(async () => {
    const id = $('runList').value
    await request('runs/' + id + '/cancel', {})
    await history(id)
  })
  $('clearRuns').onclick = action(async () => {
    if (!confirm('Remove all retained execution results and output?')) return
    await request('runs/history', {}, 'DELETE')
    await history()
  })
  setInterval(async () => {
    if (!csrf || !watching || polling || document.hidden) return
    polling = true
    try {
      await display(watching)
    } catch (error) {
      notice(error.message)
      watching = null
    } finally {
      polling = false
    }
  }, 700)

  function syncArgs() {
      if (!script) return
      try {
        const args = JSON.parse($('arguments').value)
        const idx = args.indexOf('--iface')
        if (idx !== -1 && idx + 1 < args.length) {
          args[idx + 1] = currentInterface
        } else if (currentInterface) {
          args.push('--iface', currentInterface)
        }
        $('arguments').value = JSON.stringify(args)
      } catch {
        if (currentInterface) $('arguments').value = JSON.stringify(['--iface', currentInterface])
      }
    }

    return {
    load(s) {
      currentInterface = s.config.interface || ''
      if (initialized) {
        syncArgs()
        return
      }
      initialized = true
      $('pythonVersion').textContent =
        'Python ' +
        s.python +
        ' · Offline · One run at a time · ZIP up to ' +
        s.project_limits.upload / 1048576 +
        ' MiB'
      $('timeout').max = $('timeout').value = s.project_limits.timeout
      action(library)()
      action(() => history())()
    },
    reset() {
      initialized = false
      watching = null
      closeProject()
      for (const id of ['runList', 'library', 'stdout', 'stderr']) $(id).replaceChildren()
      $('result').hidden = true
    },
  }
})()
