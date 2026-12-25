// Apply the saved preference before the first paint.
(() => {
  const key = 'rankings-theme';
  const labels = document.currentScript?.dataset;
  const system = matchMedia('(prefers-color-scheme: dark)');
  let preference = 'system';
  try {
    const saved = localStorage.getItem(key);
    if (saved === 'light' || saved === 'dark') preference = saved;
  } catch { /* Storage may be disabled. */ }

  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'theme-toggle';
  const sun = '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>';
  const moon = '<path d="M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z"/>';

  function apply() {
    const theme = preference === 'system' ? (system.matches ? 'dark' : 'light') : preference;
    document.documentElement.style.colorScheme = theme;
    const dark = theme === 'dark';
    button.title = dark ? labels?.lightLabel || 'Switch to light mode'
      : labels?.darkLabel || 'Switch to dark mode';
    button.setAttribute('aria-label', button.title);
    button.innerHTML = `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24"
      fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${dark ? sun : moon}</svg>`;
    for (const meta of document.querySelectorAll('meta[name="theme-color"]')) {
      meta.dataset.scheme ||= meta.media;
      meta.media = meta.dataset.scheme.includes(theme) ? 'all' : 'not all';
    }
  }
  apply();
  system.addEventListener('change', apply);
  button.onclick = () => {
    const dark = document.documentElement.style.colorScheme !== 'dark';
    preference = dark === system.matches ? 'system' : (dark ? 'dark' : 'light');
    try { localStorage.setItem(key, preference); } catch { /* Use for this page. */ }
    apply();
  };
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelector('.site-header nav')?.append(button);
  });

  // Capture clicks on prerendered institution rows before main.js finishes loading.
  const pendingOpens = [];
  window.__ecePendingOpens = pendingOpens;
  const captureEarlyClick = (e) => {
    if (window.__eceAppBound) {
      document.removeEventListener('click', captureEarlyClick);
      return;
    }
    const btn = e.target?.closest?.('#ranking-body button.inst[data-id]');
    if (!btn) return;
    const id = btn.dataset.id;
    const idx = pendingOpens.indexOf(id);
    const open = idx < 0;
    if (open) pendingOpens.push(id);
    else pendingOpens.splice(idx, 1);
    btn.setAttribute('aria-expanded', String(open));
    const tri = btn.querySelector('.tri');
    if (tri) tri.textContent = open ? '▾' : '▸';
    btn.closest('tr')?.classList.toggle('open', open);
  };
  document.addEventListener('click', captureEarlyClick);
})();
