// Application bootstrap, theme switcher, sidebar drawer, status bar, and hash router.

import { apiJson, stopPolling, store } from './api.js';
import {
  renderGuideView,
  renderHistoryView,
  renderHomeView,
  renderStatusView,
} from './pages.js';
import { renderSeatingView, restoreSeatingRun } from './seating.js';
import { renderTimetableView, restoreTimetableRun } from './timetable.js';
import { esc, promptLoadSample, showToast } from './ui.js';

const ICON_SUN = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><line x1="12" y1="2.5" x2="12" y2="5"/><line x1="12" y1="19" x2="12" y2="21.5"/><line x1="4.9" y1="4.9" x2="6.7" y2="6.7"/><line x1="17.3" y1="17.3" x2="19.1" y2="19.1"/><line x1="2.5" y1="12" x2="5" y2="12"/><line x1="19" y1="12" x2="21.5" y2="12"/><line x1="4.9" y1="19.1" x2="6.7" y2="17.3"/><line x1="17.3" y1="6.7" x2="19.1" y2="4.9"/></svg>';
const ICON_MOON = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
const ICON_ALERT = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 2.2 18a1.6 1.6 0 0 0 1.4 2.4h16.8a1.6 1.6 0 0 0 1.4-2.4L13.7 3.9a1.6 1.6 0 0 0-2.8 0z"/><line x1="12" y1="9" x2="12" y2="13.5"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>';

function applyTheme(themeName) {
  const root = document.documentElement;
  if (themeName === 'dark') {
    root.setAttribute('data-theme', 'dark');
  } else {
    root.removeAttribute('data-theme');
  }
  localStorage.setItem('sep_theme', themeName);
  document.querySelectorAll('.theme-icon').forEach((el) => {
    el.innerHTML = themeName === 'dark' ? ICON_SUN : ICON_MOON;
  });
  document.querySelectorAll('.theme-label').forEach((el) => {
    el.textContent = themeName === 'dark' ? 'Light mode' : 'Dark mode';
  });
}

function initTheme() {
  const saved = localStorage.getItem('sep_theme');
  const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  applyTheme(saved || (prefersDark ? 'dark' : 'light'));

  document.querySelectorAll('.theme-toggle-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const current = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
      applyTheme(current === 'dark' ? 'light' : 'dark');
    });
  });
}

function initMobileDrawer() {
  const sidebar = document.getElementById('sidebar');
  const backdrop = document.getElementById('sidebar-backdrop');
  const menuBtn = document.getElementById('menu-toggle-btn');
  const closeBtn = document.getElementById('sidebar-close-btn');

  const closeDrawer = () => {
    sidebar.classList.remove('open');
    backdrop.hidden = true;
    menuBtn.setAttribute('aria-expanded', 'false');
  };

  menuBtn.addEventListener('click', () => {
    sidebar.classList.add('open');
    backdrop.hidden = false;
    menuBtn.setAttribute('aria-expanded', 'true');
  });
  closeBtn.addEventListener('click', closeDrawer);
  backdrop.addEventListener('click', closeDrawer);
  document.querySelectorAll('.nav-link').forEach((link) => {
    link.addEventListener('click', closeDrawer);
  });
}

function updateStatusBar(status) {
  if (!status) return;
  store.status = status;
  const bar = document.getElementById('status-bar');
  const workerPill = document.getElementById('status-worker-pill');
  const runPill = document.getElementById('status-run-pill');
  const samplePill = document.getElementById('status-sample-pill');

  const health = status.worker_health || {};
  const showWorkerAlert = health.healthy === false;
  if (showWorkerAlert) {
    workerPill.hidden = false;
    workerPill.innerHTML = `${ICON_ALERT} Worker: ${esc(health.status || 'unhealthy')} — View System Status`;
  } else {
    workerPill.hidden = true;
  }

  const pageJob =
    (store.route === 'timetable' && store.tt.job) ||
    (store.route === 'seating' && store.se.job) ||
    null;
  const pageJobActive =
    pageJob && (pageJob.status === 'pending' || pageJob.status === 'running')
      ? pageJob.run_id
      : null;
  const activeRun = pageJobActive || health.current_run_id || null;
  const showActiveRun = Boolean(activeRun);
  if (showActiveRun) {
    runPill.hidden = false;
    runPill.textContent = `Active run: ${activeRun}`;
  } else {
    runPill.hidden = true;
  }

  const showSample = Boolean(store.sampleLoaded);
  samplePill.hidden = !showSample;

  bar.hidden = !(showWorkerAlert || showActiveRun || showSample);
}

