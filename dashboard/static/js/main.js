/* ═══════════════════════════════════════════════════════════════════════════ */
/*  GalixMix Dashboard — Main JS                                              */
/* ═══════════════════════════════════════════════════════════════════════════ */

// ── Enhanced Starfield + Shooting Stars ──────────────────────────────────────
(function initStarfield() {
  const canvas = document.getElementById('starfield');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');

  let stars = [], shooters = [], nebulaDust = [];
  let W, H, mouse = { x: 0, y: 0 };

  function resize() {
    W = canvas.width  = window.innerWidth;
    H = canvas.height = window.innerHeight;
  }

  function mkStar() {
    return {
      x: Math.random() * W,
      y: Math.random() * H,
      r: Math.random() * 1.6 + 0.2,
      a: Math.random() * 0.8 + 0.2,
      speed: Math.random() * 0.005 + 0.001,
      twinkle: Math.random() * Math.PI * 2,
      hue: 200 + Math.random() * 120,
    };
  }

  function mkShooter() {
    const side = Math.random();
    return {
      x: side < 0.5 ? -20 : Math.random() * W,
      y: side < 0.5 ? Math.random() * H * 0.5 : -20,
      len: Math.random() * 120 + 60,
      speed: Math.random() * 12 + 8,
      angle: Math.PI / 4 + (Math.random() - 0.5) * 0.5,
      alpha: 1,
      hue: Math.random() < 0.3 ? 300 : 200 + Math.random() * 60,
      life: 1,
    };
  }

  function mkDust() {
    return {
      x: Math.random() * W,
      y: Math.random() * H,
      r: Math.random() * 60 + 20,
      a: Math.random() * 0.04 + 0.01,
      hue: 260 + Math.random() * 80,
      drift: (Math.random() - 0.5) * 0.1,
    };
  }

  function init() {
    resize();
    stars      = Array.from({ length: 350 }, mkStar);
    nebulaDust = Array.from({ length: 20 },  mkDust);
  }

  let lastShot = 0;
  function maybeShoot(t) {
    // Keep the sky active: a new streak every 0.8–1.8s, with occasional pairs.
    if (t - lastShot > (Math.random() * 1000 + 800)) {
      const burst = Math.random() < 0.35 ? 2 : 1;
      for (let i = 0; i < burst; i++) shooters.push(mkShooter());
      lastShot = t;
    }
  }

  function draw(ts) {
    ctx.clearRect(0, 0, W, H);
    const t = ts / 1000;

    // Nebula dust clouds
    nebulaDust.forEach(d => {
      const grd = ctx.createRadialGradient(d.x, d.y, 0, d.x, d.y, d.r);
      grd.addColorStop(0, `hsla(${d.hue},80%,60%,${d.a})`);
      grd.addColorStop(1, 'transparent');
      ctx.beginPath();
      ctx.arc(d.x, d.y, d.r, 0, Math.PI * 2);
      ctx.fillStyle = grd;
      ctx.fill();
      d.x += d.drift;
      if (d.x > W + d.r) d.x = -d.r;
      if (d.x < -d.r) d.x = W + d.r;
    });

    // Stars with parallax
    const px = (mouse.x / W - 0.5) * 4;
    const py = (mouse.y / H - 0.5) * 4;
    stars.forEach(s => {
      const alpha = 0.4 + 0.6 * Math.abs(Math.sin(t * s.speed * 20 + s.twinkle));
      ctx.beginPath();
      ctx.arc(s.x + px * s.r, s.y + py * s.r, s.r, 0, Math.PI * 2);
      ctx.fillStyle = `hsla(${s.hue}, 70%, 92%, ${alpha * s.a})`;
      ctx.fill();
    });

    // Shooting stars
    maybeShoot(ts);
    shooters = shooters.filter(s => s.life > 0);
    shooters.forEach(s => {
      const ex = s.x + Math.cos(s.angle) * s.len * s.life;
      const ey = s.y + Math.sin(s.angle) * s.len * s.life;
      const grd = ctx.createLinearGradient(s.x, s.y, ex, ey);
      grd.addColorStop(0, `hsla(${s.hue},90%,95%,0)`);
      grd.addColorStop(0.3, `hsla(${s.hue},90%,95%,${s.alpha * 0.5})`);
      grd.addColorStop(1, `hsla(${s.hue},90%,98%,${s.alpha})`);
      ctx.beginPath();
      ctx.moveTo(s.x, s.y);
      ctx.lineTo(ex, ey);
      ctx.strokeStyle = grd;
      ctx.lineWidth = 2;
      ctx.stroke();
      // Head glow
      ctx.beginPath();
      ctx.arc(ex, ey, 2, 0, Math.PI * 2);
      ctx.fillStyle = `hsla(${s.hue},90%,98%,${s.alpha})`;
      ctx.fill();
      s.x += Math.cos(s.angle) * s.speed;
      s.y += Math.sin(s.angle) * s.speed;
      s.life -= 0.018;
      s.alpha = s.life;
    });

    requestAnimationFrame(draw);
  }

  window.addEventListener('resize', resize);
  window.addEventListener('mousemove', e => { mouse.x = e.clientX; mouse.y = e.clientY; });
  init();
  requestAnimationFrame(draw);
})();

