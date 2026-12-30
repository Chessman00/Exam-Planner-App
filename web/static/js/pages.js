// Home, Run History, System Status, and User Guide views.

import { apiJson, store } from './api.js';
import { restoreSeatingRun } from './seating.js';
import { restoreTimetableRun } from './timetable.js';
import {
  esc,
  promptLoadSample,
  renderKpiCards,
  severityBadge,
  showToast,
} from './ui.js';

const TOOL_ICON_TIMETABLE = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4.5" width="18" height="16.5" rx="1.5"/><line x1="3" y1="9.5" x2="21" y2="9.5"/><line x1="8" y1="2.5" x2="8" y2="6.5"/><line x1="16" y1="2.5" x2="16" y2="6.5"/><line x1="8" y1="13.5" x2="11" y2="13.5"/><line x1="13.5" y1="13.5" x2="16.5" y2="13.5"/><line x1="8" y1="17" x2="11" y2="17"/></svg>';
const TOOL_ICON_SEATING = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3.5" width="7" height="6" rx="1"/><rect x="14" y="3.5" width="7" height="6" rx="1"/><rect x="3" y="14" width="7" height="6" rx="1"/><rect x="14" y="14" width="7" height="6" rx="1"/></svg>';

export function renderHomeView(container) {
  const guide = store.bootstrap.guide;
  const heroSvg = store.bootstrap.theme.hero_svg || '';
  const ttCard = guide.home_tool_cards.timetable;
  const seCard = guide.home_tool_cards.seating;

  const howHtml = guide.how_it_works_steps
    .map(
      ([title, desc], idx) => `
      <div class="how-item">
        <div class="how-num">0${idx + 1}</div>
        <h3>${esc(title)}</h3>
        <p>${esc(desc)}</p>
      </div>
    `
    )
    .join('');

  const quickHtml = guide.quick_start
    .map((line) => `<p class="field-hint" style="font-size:0.95rem;">${esc(line)}</p>`)
    .join('');

  container.innerHTML = `
    <section class="hero-banner">
      <div class="hero-content">
        <div class="hero-eyebrow">Academic Scheduling &amp; Examination Registry</div>
        <h1>${esc(guide.app_name)}</h1>
        <p>${esc(guide.tagline)}</p>
        <div class="hero-actions">
          <button type="button" class="btn btn-hero-light" id="home-hero-sample-btn">
            ${store.sampleLoaded ? 'Reload Sample Demo' : 'Try Interactive Sample Demo'}
          </button>
          <a href="#timetable" class="btn btn-hero-outline">Open Timetable Scheduler &rarr;</a>
        </div>
      </div>
      <div class="hero-illustration">${heroSvg}</div>
    </section>

    <section class="tool-grid">
      <article class="tool-card">
        <div class="tool-card-top">
          <div class="tool-card-icon" aria-hidden="true">${TOOL_ICON_TIMETABLE}</div>
          <div class="tool-card-text">
            <span class="module-kicker">Module 01</span>
            <h3>${esc(ttCard[1])}</h3>
            <p>${esc(ttCard[2])}</p>
          </div>
        </div>
        <div class="tool-card-footer">
          <a href="#timetable" class="btn btn-primary btn-block">Open ${esc(ttCard[1])} &rarr;</a>
        </div>
      </article>

      <article class="tool-card">
        <div class="tool-card-top">
          <div class="tool-card-icon" aria-hidden="true">${TOOL_ICON_SEATING}</div>
          <div class="tool-card-text">
            <span class="module-kicker">Module 02</span>
            <h3>${esc(seCard[1])}</h3>
            <p>${esc(seCard[2])}</p>
          </div>
        </div>
        <div class="tool-card-footer">
          <a href="#seating" class="btn btn-primary btn-block">Open ${esc(seCard[1])} &rarr;</a>
        </div>
      </article>
    </section>

    <section>
      <h2 style="margin-bottom:12px;">How it works</h2>
      <div class="how-grid">${howHtml}</div>
    </section>

    <section class="card">
      <h3>Quick start</h3>
      ${quickHtml}
    </section>

    <section class="card">
      <div class="card-header-row">
        <div>
          <h3>Try it with sample data</h3>
          <p class="field-hint">Loads a ready-made campus, courses, students, and attendance into both tools.</p>
        </div>
        <button type="button" class="btn btn-primary" id="home-card-sample-btn">Load sample data</button>
      </div>
      ${
        store.sampleLoaded
          ? `
        <div class="alert alert-ok">
          <div>
            <strong>Sample data is loaded in both tools.</strong> Step right through Timetable Scheduler or Seating Arrangement.
          </div>
        </div>
        <div class="form-grid-2">
          <a href="#timetable" class="btn btn-secondary">Open Timetable Scheduler &rarr;</a>
          <a href="#seating" class="btn btn-secondary">Open Seating Arrangement &rarr;</a>
        </div>
      `
          : ''
      }
    </section>
  `;

  ['home-hero-sample-btn', 'home-card-sample-btn'].forEach((id) => {
    document.getElementById(id)?.addEventListener('click', () => {
      promptLoadSample(() => renderHomeView(container));
    });
  });
}

