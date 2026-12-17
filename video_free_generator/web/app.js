// Private phone page: one prompt in, one shareable MP4 out.
const $ = (id) => document.getElementById(id);
const SAVED = 'vfg-last-job';

function remember(value) {
  try {
    if (value) localStorage.setItem(SAVED, value);
    else localStorage.removeItem(SAVED);
  } catch { /* Private browsing: the page still works without resuming. */ }
}

function recall() {
  try { return localStorage.getItem(SAVED); } catch { return null; }
}

// Sign-in page: show or hide the password.
const reveal = $('reveal');
if (reveal) {
  const field = $('current-password');
  reveal.addEventListener('click', () => {
    const show = field.type === 'password';
    field.type = show ? 'text' : 'password';
    reveal.textContent = show ? 'Ocultar' : 'Mostrar';
    reveal.setAttribute('aria-pressed', String(show));
    field.focus();
  });
}

// Install button, only where the browser can really install the app.
const installButton = $('install');
if (installButton) {
  const installStatus = $('install-status');
  const supportsWebInstall = typeof Navigator.prototype.install === 'function';
  let deferredPrompt;
  if (supportsWebInstall) installButton.hidden = false;
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    deferredPrompt = event;
    if (!supportsWebInstall) installButton.hidden = false;
  });
  installButton.addEventListener('click', async () => {
    if (installButton.getAttribute('aria-disabled') === 'true') return;
    installButton.setAttribute('aria-disabled', 'true');
    try {
      if (supportsWebInstall) {
        await navigator.install();
        installButton.hidden = true;
        installStatus.textContent = 'App instalada.';
      } else if (deferredPrompt) {
        const promptEvent = deferredPrompt;
        deferredPrompt = undefined;
        await promptEvent.prompt();
        const { outcome } = await promptEvent.userChoice;
        installStatus.textContent = outcome === 'accepted' ? 'App instalada.' : 'Instalación cancelada.';
        if (!deferredPrompt) installButton.hidden = true;
      }
    } catch (error) {
      installStatus.textContent = error.name === 'AbortError'
        ? 'Instalación cancelada.' : 'No se pudo instalar desde aquí.';
    } finally {
      installButton.removeAttribute('aria-disabled');
    }
  });
}