// ── Cursor trail ─────────────────────────────────────────────────────────────
(function initCursorTrail() {
  if (window.matchMedia('(pointer: coarse)').matches) return; // skip on touch
  const trail = [];
  const MAX = 18;

  for (let i = 0; i < MAX; i++) {
    const dot = document.createElement('div');
    dot.style.cssText = `
      position:fixed; pointer-events:none; border-radius:50%; z-index:9999;
      background:radial-gradient(circle, rgba(200,80,255,0.8), transparent);
      transform:translate(-50%,-50%); transition:none;
    `;
    document.body.appendChild(dot);
    trail.push({ el: dot, x: 0, y: 0 });
  }

  let mx = 0, my = 0;
  window.addEventListener('mousemove', e => { mx = e.clientX; my = e.clientY; });

  function animTrail() {
    let x = mx, y = my;
    trail.forEach((t, i) => {
      const size = (MAX - i) * 1.1;
      const alpha = (MAX - i) / MAX * 0.5;
      t.el.style.width  = size + 'px';
      t.el.style.height = size + 'px';
      t.el.style.left   = x + 'px';
      t.el.style.top    = y + 'px';
      t.el.style.opacity = alpha;
      const nx = x + (t.x - x) * 0.35;
      const ny = y + (t.y - y) * 0.35;
      t.x = nx; t.y = ny;
      x = t.x; y = t.y;
    });
    requestAnimationFrame(animTrail);
  }
  animTrail();
})();

// ── Scroll-reveal (landing feature cards) ────────────────────────────────────
(function initScrollReveal() {
  const els = document.querySelectorAll('.gm-feature-card, .gm-stat, .gm-features-title, .gm-tagline');
  if (!els.length) return;

  const io = new IntersectionObserver(entries => {
    entries.forEach(e => {
      if (e.isIntersecting) {
        e.target.classList.add('revealed');
        io.unobserve(e.target);
      }
    });
  }, { threshold: 0.15 });

  els.forEach((el, i) => {
    el.style.cssText += `
      opacity:0;
      transform:translateY(30px);
      transition:opacity 0.6s ease ${i * 0.07}s, transform 0.6s ease ${i * 0.07}s;
    `;
    io.observe(el);
  });

  document.head.insertAdjacentHTML('beforeend',
    '<style>.revealed{opacity:1!important;transform:none!important;}</style>'
  );
})();

