// The theme toggle and the copy buttons. Handlers are bound here rather than written inline, so
// the page runs under a policy of script-src 'self'.
;(function () {
  var root = document.documentElement
  document.querySelectorAll('[data-theme-toggle]').forEach(function (button) {
    button.addEventListener('click', function () {
      var dark = root.classList.toggle('dark')
      showView(current)
      try {
        localStorage.codeFactoryTheme = dark ? 'dark' : 'light'
      } catch {
        // without storage the choice lasts for this page only
      }
    })
  })

  var preview = document.querySelector('dialog.preview')
  var current = document.querySelector('[data-view][aria-current]')
  function showView(view) {
    current.removeAttribute('aria-current')
    current = view
    view.setAttribute('aria-current', 'true')
    var url = root.classList.contains('dark') ? view.dataset.dark : view.href
    document.querySelectorAll('[data-preview]').forEach(function (link) {
      link.href = url
    })
    document.querySelector('.screen').setAttribute('aria-label', 'Enlarge sample ' + view.dataset.view)
    document.querySelectorAll('.screen img, .preview img').forEach(function (image) {
      image.src = url
      image.alt = view.dataset.description
    })
    preview.querySelector('strong').textContent = view.dataset.view
  }
  document.querySelectorAll('[data-view]').forEach(function (view) {
    view.addEventListener('click', function (event) {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
      event.preventDefault()
      showView(view)
    })
  })
  showView(current)
  if (preview && preview.showModal) {
    document.querySelectorAll('[data-preview]').forEach(function (link) {
      link.addEventListener('click', function (event) {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
        event.preventDefault()
        preview.showModal()
      })
    })
  }

  var loop = document.querySelector('.loop-art')
  if (loop && 'IntersectionObserver' in window) {
    var observer = new IntersectionObserver(function (entries) {
      loop.classList.toggle('running', entries[0].intersectionRatio >= 0.65)
    }, { threshold: 0.65 })
    observer.observe(loop)
  }

  var play = document.querySelector('[data-play]')
  var stages = Array.from(document.querySelectorAll('.step input'))
  var timer
  function pause() {
    clearInterval(timer)
    timer = null
    play.textContent = stages.at(-1).checked ? 'Replay' : 'Play'
    play.dataset.state = stages.at(-1).checked ? 'replay' : 'idle'
  }
  play.hidden = false
  stages.forEach(function (stage) {
    stage.addEventListener('click', pause)
    stage.addEventListener('change', pause)
  })
  play.addEventListener('click', function () {
    if (timer) return pause()
    if (stages.at(-1).checked) stages[0].checked = true
    play.textContent = 'Pause'
    play.dataset.state = 'playing'
    timer = setInterval(function () {
      var index = stages.findIndex(function (stage) { return stage.checked })
      if (index < stages.length - 1) stages[index + 1].checked = true
      if (stages.at(-1).checked) pause()
    }, 6000)
  })

  if (!navigator.clipboard) return
  function enableCopy() {
    document.querySelectorAll('[data-copy]').forEach(function (button) {
      button.hidden = false
    })
  }
  enableCopy()
  document.addEventListener('htmx:afterSwap', enableCopy)
  document.addEventListener('click', function (event) {
    var button = event.target.closest('[data-copy]')
    if (!button) return
    var snippet = button.closest('[data-snippet]')
    var source = snippet.querySelector('[data-install]')
    var status = snippet.querySelector('[data-copy-status]')
    navigator.clipboard.writeText(source.textContent.trimEnd()).then(
      function () { status.textContent = 'Copied' },
      function () {
        var selection = window.getSelection()
        if (selection) selection.selectAllChildren(source)
        status.textContent = 'Copy manually'
      },
    )
  })
})()
