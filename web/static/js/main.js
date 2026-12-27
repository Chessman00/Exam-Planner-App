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

function applyTheme(themeName) {
  const root = document.documentElement;
  if (themeName === 'dark') {
    root.setAttribute('data-theme', 'dark');
  } else {
    root.removeAttribute('data-theme');
  }
  localStorage.setItem('sep_theme', themeName);
  document.querySelectorAll('.theme-icon').forEach((el) => {
    el.innerHTML = themeName === 'dark' ? '&#9728;' : '&#9790;';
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
    workerPill.innerHTML = `&#9888; Worker: ${esc(health.status || 'unhealthy')} — View System Status`;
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