// ── Animated number counters ─────────────────────────────────────────────────
(function initCounters() {
  const els = document.querySelectorAll('[data-count]');
  if (!els.length) return;

  const io = new IntersectionObserver(entries => {
    entries.forEach(e => {
      if (!e.isIntersecting) return;
      const el = e.target;
      const target = +el.dataset.count;
      const suffix = el.dataset.suffix || '';
      let start = 0;
      const dur = 1800;
      const t0 = performance.now();
      const step = ts => {
        const p = Math.min((ts - t0) / dur, 1);
        const ease = 1 - Math.pow(1 - p, 3);
        el.textContent = Math.round(ease * target) + suffix;
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
      io.unobserve(el);
    });
  }, { threshold: 0.5 });

  els.forEach(el => io.observe(el));
})();

// ── Warp-speed on login button hover ─────────────────────────────────────────
(function initWarpButton() {
  const btn = document.querySelector('.gm-btn-primary');
  if (!btn) return;
  btn.addEventListener('mouseenter', () => {
    document.dispatchEvent(new CustomEvent('warp-start'));
  });
  btn.addEventListener('mouseleave', () => {
    document.dispatchEvent(new CustomEvent('warp-end'));
  });
})();

// ── Music Player ──────────────────────────────────────────────────────────────
(function initMusicPlayer() {
  const player    = document.getElementById('music-player');
  if (!player) return;

  const icon      = document.getElementById('mp-icon');
  const trackEl   = document.getElementById('mp-track');
  const playPause = document.getElementById('mp-playpause');
  const skipBtn   = document.getElementById('mp-skip');
  const closeBtn  = document.getElementById('mp-close');

  let ytPlayer  = null;
  let queue     = [];
  let started   = false;
  let paused    = false;

  // Fetch shuffled video IDs immediately on load
  const videosPromise = fetch('/api/random-music')
    .then(r => r.ok ? r.json() : null)
    .then(data => (data && data.video_ids) ? data.video_ids : [])
    .catch(() => []);

  function setTrack(title) {
    trackEl.textContent = title || 'Loading…';
  }

  function setPlaying(isPlaying) {
    paused = !isPlaying;
    playPause.textContent = isPlaying ? '⏸' : '▶';
    playPause.title       = isPlaying ? 'Pause' : 'Play';
    icon.classList.toggle('playing', isPlaying);
  }

  function tryNext() {
    if (!queue.length) return;
    const vid = queue.shift();
    setTrack('Loading…');

    if (ytPlayer) {
      ytPlayer.loadVideoById(vid);
    } else {
      const create = () => {
        ytPlayer = new YT.Player('mp-iframe', {
          videoId: vid,
          width: 200, height: 200,
          playerVars: { autoplay: 1, controls: 0, rel: 0, modestbranding: 1, playsinline: 1 },
          events: {
            onReady: e => { e.target.playVideo(); },
            onStateChange: e => {
              if (e.data === YT.PlayerState.PLAYING) {
                setPlaying(true);
                const info = ytPlayer.getVideoData();
                setTrack(info && info.title ? info.title : 'Now Playing');
              } else if (e.data === YT.PlayerState.PAUSED) {
                setPlaying(false);
              } else if (e.data === YT.PlayerState.ENDED) {
                tryNext();
              }
            },
            onError: e => {
              if ([100, 101, 150].includes(e.data)) tryNext();
            },
          },
        });
      };

      // YT API is loaded eagerly in base.html — should always be ready
      if (window.YT && window.YT.Player) {
        create();
      } else {
        // Fallback: wait for API if page loaded faster than the script
        window.onYouTubeIframeAPIReady = create;
      }
    }
  }

  async function startMusic() {
    if (started) return;
    started = true;
    setTrack('Loading…');
    queue = await videosPromise;
    tryNext();
  }

  playPause.addEventListener('click', async e => {
    e.stopPropagation();
    if (!started) { await startMusic(); return; }
    if (!ytPlayer) return;
    paused ? ytPlayer.playVideo() : ytPlayer.pauseVideo();
  });

  skipBtn.addEventListener('click', e => {
    e.stopPropagation();
    if (!started) { startMusic(); return; }
    tryNext();
  });

  closeBtn.addEventListener('click', e => {
    e.stopPropagation();
    if (ytPlayer) ytPlayer.stopVideo();
    player.style.transform = 'translateY(200%)';
    player.style.opacity = '0';
    setTimeout(() => player.style.display = 'none', 400);
  });
})();

// ── Toast system ─────────────────────────────────────────────────────────────
const Toast = {
  container: null,

  init() {
    this.container = document.getElementById('toast-container');
    if (!this.container) {
      this.container = document.createElement('div');
      this.container.id = 'toast-container';
      this.container.className = 'toast-container';
      document.body.appendChild(this.container);
    }
  },

  show(message, type = 'info', duration = 3500) {
    if (!this.container) this.init();
    const icons = { success: '✅', error: '❌', info: 'ℹ️' };
    const el = document.createElement('div');
    el.className = `toast toast-${type}`;
    el.innerHTML = `<span>${icons[type] || '•'}</span><span>${message}</span>`;
    el.onclick = () => el.remove();
    this.container.appendChild(el);
    setTimeout(() => el.remove(), duration);
  },

  success: (m, d) => Toast.show(m, 'success', d),
  error:   (m, d) => Toast.show(m, 'error', d),
  info:    (m, d) => Toast.show(m, 'info', d),
};

// ── Tab navigation ────────────────────────────────────────────────────────────
function initTabs() {
  const items = document.querySelectorAll('[data-tab-target]');
  const panes = document.querySelectorAll('.tab-pane');

  function activate(target) {
    panes.forEach(p => p.classList.remove('active'));
    items.forEach(i => i.classList.remove('active'));
    const pane = document.getElementById('tab-' + target);
    if (pane) pane.classList.add('active');
    items.forEach(i => { if (i.dataset.tabTarget === target) i.classList.add('active'); });
    history.replaceState(null, '', '#' + target);
  }

  items.forEach(item => {
    item.addEventListener('click', e => {
      e.preventDefault();
      activate(item.dataset.tabTarget);
    });
  });

  const hash = location.hash.slice(1);
  const first = items[0];
  if (hash && document.getElementById('tab-' + hash)) {
    activate(hash);
  } else if (first) {
    activate(first.dataset.tabTarget);
  }
}

// ── API save helper ───────────────────────────────────────────────────────────
async function apiSave(url, data, btn) {
  const label = btn ? btn.innerHTML : '';
  if (btn) { btn.disabled = true; btn.innerHTML = '⏳ Saving…'; }

  try {
    const resp = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    const json = await resp.json();
    if (resp.ok && json.ok) {
      Toast.success('Settings saved!');
    } else {
      Toast.error(json.error || 'Save failed.');
    }
  } catch (err) {
    Toast.error('Network error: ' + err.message);
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = label; }
  }
}