const form = $('create');
if (form) {
  // Example ideas fill the prompt in one tap (shown only once the script runs).
  const examples = $('examples');
  examples.hidden = false;
  examples.addEventListener('click', (event) => {
    const chip = event.target.closest('[data-idea]');
    if (!chip) return;
    const prompt = $('prompt');
    prompt.value = chip.dataset.idea;
    prompt.focus();
  });
  const result = $('result');
  const status = $('status');
  const elapsed = $('elapsed');
  const progress = $('progress');
  const player = $('player');
  const actions = $('actions');
  const share = $('share');
  const download = $('download');
  const generate = $('generate');
  let timer;
  let shareFile;

  // The status line is read aloud on every change, so it only gets real news;
  // the running clock sits next to it, outside the live region.
  function say(text) {
    if (status.textContent !== text) status.textContent = text;
  }

  function clock(seconds) {
    elapsed.textContent = seconds === undefined
      ? '' : `(${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')})`;
  }

  function busy(on) {
    generate.disabled = on;
    generate.textContent = on ? 'Generando…' : 'Generar vídeo';
  }

  function reset() {
    clearTimeout(timer);
    shareFile = undefined;
    clock();
    player.hidden = true;
    player.removeAttribute('src');
    player.removeAttribute('poster');
    player.load();
    actions.hidden = true;
    share.hidden = true;
    $('credits').hidden = true;
    $('credit-list').replaceChildren();
    $('pexels').hidden = true;
  }

  function showCredits(credits) {
    const list = $('credit-list');
    let pexels = false;
    for (const item of credits || []) {
      const li = document.createElement('li');
      if (item.type === 'footage') {
        pexels ||= item.provider === 'pexels';
        const link = document.createElement('a');
        link.textContent = item.title || 'Vídeo';
        if (item.source_url) {
          link.href = item.source_url;
          link.rel = 'noopener noreferrer';
          link.target = '_blank';
        }
        li.append(`Escena ${item.scene}: `, link, ` · ${item.creator || 'autor desconocido'} · ${item.license || ''}`);
      } else {
        li.textContent = `Escena ${item.scene}: gráficos animados originales`;
      }
      list.append(li);
    }
    $('pexels').hidden = !pexels;
    $('credits').hidden = !list.children.length;
  }

  async function prepareShare(url) {
    // Fetch the file ahead of time: sharing must start inside the tap that asks for it.
    if (!navigator.canShare) return;
    try {
      const response = await fetch(url, { credentials: 'same-origin' });
      if (!response.ok) return;
      const file = new File([await response.blob()], 'video.mp4', { type: 'video/mp4' });
      if (navigator.canShare({ files: [file] })) {
        shareFile = file;
        share.hidden = false;
      }
    } catch { /* Download stays available. */ }
  }

  function finished(job) {
    progress.hidden = true;
    busy(false);
    clock();
    say(job.simplified
      ? `${job.message} No entendí todo el texto, así que lo hice con estas palabras: ${job.simplified.split(', ').join(' · ')}.`
      : job.message);
    player.poster = job.files['poster.jpg'];
    player.src = job.files['web.mp4'];
    player.hidden = false;
    download.href = job.files['web.mp4'];
    actions.hidden = false;
    showCredits(job.credits);
    prepareShare(job.files['web.mp4']);
  }

  async function poll(jobId, started) {
    try {
      const response = await fetch(`/api/videos/${encodeURIComponent(jobId)}`, { credentials: 'same-origin' });
      if (response.status === 401) { location.reload(); return; }
      const job = await response.json();
      if (!response.ok) {
        remember(null);
        progress.hidden = true;
        busy(false);
        clock();
        say(job.error || 'No se encontró el vídeo.');
        return;
      }
      if (job.state === 'done') { finished(job); return; }
      if (job.state === 'error') {
        remember(null);
        progress.hidden = true;
        busy(false);
        clock();
        say(job.message);
        return;
      }
      say(job.message);
      clock(Math.round((Date.now() - started) / 1000));
    } catch {
      say('Sin conexión. Reintentando…');
    }
    timer = setTimeout(() => poll(jobId, started), 2500);
  }

  function follow(jobId) {
    reset();
    result.hidden = false;
    progress.hidden = false;
    busy(true);
    say('Enviando…');
    poll(jobId, Date.now());
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (generate.disabled) return;
    const data = new FormData(form);
    reset();
    result.hidden = false;
    progress.hidden = false;
    busy(true);
    say('Enviando…');
    try {
      const response = await fetch('/api/videos', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt: data.get('prompt'),
          format: data.get('format'),
          duration: Number(data.get('duration')),
          music: $('music').checked,
          request_id: crypto.randomUUID(),
        }),
      });
      if (response.status === 401) { location.reload(); return; }
      const job = await response.json();
      if (!response.ok) throw new Error(job.error || 'No se pudo empezar el vídeo.');
      remember(job.job_id);
      result.scrollIntoView({ behavior: 'smooth', block: 'start' });
      follow(job.job_id);
    } catch (error) {
      progress.hidden = true;
      busy(false);
      say(error.message || 'No se pudo empezar el vídeo.');
    }
  });

  share.addEventListener('click', async () => {
    if (!shareFile) return;
    try {
      await navigator.share({ files: [shareFile], title: 'Vídeo' });
    } catch (error) {
      if (error.name !== 'AbortError') say('No se pudo compartir. Usa Descargar.');
    }
  });

  $('again').addEventListener('click', () => {
    remember(null);
    reset();
    result.hidden = true;
    $('prompt').focus();
  });

  // Coming back after switching apps: pick up the last video if it still exists.
  const last = recall();
  if (last) follow(last);
}