let historyState = {
  tool: 'All',
  status: 'All',
  scope: null,
};

export async function renderHistoryView(container) {
  const publicDemo = Boolean(store.bootstrap.public_demo);
  if (historyState.scope === null) {
    historyState.scope = publicDemo ? 'mine' : 'all';
  }

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Run History</h1>
        <p class="page-header-subtitle">Metadata for every queued run. Output files are accessible only via each run's verified view.</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" id="rh-refresh-btn">Refresh</button>
    </div>
    <div class="card">
      <div class="form-grid-2">
        <div class="field">
          <label class="field-label" for="rh-tool-filter">Tool</label>
          <select class="select" id="rh-tool-filter">
            <option value="All" ${historyState.tool === 'All' ? 'selected' : ''}>All</option>
            <option value="timetable" ${historyState.tool === 'timetable' ? 'selected' : ''}>timetable</option>
            <option value="seating" ${historyState.tool === 'seating' ? 'selected' : ''}>seating</option>
          </select>
        </div>
        <div class="field">
          <label class="field-label" for="rh-status-filter">Status</label>
          <select class="select" id="rh-status-filter">
            <option value="All" ${historyState.status === 'All' ? 'selected' : ''}>All</option>
            <option value="pending" ${historyState.status === 'pending' ? 'selected' : ''}>pending</option>
            <option value="running" ${historyState.status === 'running' ? 'selected' : ''}>running</option>
            <option value="done" ${historyState.status === 'done' ? 'selected' : ''}>done</option>
            <option value="failed" ${historyState.status === 'failed' ? 'selected' : ''}>failed</option>
          </select>
        </div>
      </div>
      ${
        !publicDemo
          ? `
        <div class="tabs-bar" style="align-self:flex-start;">
          <button type="button" class="tab-btn ${historyState.scope === 'mine' ? 'active' : ''}" data-rh-scope="mine">My browser session</button>
          <button type="button" class="tab-btn ${historyState.scope === 'all' ? 'active' : ''}" data-rh-scope="all">All runs</button>
        </div>
      `
          : `<p class="field-hint">Showing runs submitted from your current browser session.</p>`
      }
    </div>
    <div id="rh-table-outlet"><div class="loading-card">Loading runs…</div></div>
  `;

  const loadRows = async () => {
    const params = new URLSearchParams();
    if (historyState.tool !== 'All') params.set('tool', historyState.tool);
    if (historyState.status !== 'All') params.set('status', historyState.status);
    params.set('scope', historyState.scope);
    const outlet = document.getElementById('rh-table-outlet');
    try {
      const data = await apiJson(`/api/runs?${params.toString()}`);
      const rows = data.runs || [];
      if (!rows.length) {
        outlet.innerHTML = `
          <div class="empty-state">
            ${store.bootstrap.theme.empty_state_svg || ''}
            <p>No runs match these filters yet. Submit a job from Timetable Scheduler or Seating Arrangement.</p>
          </div>
        `;
        return;
      }

      const body = rows
        .map((r) => {
          const violCount = Number(r.violations?.count || 0);
          const dur = r.duration_seconds !== null && r.duration_seconds !== undefined ? Number(r.duration_seconds).toFixed(2) : '—';
          const canResubmit = Boolean(r.dead_letter || r.status === 'failed');
          const statusBadge =
            r.status === 'done'
              ? severityBadge(r.outcome === 'success' ? 'ok' : 'soft', r.status)
              : r.status === 'failed'
              ? severityBadge('hard', 'failed')
              : severityBadge('info', r.status);
          return `
            <tr>
              <td><code>${esc(r.run_id)}</code></td>
              <td>${esc(r.tool)}</td>
              <td>${esc(r.method)}</td>
              <td>${statusBadge}</td>
              <td>${esc(r.outcome || '—')}</td>
              <td>${r.dead_letter ? severityBadge('hard', 'DEAD-LETTER') : '—'}</td>
              <td>${Number(r.attempts || 0)}</td>
              <td>${esc(dur)}</td>
              <td>${violCount}</td>
              <td>${Number(r.seed ?? 42)}</td>
              <td>${esc(String(r.created_at || '').slice(0, 19).replace('T', ' '))}</td>
              <td>
                <div class="form-actions" style="flex-wrap:nowrap;">
                  <button type="button" class="btn btn-primary btn-sm rh-open-btn" data-run="${esc(r.run_id)}" data-tool="${esc(r.tool)}">Open</button>
                  ${
                    canResubmit
                      ? `<button type="button" class="btn btn-secondary btn-sm rh-resubmit-btn" data-run="${esc(r.run_id)}">Resubmit</button>`
                      : ''
                  }
                </div>
              </td>
            </tr>
          `;
        })
        .join('');

      outlet.innerHTML = `
        <div class="table-scroll table-scroll-bounded table-scroll-bounded-tall">
          <table class="data-table rh-table">
            <thead>
              <tr>
                <th>Run ID</th><th>Tool</th><th>Method</th><th>Status</th><th>Outcome</th>
                <th>Dead-letter</th><th>Attempts</th><th>Duration (s)</th><th>Violations</th>
                <th>Seed</th><th>Created</th><th>Actions</th>
              </tr>
            </thead>
            <tbody>${body}</tbody>
          </table>
        </div>
      `;

      outlet.querySelectorAll('.rh-open-btn').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const runId = btn.getAttribute('data-run');
          const tool = btn.getAttribute('data-tool');
          try {
            const restored = await apiJson(`/api/runs/${encodeURIComponent(runId)}/restore`);
            if (tool === 'timetable') {
              await restoreTimetableRun(runId, restored);
              window.history.replaceState(null, '', `?run=${encodeURIComponent(runId)}#timetable`);
              window.location.hash = '#timetable';
            } else {
              await restoreSeatingRun(runId, restored);
              window.history.replaceState(null, '', `?run=${encodeURIComponent(runId)}#seating`);
              window.location.hash = '#seating';
            }
          } catch (err) {
            showToast(err.message, 'error');
          }
        });
      });

      outlet.querySelectorAll('.rh-resubmit-btn').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const runId = btn.getAttribute('data-run');
          try {
            const res = await apiJson(`/api/runs/${encodeURIComponent(runId)}/resubmit`, { method: 'POST' });
            showToast(`Resubmitted as new run ${res.run_id}`, 'ok');
            loadRows();
          } catch (err) {
            showToast(err.message, 'error');
          }
        });
      });
    } catch (err) {
      outlet.innerHTML = `<div class="alert alert-error"><span>${esc(err.message)}</span></div>`;
    }
  };

  document.getElementById('rh-tool-filter').addEventListener('change', (e) => {
    historyState.tool = e.target.value;
    loadRows();
  });
  document.getElementById('rh-status-filter').addEventListener('change', (e) => {
    historyState.status = e.target.value;
    loadRows();
  });
  document.getElementById('rh-refresh-btn').addEventListener('click', loadRows);
  container.querySelectorAll('[data-rh-scope]').forEach((btn) => {
    btn.addEventListener('click', () => {
      historyState.scope = btn.getAttribute('data-rh-scope');
      renderHistoryView(container);
    });
  });

  await loadRows();
}