// ── Multi-select role/channel picker ─────────────────────────────────────────
function initMultiSelect(containerId, sourceSelectId) {
  const container = document.getElementById(containerId);
  const source    = document.getElementById(sourceSelectId);
  if (!container || !source) return;

  const hidden = document.createElement('input');
  hidden.type = 'hidden';
  hidden.name = container.dataset.name;
  container.parentNode.insertBefore(hidden, container.nextSibling);

  let selected = JSON.parse(container.dataset.selected || '[]').map(String);

  function render() {
    container.innerHTML = '';
    selected.forEach(id => {
      const opt = [...source.options].find(o => o.value === id);
      if (!opt) return;
      const chip = document.createElement('span');
      chip.className = 'chip';
      chip.innerHTML = `${opt.text} <span class="chip-remove" data-id="${id}">✕</span>`;
      container.appendChild(chip);
    });
    const sel = document.createElement('select');
    sel.style.cssText = 'background:transparent;border:none;color:var(--text-muted);font-size:0.8rem;cursor:pointer;max-width:120px;';
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = '+ Add…';
    sel.appendChild(placeholder);
    [...source.options].forEach(o => {
      if (o.value && !selected.includes(o.value)) {
        const clone = o.cloneNode(true);
        clone.style.background = 'var(--space-mid)';
        sel.appendChild(clone);
      }
    });
    sel.onchange = () => {
      if (sel.value) { selected.push(sel.value); render(); }
    };
    container.appendChild(sel);
    hidden.value = JSON.stringify(selected);
  }

  container.addEventListener('click', e => {
    const btn = e.target.closest('.chip-remove');
    if (btn) {
      selected = selected.filter(id => id !== btn.dataset.id);
      render();
    }
  });

  render();
}

// ── Embed color picker sync ───────────────────────────────────────────────────
function initColorSync(colorInputId, textInputId) {
  const colorPicker = document.getElementById(colorInputId);
  const textInput   = document.getElementById(textInputId);
  if (!colorPicker || !textInput) return;

  colorPicker.addEventListener('input', () => { textInput.value = colorPicker.value; });
  textInput.addEventListener('input', () => {
    const v = textInput.value;
    if (/^#[0-9a-fA-F]{6}$/.test(v)) colorPicker.value = v;
  });
}

function guildRedirect(select) {
  const val = select.value;
  if (val) window.location.href = val;
}

// ── Init ──────────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  Toast.init();
  initTabs();

  document.querySelectorAll('form[data-api-url]').forEach(form => {
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const url = form.dataset.apiUrl;
      const btn = form.querySelector('[type=submit]');
      const data = collectFormData(form);
      await apiSave(url, data, btn);
    });
  });

  document.querySelectorAll('[data-multi-select]').forEach(el => {
    initMultiSelect(el.id, el.dataset.multiSelect);
  });

  document.querySelectorAll('[data-color-sync]').forEach(el => {
    initColorSync(el.id, el.dataset.colorSync);
  });
});

// ── Collect form data ─────────────────────────────────────────────────────────
function collectFormData(form) {
  const data = {};
  const fd = new FormData(form);
  for (const [key, value] of fd.entries()) {
    if (data[key] !== undefined) {
      if (!Array.isArray(data[key])) data[key] = [data[key]];
      data[key].push(value);
    } else {
      data[key] = value;
    }
  }
  form.querySelectorAll('input[type=hidden]').forEach(inp => {
    try { const p = JSON.parse(inp.value); data[inp.name] = p; } catch (_) {}
  });
  form.querySelectorAll('input[type=checkbox]').forEach(cb => { data[cb.name] = cb.checked; });
  form.querySelectorAll('input[type=number]').forEach(inp => {
    if (inp.value !== '') data[inp.name] = Number(inp.value);
  });
  form.querySelectorAll('select').forEach(sel => {
    if (sel.value === '') data[sel.name] = null;
    else if (sel.value) data[sel.name] = sel.value;
  });
  return data;
}

function confirmAction(message, callback) {
  if (confirm(message)) callback();
}