function populateGlossary() {
  const container = document.getElementById('sidebar-glossary-list');
  const glossary = store.bootstrap?.guide?.glossary || {};
  container.innerHTML = Object.entries(glossary)
    .map(([term, text]) => `<div class="glossary-item"><strong>${esc(term)}</strong>: ${esc(text)}</div>`)
    .join('');
}

function getActiveRoute() {
  const hash = (window.location.hash || '#home').replace(/^#/, '').toLowerCase();
  const allowed = new Set(['home', 'timetable', 'seating', 'history', 'status', 'guide']);
  return allowed.has(hash) ? hash : 'home';
}

async function renderCurrentRoute() {
  stopPolling();
  const route = getActiveRoute();
  store.route = route;

  document.querySelectorAll('.nav-link').forEach((link) => {
    link.classList.toggle('active', link.getAttribute('data-route') === route);
  });

  const outlet = document.getElementById('app-view');
  if (route === 'home') {
    renderHomeView(outlet);
  } else if (route === 'timetable') {
    renderTimetableView(outlet);
  } else if (route === 'seating') {
    renderSeatingView(outlet);
  } else if (route === 'history') {
    await renderHistoryView(outlet);
  } else if (route === 'status') {
    await renderStatusView(outlet);
  } else if (route === 'guide') {
    renderGuideView(outlet);
  }

  updateStatusBar(store.status);
}

async function restoreRunFromQueryIfPresent() {
  const params = new URLSearchParams(window.location.search);
  const runId = params.get('run');
  if (!runId) return;
  try {
    const data = await apiJson(`/api/runs/${encodeURIComponent(runId)}/restore`);
    if (data.job?.tool === 'timetable') {
      await restoreTimetableRun(runId, data);
      if (getActiveRoute() !== 'timetable') window.location.hash = '#timetable';
    } else if (data.job?.tool === 'seating') {
      await restoreSeatingRun(runId, data);
      if (getActiveRoute() !== 'seating') window.location.hash = '#seating';
    }
  } catch (err) {
    showToast(`Could not restore run ${runId}: ${err.message}`, 'warn');
  }
}

async function init() {
  initTheme();
  initMobileDrawer();

  try {
    const boot = await apiJson('/api/bootstrap');
    store.bootstrap = boot;
    store.status = boot.status;
    populateGlossary();
    updateStatusBar(boot.status);

    document.getElementById('sidebar-sample-btn')?.addEventListener('click', () => {
      promptLoadSample(() => renderCurrentRoute());
    });

    await restoreRunFromQueryIfPresent();
    await renderCurrentRoute();

    window.addEventListener('hashchange', () => renderCurrentRoute());
    window.addEventListener('sep:status-update', () => updateStatusBar(store.status));

    // Periodic lightweight status bar heartbeat every 8s
    setInterval(async () => {
      try {
        const st = await apiJson('/api/status');
        updateStatusBar(st);
      } catch {
        // ignore transient errors
      }
    }, 8000);
  } catch (err) {
    document.getElementById('app-view').innerHTML = `
      <div class="alert alert-error">
        <div>
          <strong>Unable to initialize Smart Exam Planner.</strong><br>
          <span>${esc(err.message)}</span>
        </div>
      </div>
    `;
  }
}

init();