export async function renderStatusView(container) {
  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>System Status</h1>
        <p class="page-header-subtitle">Live health of the background worker and job queue.</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" id="ss-refresh-btn">Refresh status</button>
    </div>
    <div id="ss-outlet"><div class="loading-card">Loading status…</div></div>
  `;

  const refresh = async () => {
    const outlet = document.getElementById('ss-outlet');
    try {
      const status = await apiJson('/api/status');
      store.status = status;
      const health = status.worker_health || {};
      const counts = status.counts_by_status || {};
      const kpis = [
        ['Mode', status.mode],
        ['Worker health', health.status || 'unknown'],
        ['Queue length', String(status.queue_length)],
        ['Total jobs', String(status.total_jobs)],
        ['Success rate', `${(Number(status.success_rate || 0) * 100).toFixed(1)}%`],
        ['Avg queue wait', `${Number(status.avg_queue_wait_seconds || 0).toFixed(2)} s`],
        ['Avg solve time', `${Number(status.avg_solve_seconds || 0).toFixed(2)} s`],
        ['Dead-lettered', String(status.dead_letter_count)],
      ];

      const rows = Object.entries(counts)
        .map(([k, v]) => `<tr><td><strong>${esc(k)}</strong></td><td>${Number(v)}</td></tr>`)
        .join('');

      outlet.innerHTML = `
        ${renderKpiCards(kpis, 'kpi-grid-4')}
        <div class="card">
          <h3>Jobs by status</h3>
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>Status</th><th>Count</th></tr></thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        </div>
      `;
    } catch (err) {
      outlet.innerHTML = `<div class="alert alert-error"><span>${esc(err.message)}</span></div>`;
    }
  };

  document.getElementById('ss-refresh-btn').addEventListener('click', refresh);
  await refresh();
}

export function renderGuideView(container) {
  const g = store.bootstrap.guide;

  const renderStepList = (steps) =>
    steps
      .map(
        (s, idx) => `
      <div class="issue-line" style="flex-direction:column;gap:4px;">
        <strong>Step ${idx + 1}. ${esc(s.title)}</strong>
        <span>${esc(s.explain)}</span>
        <span class="field-hint">${esc(s.meaning)}</span>
      </div>
    `
      )
      .join('');

  const outcomesHtml = ['success', 'invalid_input', 'infeasible', 'limit_reached', 'failed']
    .map(
      (k) => `
      <p><strong>${esc(k.replace('_', ' ').replace(/\b\w/g, (c) => c.toUpperCase()))}:</strong> ${esc(g.outcome_help[k])}</p>
    `
    )
    .join('');

  const glossaryHtml = Object.entries(g.glossary)
    .map(([term, desc]) => `<p><strong>${esc(term)}:</strong> ${esc(desc)}</p>`)
    .join('');

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>User Guide</h1>
        <p class="page-header-subtitle">Printable reference generated directly from the application rule specifications.</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm no-print" id="guide-print-btn">Print Guide</button>
    </div>

    <div class="card">
      <h3>Quick start</h3>
      ${g.quick_start.map((l) => `<p>${esc(l)}</p>`).join('')}
    </div>

    <div class="card">
      <h3>How it works</h3>
      ${Object.entries(g.how_it_works)
        .map(([tool, desc]) => `<div><strong>${esc(tool)}</strong><p class="field-hint">${esc(desc)}</p></div>`)
        .join('')}
    </div>

    <div class="card">
      <h3>Seating Excel workbook sheets</h3>
      <div class="alert alert-info"><span>${esc(g.seating_excel_sheets)}</span></div>
    </div>

    <div class="card">
      <h3>Timetable Scheduler — 7 steps</h3>
      <div class="issue-list">${renderStepList(g.timetable_steps)}</div>
    </div>

    <div class="card">
      <h3>Seating Arrangement — 7 steps</h3>
      <div class="issue-list">${renderStepList(g.seating_steps)}</div>
    </div>

    <div class="card">
      <h3>Outcomes</h3>
      ${outcomesHtml}
    </div>

    <div class="card">
      <h3>Glossary</h3>
      ${glossaryHtml}
      <p class="field-hint">${esc(g.badge_help)}</p>
    </div>
  `;

  document.getElementById('guide-print-btn')?.addEventListener('click', () => window.print());
}
