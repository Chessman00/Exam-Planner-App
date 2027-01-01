// Shared UI rendering utilities, modals, toasts, stepper, visualizations.

import { apiJson, createInitialSeatingState, createInitialTimetableState, store } from './api.js';

export function esc(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function showToast(message, kind = 'info') {
  const region = document.getElementById('toast-region');
  if (!region) return;
  const el = document.createElement('div');
  el.className = `toast toast-${kind}`;
  el.textContent = message;
  region.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 3600);
}

export function confirmModal({ title, body, confirmLabel = 'Confirm', danger = false, onConfirm }) {
  const backdrop = document.getElementById('modal-backdrop');
  const titleEl = document.getElementById('modal-title');
  const bodyEl = document.getElementById('modal-body');
  const footerEl = document.getElementById('modal-footer');
  const closeBtn = document.getElementById('modal-close-btn');

  titleEl.textContent = title;
  bodyEl.innerHTML = `<p>${esc(body)}</p>`;
  footerEl.innerHTML = `
    <button type="button" class="btn btn-secondary btn-sm" id="modal-cancel-action">Cancel</button>
    <button type="button" class="btn ${danger ? 'btn-danger' : 'btn-primary'} btn-sm" id="modal-ok-action">${esc(confirmLabel)}</button>
  `;

  const close = () => {
    backdrop.hidden = true;
    document.removeEventListener('keydown', onKey);
  };
  const onKey = (e) => {
    if (e.key === 'Escape') close();
  };

  backdrop.hidden = false;
  document.addEventListener('keydown', onKey);
  closeBtn.onclick = close;
  document.getElementById('modal-cancel-action').onclick = close;
  document.getElementById('modal-ok-action').onclick = async () => {
    close();
    if (onConfirm) await onConfirm();
  };
}

export function humanMethodName(code) {
  const map = {
    auto: 'Auto (best for dataset)',
    plain: 'Plain backtracking',
    mrv_fc: 'Backtracking with MRV + forward checking',
    ga: 'Genetic algorithm',
  };
  return map[code] || String(code || '—');
}

export function shortMethodInfo(code) {
  const map = {
    auto: { short: 'Auto', sub: 'Best for dataset', full: 'Auto (best for dataset)' },
    plain: { short: 'Plain BT', sub: 'Backtracking', full: 'Plain backtracking' },
    mrv_fc: { short: 'MRV + FC', sub: 'Backtracking', full: 'Backtracking with MRV + forward checking' },
    ga: { short: 'Genetic Alg.', sub: 'Evolutionary', full: 'Genetic algorithm' },
  };
  return map[code] || { short: String(code || '—'), sub: '', full: String(code || '—') };
}

export function humanOutcome(outcome) {
  const map = {
    verified: 'Verified plan',
    success: 'Verified plan',
    invalid_input: 'Invalid input — no search was run',
    proven_infeasible: 'Proven infeasible — the full search found no valid plan',
    infeasible: 'Proven infeasible — the full search found no valid plan',
    search_limit: 'Search limit reached — no verified plan found in time',
    limit_reached: 'Search limit reached — no verified plan found in time',
    not_verified: 'Not verified — clashes remain',
    failed: 'Job failed',
  };
  return map[outcome] || String(outcome || '—');
}

export function formatBytes(n) {
  if (n < 1024) return `${n} B`;
  return `${(n / 1024).toFixed(1)} KB`;
}

export function datesBetween(startIso, endIso, includeWeekends) {
  if (!startIso || !endIso || endIso < startIso) return [];
  const results = [];
  const [sy, sm, sd] = startIso.split('-').map(Number);
  const [ey, em, ed] = endIso.split('-').map(Number);
  let cur = new Date(Date.UTC(sy, sm - 1, sd));
  const end = new Date(Date.UTC(ey, em - 1, ed));
  while (cur <= end) {
    const day = cur.getUTCDay(); // 0=Sun, 6=Sat
    if (includeWeekends || (day !== 0 && day !== 6)) {
      results.push(cur.toISOString().slice(0, 10));
    }
    cur.setUTCDate(cur.getUTCDate() + 1);
  }
  return results;
}

export function formatDateWithWeekday(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  const weekday = dt.toLocaleDateString('en-US', { weekday: 'long', timeZone: 'UTC' });
  const shortDay = dt.toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' });
  return { weekday, shortDay };
}

const SVG_CHECK = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>';
const SVG_STOP = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><line x1="8.5" y1="8.5" x2="15.5" y2="15.5"/></svg>';
const SVG_WARN = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 2.2 18a1.6 1.6 0 0 0 1.4 2.4h16.8a1.6 1.6 0 0 0 1.4-2.4L13.7 3.9a1.6 1.6 0 0 0-2.8 0z"/><line x1="12" y1="9" x2="12" y2="13.5"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>';
const SVG_INFO = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><line x1="12" y1="11" x2="12" y2="16"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>';

export function severityBadge(kind, code) {
  const map = {
    hard: { cls: 'badge-hard', icon: SVG_STOP, text: 'Error' },
    error: { cls: 'badge-hard', icon: SVG_STOP, text: 'Error' },
    soft: { cls: 'badge-soft', icon: SVG_WARN, text: 'Warning' },
    warning: { cls: 'badge-soft', icon: SVG_WARN, text: 'Warning' },
    info: { cls: 'badge-info', icon: SVG_INFO, text: 'Info' },
    ok: { cls: 'badge-ok', icon: SVG_CHECK, text: 'OK' },
  };
  const m = map[kind] || map.info;
  return `<span class="badge ${m.cls}">${m.icon} ${esc(code || 'INFO')} ${m.text}</span>`;
}

export function renderStepper(currentStep, stepsMeta, validMap) {
  const items = stepsMeta
    .map((info, idx) => {
      const num = idx + 1;
      let cls = 'step-todo';
      let symbol = String(num);
      let stateText = 'Upcoming';
      if (num < currentStep) {
        cls = 'step-done';
        symbol = SVG_CHECK;
        stateText = 'Done';
      } else if (num === currentStep) {
        cls = 'step-current';
        stateText = 'Current';
      }
      const canJump = num < currentStep || (validMap && validMap[num - 1] && num <= 6);
      return `
        <button type="button" class="step ${cls} ${canJump ? 'step-clickable' : ''}" data-step-jump="${num}" ${canJump ? '' : 'tabindex="-1"'}>
          <span class="step-circle">${symbol}</span>
          <span class="step-label">${esc(info.short)}</span>
          <span class="step-state">${stateText}</span>
        </button>
      `;
    })
    .join('');

  return `
    <div class="stepper-wrap">
      <div class="stepper" role="list">${items}</div>
      <div class="step-meta-row">
        <span>Step ${currentStep} of ${stepsMeta.length}</span>
        <span>${esc(stepsMeta[currentStep - 1].title)}</span>
      </div>
    </div>
  `;
}

export function renderStepHeader(stepsMeta, stepNumber) {
  const info = stepsMeta[stepNumber - 1];
  return `
    <div class="card">
      <div>
        <h2>Step ${stepNumber}. ${esc(info.title)}</h2>
        <p class="page-header-subtitle">${esc(info.explain)}</p>
      </div>
      <details class="accordion">
        <summary>What does this mean?</summary>
        <div class="accordion-body">
          <p>${esc(info.meaning)}</p>
        </div>
      </details>
    </div>
  `;
}

export function renderEmptySampleCard(btnId) {
  const hint = store.bootstrap?.guide?.empty_state_hint || '';
  const svg = store.bootstrap?.theme?.empty_state_svg || '';
  return `
    <div class="empty-state">
      ${svg}
      <p>${esc(hint)}</p>
      <button type="button" class="btn btn-secondary btn-sm" id="${esc(btnId)}">Load sample data</button>
    </div>
  `;
}

export function renderErrorsTable(errors) {
  if (!errors || !errors.length) return '';
  const rows = errors
    .map(
      (e) => `
      <tr>
        <td><strong>${esc(e.file || '')}</strong></td>
        <td>${esc(e.row ?? '')}</td>
        <td>${esc(e.column || '')}</td>
        <td>${esc(e.message || '')}</td>
        <td>${esc(e.fix || '')}</td>
      </tr>
    `
    )
    .join('');

  return `
    <div class="alert alert-error">
      <div>
        <strong>No plan can be generated.</strong> Fix the CSV errors below and upload the corrected files.
      </div>
    </div>
    <div class="table-scroll table-scroll-bounded">
      <table class="data-table">
        <thead>
          <tr><th>File</th><th>Row</th><th>Column</th><th>Problem</th><th>How to fix</th></tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  `;
}

export function renderCleaningFixesCard(changes, applyBtnId) {
  if (!changes || !changes.length) return '';
  const rows = changes
    .map(
      (c) => `
      <tr>
        <td><strong>${esc(c.file || '')}</strong></td>
        <td>${esc(c.row ?? '')}</td>
        <td>${esc(c.column || '')}</td>
        <td><code>${esc(c.old ?? '')}</code></td>
        <td><code>${esc(c.new ?? '')}</code></td>
      </tr>
    `
    )
    .join('');

  return `
    <div class="card">
      <div class="card-header-row">
        <div>
          <h3>Formatting fixes suggested (${changes.length})</h3>
          <p class="field-hint">Formatting only (trimming, casing, booleans, dates, times, dedupe). Originals are never overwritten.</p>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="${esc(applyBtnId)}">Apply fixes</button>
      </div>
      <div class="table-scroll table-scroll-bounded">
        <table class="data-table">
          <thead>
            <tr><th>File</th><th>Row</th><th>Column</th><th>Original</th><th>Cleaned</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>
  `;
}

export function renderReadinessList(items, ruleBreaks = []) {
  const all = [
    ...(items || []).map((i) => ({ kind: i.level || 'info', rule: i.rule || 'INFO', msg: i.message || '' })),
    ...(ruleBreaks || []).map((b) => ({
      kind: 'error',
      rule: b.check_id || b.rule || 'T4',
      msg: b.message || b.detail || '',
    })),
  ];
  if (!all.length) return '';
  return `
    <div class="issue-list">
      ${all
        .map(
          (item) => `
        <div class="issue-line">
          ${severityBadge(item.kind, item.rule)}
          <span>${esc(item.msg)}</span>
        </div>
      `
        )
        .join('')}
    </div>
  `;
}

export function renderDayFilterBar({
  id,
  days,
  selectedDay,
  countsByDay = {},
  countUnit = 'item(s)',
  alertDays = null,
  includeAll = true,
  searchId = '',
  searchValue = '',
  searchPlaceholder = '',
}) {
  if (!days || !days.length) return '';
  const totalCount = days.reduce((acc, d) => acc + Number(countsByDay[d] || 0), 0);
  const alerts = alertDays instanceof Set ? alertDays : new Set(alertDays || []);
  const optionsHtml = [
    ...days.map((d) => {
      const { weekday } = formatDateWithWeekday(d);
      const cnt = Number(countsByDay[d] || 0);
      const flag = alerts.has(d) ? ' [attention]' : '';
      return `<option value="${esc(d)}" ${selectedDay === d ? 'selected' : ''}>${esc(d)} (${esc(weekday)}) — ${cnt} ${esc(countUnit)}${flag}</option>`;
    }),
    ...(includeAll
      ? [
          `<option value="__all__" ${selectedDay === '__all__' ? 'selected' : ''}>All days (${days.length} days · ${totalCount} ${esc(countUnit)})</option>`,
        ]
      : []),
  ].join('');

  const pillsHtml = [
    ...days.map((d) => {
      const { shortDay } = formatDateWithWeekday(d);
      const cnt = Number(countsByDay[d] || 0);
      const cls = [
        'day-pill',
        selectedDay === d ? 'active' : '',
        alerts.has(d) ? 'has-alert' : '',
      ]
        .filter(Boolean)
        .join(' ');
      return `<button type="button" class="${cls}" data-day-pick="${esc(d)}" data-day-target="${esc(id)}">${esc(d.slice(5))} ${esc(shortDay)} <span class="day-pill-count">${cnt}</span></button>`;
    }),
    ...(includeAll
      ? [
          `<button type="button" class="day-pill ${selectedDay === '__all__' ? 'active' : ''}" data-day-pick="__all__" data-day-target="${esc(id)}">All days <span class="day-pill-count">${totalCount}</span></button>`,
        ]
      : []),
  ].join('');

  const searchHtml = searchId
    ? `<input type="search" class="input input-sm day-search-input" id="${esc(searchId)}" value="${esc(searchValue)}" placeholder="${esc(searchPlaceholder || 'Filter rows…')}" aria-label="${esc(searchPlaceholder || 'Filter rows')}">`
    : '';

  return `
    <div class="day-filter-bar">
      <div class="day-filter-top">
        <div class="day-filter-select-wrap">
          <label class="field-label day-filter-label" for="${esc(id)}">Exam day</label>
          <select class="select select-sm day-filter-select" id="${esc(id)}">${optionsHtml}</select>
        </div>
        ${searchHtml}
      </div>
      ${days.length > 1 ? `<div class="day-pill-strip" role="group" aria-label="Choose exam day">${pillsHtml}</div>` : ''}
    </div>
  `;
}

export function renderKpiCards(items, gridClass = '') {
  const cls = gridClass ? `kpi-grid ${esc(gridClass)}` : 'kpi-grid';
  return `
    <div class="${cls}">
      ${items
        .map(([label, val, opts = {}]) => {
          const titleAttr = opts && opts.title ? ` title="${esc(opts.title)}"` : '';
          const valCls = opts && opts.isText ? 'kpi-value kpi-value-text' : 'kpi-value';
          const subHtml = opts && opts.sub ? `<div class="kpi-sub">${esc(opts.sub)}</div>` : '';
          return `
            <div class="kpi-card"${titleAttr}>
              <div class="kpi-label">${esc(label)}</div>
              <div class="${valCls}">${esc(val)}</div>
              ${subHtml}
            </div>
          `;
        })
        .join('')}
    </div>
  `;
}

export function renderCalendarGrid(entries, colors, options = {}) {
  if (!entries || !entries.length) {
    return '<p class="field-hint">No exams scheduled.</p>';
  }
  const allocMap = options.allocationsByCourse || {};
  const sectionMap = options.courseSections || {};
  const dates = Array.from(new Set(entries.map((e) => e.date))).sort();
  const sessMap = new Map();
  for (const e of entries) {
    const key = `${e.session_index}::${e.start}`;
    if (!sessMap.has(key)) sessMap.set(key, { session_index: e.session_index, start: e.start });
  }
  const sessions = Array.from(sessMap.values()).sort(
    (a, b) => a.session_index - b.session_index || a.start.localeCompare(b.start)
  );

  const head = [
    '<th>Session</th>',
    ...dates.map((d) => {
      const { shortDay } = formatDateWithWeekday(d);
      return `<th>${esc(d)}<div class="cal-day-sub">${esc(shortDay)}</div></th>`;
    }),
  ].join('');

  const body = sessions
    .map((s) => {
      const label = s.session_index >= 0 ? `S${s.session_index + 1} · ${s.start}` : s.start;
      const cells = dates
        .map((day) => {
          const matching = entries
            .filter(
              (e) =>
                e.date === day && e.session_index === s.session_index && e.start === s.start
            )
            .sort((a, b) => a.course_code.localeCompare(b.course_code));
          if (!matching.length) return '<td class="cal-cell-empty">&mdash;</td>';
          const chips = matching
            .map((e) => {
              const c = colors[e.course_code] || {
                bg: '#E69F00',
                fg: '#000000',
                border: '1px solid #1B1917',
              };
              const sec = String(e.section || sectionMap[e.course_code] || '').trim();
              const alloc = allocMap[e.course_code] || {};
              const venue = String(e.venue_short || alloc.venue_short || '').trim();
              // Visual rule: show Course + Section + Venue; intentionally omit Teacher.
              const tipParts = [e.course_code];
              if (sec) tipParts.push(sec);
              tipParts.push(`${e.student_count} students`);
              if (venue) tipParts.push(venue);
              return `
                <div class="cal-exam-card" style="background:${c.bg};color:${c.fg};border:${c.border};" title="${esc(tipParts.join(' · '))}">
                  <div class="cal-exam-top">
                    <span class="cal-exam-code">${esc(e.course_code)}${sec ? ` <span class="cal-exam-sec">(${esc(sec)})</span>` : ''}</span>
                    <span class="cal-exam-count">${Number(e.student_count)}</span>
                  </div>
                  ${venue ? `<div class="cal-exam-venue">${esc(venue)}</div>` : ''}
                </div>
              `;
            })
            .join('');
          return `<td><div class="cal-cell-stack">${chips}</div></td>`;
        })
        .join('');
      return `<tr><td class="cal-sess-cell"><strong>${esc(label)}</strong></td>${cells}</tr>`;
    })
    .join('');

  return `
    <div class="table-scroll">
      <table class="cal-table">
        <thead><tr>${head}</tr></thead>
        <tbody>${body}</tbody>
      </table>
    </div>
  `;
}

export function renderRoomSeatMap({ roomMeta, seats, blockedPositions, colors, heading, courseSections = {} }) {
  if (!roomMeta) return '<p class="field-hint">Select a room to preview its seat layout.</p>';

  const seatsByPos = new Map();
  for (const s of seats) {
    seatsByPos.set(`${s.row}:${s.column}`, s);
  }
  const blockedSet = new Set(blockedPositions.map((b) => `${b.row}:${b.column}`));

  const colHeads = [
    '<th></th>',
    ...Array.from({ length: roomMeta.columns }, (_, i) => `<th class="seat-axis-label">C${i + 1}</th>`),
  ].join('');

  const bodyRows = [];
  for (let r = 1; r <= roomMeta.rows; r++) {
    let rowHasStudent = false;
    for (let c = 1; c <= roomMeta.columns; c++) {
      if (seatsByPos.has(`${r}:${c}`)) {
        rowHasStudent = true;
        break;
      }
    }
    const cells = [`<td class="seat-axis-label">R${r}</td>`];
    for (let c = 1; c <= roomMeta.columns; c++) {
      const k = `${r}:${c}`;
      if (blockedSet.has(k)) {
        cells.push(`<td class="seat-cell seat-blocked" title="R${r} C${c}: Blocked seat">X</td>`);
      } else if (seatsByPos.has(k)) {
        const seat = seatsByPos.get(k);
        const st = colors[seat.course_code] || {
          bg: '#E69F00',
          fg: '#000000',
          border: '1px solid #1B1917',
        };
        const sec = String(courseSections[seat.course_code] || '').trim();
        // Visual rule: show Course + Section; intentionally omit Teacher.
        const courseTag = sec ? `${seat.course_code} · ${sec}` : seat.course_code;
        const tip = `R${r} C${c}: ${seat.roll_no} — ${seat.name} (${courseTag})`;
        cells.push(
          `<td class="seat-cell seat-cell-occupied" data-seat-info="${esc(tip)}" style="background:${st.bg};color:${st.fg};border:${st.border};" title="${esc(tip)}">${esc(seat.roll_no)}</td>`
        );
      } else {
        const lbl = rowHasStudent ? '—' : 'empty';
        cells.push(`<td class="seat-cell seat-empty" title="R${r} C${c}: Empty">${lbl}</td>`);
      }
    }
    bodyRows.push(`<tr>${cells.join('')}</tr>`);
  }

  const legendItems = Object.entries(colors).map(
    ([code, info]) => {
      const sec = String(courseSections[code] || '').trim();
      const label = sec ? `${info.legend_label} (${sec})` : info.legend_label;
      return `
    <span class="legend-item">
      <span class="legend-swatch" style="background:${info.bg};border:${info.border};"></span>
      ${esc(label)}
    </span>
  `;
    }
  );
  legendItems.push(
    `<span class="legend-item"><span class="legend-swatch seat-blocked"></span>Blocked (X)</span>`,
    `<span class="legend-item"><span class="legend-swatch seat-empty"></span>Empty row / unused</span>`
  );

  return `
    <div class="room-map-card">
      <div class="card-header-row">
        <strong>${esc(heading)}</strong>
        <span class="field-hint" id="seat-inspect-hint">Click or hover a seat to inspect student details</span>
      </div>
      <div class="front-bar">FRONT</div>
      <div style="overflow-x:auto;">
        <table class="seat-table">
          <thead><tr>${colHeads}</tr></thead>
          <tbody>${bodyRows.join('')}</tbody>
        </table>
      </div>
      <div class="seat-legend">${legendItems.join('')}</div>
    </div>
  `;
}

export function renderNavButtons(stepKey, isValid, lastStep = 7) {
  const step = Number(store[stepKey].step);
  return `
    <div class="wizard-nav">
      <div>
        ${step > 1 ? `<button type="button" class="btn btn-secondary" id="wizard-back-btn">&larr; Back</button>` : ''}
      </div>
      <div>
        ${
          step < lastStep
            ? `<button type="button" class="btn btn-primary" id="wizard-next-btn" ${isValid ? '' : 'disabled'}>Next &rarr;</button>`
            : ''
        }
      </div>
    </div>
  `;
}

export async function loadSampleDataIntoStore() {
  const data = await apiJson('/api/sample');
  const { inputs, settings, readiness, session_preview, sample_timetable } = data;

  store.handoffTimetable = null;
  store.handoffInputs = null;
  store.sampleTimetable =
    Array.isArray(sample_timetable) && sample_timetable.length ? sample_timetable : null;

  store.tt = createInitialTimetableState();
  store.tt.dates = [...settings.dates];
  store.tt.dayStart = settings.day_start;
  store.tt.dayEnd = settings.day_end;
  store.tt.waitMinutes = Number(settings.wait_minutes);
  store.tt.alpha = Number(settings.alpha);
  store.tt.beta = Number(settings.beta);
  const layout = settings.seating_layout || 'row_alternating';
  store.tt.seatingLayout = layout;
  store.tt.gap = Number(settings.gap ?? (layout === 'column_alternating' ? 1 : 0));
  store.tt.colGap =
    layout === 'column_alternating'
      ? Number(settings.col_gap ?? 0)
      : Math.max(1, Number(settings.col_gap ?? 1));
  store.tt.maxCoursesPerRoom = Number(settings.max_courses_per_room);
  const courseSections = {};
  for (const c of inputs.courses || []) {
    courseSections[c.course_code] = c.section || '';
  }

  store.tt.courses = inputs.courses.map((c) => ({
    course_code: c.course_code,
    duration_minutes: Number(c.duration_minutes),
    section: c.section || '',
    teacher_name: c.teacher_name || '',
  }));
  store.tt.courseSections = courseSections;
  store.tt.sessionPreview = session_preview || null;
  store.tt.inputs = inputs;
  for (let s = 1; s <= 5; s++) store.tt.valid[s] = true;
  store.tt.readiness = readiness;

  store.se = createInitialSeatingState();
  store.se.courseSections = courseSections;
  if (store.sampleTimetable) {
    store.se.timetable = store.sampleTimetable;
    store.se.source = 'sample';
    store.se.valid[1] = true;
  }
  store.se.campus = {
    buildings: inputs.buildings,
    rooms: inputs.rooms,
    blocked: inputs.blocked,
  };
  store.se.people = {
    students: inputs.students,
    attendance: inputs.attendance,
  };
  store.se.seatingLayout = layout;
  store.se.gap = Number(settings.gap ?? (layout === 'column_alternating' ? 1 : 0));
  store.se.colGap =
    layout === 'column_alternating'
      ? Number(settings.col_gap ?? 0)
      : Math.max(1, Number(settings.col_gap ?? 1));
  store.se.maxCoursesPerRoom = Number(settings.max_courses_per_room);
  store.se.valid[2] = true;
  store.se.valid[3] = true;
  store.se.valid[4] = true;

  store.sampleLoaded = true;
  store.pendingFiles = {};
  window.dispatchEvent(new CustomEvent('sep:status-update'));
  showToast('Sample data loaded into both tools.', 'ok');
  return data;
}

export function renderNumberStepper({ id, value, min = 0, max = null, step = 1, required = false }) {
  const minAttr = min !== null && min !== undefined ? `min="${min}"` : '';
  const maxAttr = max !== null && max !== undefined ? `max="${max}"` : '';
  const reqAttr = required ? 'required' : '';
  return `
    <div class="num-stepper" data-stepper-for="${esc(id)}">
      <button type="button" class="num-step-btn" data-step-dir="-1" aria-label="Decrease value">&minus;</button>
      <input class="input num-step-input" type="number" id="${esc(id)}" ${minAttr} ${maxAttr} step="${step}" value="${Number(value)}" ${reqAttr}>
      <button type="button" class="num-step-btn" data-step-dir="1" aria-label="Increase value">+</button>
    </div>
  `;
}

export function initNumberSteppers(container) {
  container.querySelectorAll('.num-stepper').forEach((wrap) => {
    const input = wrap.querySelector('input[type="number"]');
    const decBtn = wrap.querySelector('[data-step-dir="-1"]');
    const incBtn = wrap.querySelector('[data-step-dir="1"]');
    if (!input || !decBtn || !incBtn) return;

    const min = input.min !== '' ? Number(input.min) : -Infinity;
    const max = input.max !== '' ? Number(input.max) : Infinity;
    const step = input.step && input.step !== 'any' ? Number(input.step) : 1;

    const syncButtons = () => {
      const val = Number(input.value || 0);
      decBtn.disabled = val <= min;
      incBtn.disabled = val >= max;
    };

    const adjust = (dir) => {
      const current = input.value === '' ? (Number.isFinite(min) ? min : 0) : Number(input.value);
      let next = current + dir * step;
      // Avoid floating-point artifacts like 1.5000000000000002
      next = Math.round(next * 1000) / 1000;
      if (Number.isFinite(min)) next = Math.max(min, next);
      if (Number.isFinite(max)) next = Math.min(max, next);
      input.value = String(next);
      syncButtons();
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
    };

    decBtn.addEventListener('click', () => adjust(-1));
    incBtn.addEventListener('click', () => adjust(1));
    input.addEventListener('input', syncButtons);
    syncButtons();
  });
}

function _uploadSvgIcon() {
  return `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>`;
}

export function getDropzoneFiles(id) {
  return store.pendingFiles[id] || [];
}

export function clearDropzones(ids) {
  for (const id of ids) {
    delete store.pendingFiles[id];
  }
}

function _parseAttCode(filename) {
  const lower = String(filename || '').toLowerCase();
  if (lower.startsWith('attendance_') && lower.endsWith('.csv') && filename.length > 15) {
    return filename.slice('attendance_'.length, -'.csv'.length).trim().toUpperCase();
  }
  return null;
}

export function renderDropzone({
  id,
  label,
  accept = '.csv',
  multiple = false,
  required = true,
  templateHref = '',
  templateName = '',
  hint = '',
  loadedText = '',
  expectedCodes = null,
  loadedCodes = null,
}) {
  const files = getDropzoneFiles(id);
  const tagText = required ? 'Required' : 'Optional';
  const tplLink = templateHref
    ? `<a class="dz-tpl-link" href="${esc(templateHref)}" download="${esc(templateName)}">Download template</a>`
    : '';

  const chipsHtml = files.length
    ? files
        .map(
          (f, idx) => `
        <span class="file-chip">
          <span>${esc(f.name)} &middot; ${formatBytes(f.size)}</span>
          <button type="button" class="file-chip-remove" data-dz-remove="${idx}" aria-label="Remove ${esc(f.name)}">&times;</button>
        </span>
      `
        )
        .join('')
    : loadedText
    ? `<span class="file-chip file-chip-loaded">${SVG_CHECK} ${esc(loadedText)}</span>`
    : '';

  let expectedHtml = '';
  if (expectedCodes && expectedCodes.length) {
    const matched = new Set();
    if (files.length) {
      for (const f of files) {
        const c = _parseAttCode(f.name);
        if (c) matched.add(c);
      }
    } else if (loadedCodes) {
      for (const c of loadedCodes) matched.add(String(c).toUpperCase());
    }
    const pills = expectedCodes
      .map((code) => {
        const ok = matched.has(String(code).toUpperCase());
        return `<span class="dz-course-pill ${ok ? 'matched' : ''}">${ok ? `${SVG_CHECK} ` : ''}${esc(code)}</span>`;
      })
      .join('');
    expectedHtml = `
      <div class="dz-expected-wrap">
        <span class="dz-expected-title">Expected attendance files (${matched.size}/${expectedCodes.length}):</span>
        <div class="dz-expected-list">${pills}</div>
      </div>
    `;
  }

  return `
    <div class="dz-field" data-dz-id="${esc(id)}" data-dz-accept="${esc(accept)}" data-dz-multiple="${multiple ? '1' : '0'}" data-dz-expected="${esc(JSON.stringify(expectedCodes || []))}" data-dz-loaded-codes="${esc(JSON.stringify(loadedCodes || []))}" data-dz-loaded-text="${esc(loadedText)}">
      <div class="dz-label-row">
        <label class="dz-label-main" for="${esc(id)}">
          <span class="dz-label-text" title="${esc(label)}">${esc(label)}</span>
          <span class="dz-tag">${tagText}</span>
        </label>
        ${tplLink}
      </div>
      <div class="dz-box ${files.length || loadedText ? 'dz-has-files' : ''}" tabindex="0" role="button" aria-label="Upload ${esc(label)}">
        <input class="dz-input" type="file" id="${esc(id)}" accept="${esc(accept)}" ${multiple ? 'multiple' : ''}>
        <div class="dz-main">
          <span class="dz-icon">${_uploadSvgIcon()}</span>
          <div class="dz-copy">
            <div class="dz-title">${multiple ? 'Drop CSV files here or browse' : 'Drop file here or browse'}</div>
            <div class="dz-sub">${esc(hint || accept)}</div>
          </div>
          <span class="btn btn-secondary btn-sm dz-pick-btn">${multiple ? 'Choose files' : 'Choose file'}</span>
        </div>
        ${chipsHtml ? `<div class="dz-chips">${chipsHtml}</div>` : '<div class="dz-chips" hidden></div>'}
        ${expectedHtml}
      </div>
    </div>
  `;
}

export function initDropzones(container) {
  container.querySelectorAll('.dz-field').forEach((field) => {
    const id = field.getAttribute('data-dz-id');
    const acceptExts = (field.getAttribute('data-dz-accept') || '.csv')
      .split(',')
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean);
    const multiple = field.getAttribute('data-dz-multiple') === '1';
    const expectedCodes = JSON.parse(field.getAttribute('data-dz-expected') || '[]');
    const loadedCodes = JSON.parse(field.getAttribute('data-dz-loaded-codes') || '[]');
    const loadedText = field.getAttribute('data-dz-loaded-text') || '';

    const box = field.querySelector('.dz-box');
    const input = field.querySelector('.dz-input');
    const chipsBox = field.querySelector('.dz-chips');
    const expectedList = field.querySelector('.dz-expected-list');
    const expectedTitle = field.querySelector('.dz-expected-title');
    if (!box || !input || !chipsBox) return;

    const refreshView = () => {
      const files = getDropzoneFiles(id);
      box.classList.toggle('dz-has-files', files.length > 0 || Boolean(loadedText));
      if (files.length) {
        chipsBox.hidden = false;
        chipsBox.innerHTML = files
          .map(
            (f, idx) => `
          <span class="file-chip">
            <span>${esc(f.name)} &middot; ${formatBytes(f.size)}</span>
            <button type="button" class="file-chip-remove" data-dz-remove="${idx}" aria-label="Remove ${esc(f.name)}">&times;</button>
          </span>
        `
          )
          .join('');
      } else if (loadedText) {
        chipsBox.hidden = false;
        chipsBox.innerHTML = `<span class="file-chip file-chip-loaded">${SVG_CHECK} ${esc(loadedText)}</span>`;
      } else {
        chipsBox.hidden = true;
        chipsBox.innerHTML = '';
      }

      if (expectedCodes.length && expectedList && expectedTitle) {
        const matched = new Set();
        if (files.length) {
          for (const f of files) {
            const c = _parseAttCode(f.name);
            if (c) matched.add(c);
          }
        } else {
          for (const c of loadedCodes) matched.add(String(c).toUpperCase());
        }
        expectedTitle.textContent = `Expected attendance files (${matched.size}/${expectedCodes.length}):`;
        expectedList.innerHTML = expectedCodes
          .map((code) => {
            const ok = matched.has(String(code).toUpperCase());
            return `<span class="dz-course-pill ${ok ? 'matched' : ''}">${ok ? `${SVG_CHECK} ` : ''}${esc(code)}</span>`;
          })
          .join('');
      }

      chipsBox.querySelectorAll('[data-dz-remove]').forEach((btn) => {
        btn.addEventListener('click', (ev) => {
          ev.stopPropagation();
          const idx = Number(btn.getAttribute('data-dz-remove'));
          const cur = [...getDropzoneFiles(id)];
          cur.splice(idx, 1);
          store.pendingFiles[id] = cur;
          refreshView();
        });
      });
    };

    const addFiles = (incoming) => {
      const valid = [];
      for (const f of Array.from(incoming || [])) {
        const lower = f.name.toLowerCase();
        if (acceptExts.length && !acceptExts.some((ext) => lower.endsWith(ext))) {
          showToast(`Unsupported file type: ${f.name} (expected ${acceptExts.join(', ')})`, 'warn');
          continue;
        }
        valid.push(f);
      }
      if (!valid.length) return;
      if (multiple) {
        const byName = new Map(getDropzoneFiles(id).map((f) => [f.name, f]));
        for (const f of valid) byName.set(f.name, f);
        store.pendingFiles[id] = Array.from(byName.values());
      } else {
        store.pendingFiles[id] = [valid[0]];
      }
      refreshView();
    };

    box.addEventListener('click', (ev) => {
      if (ev.target.closest('[data-dz-remove]')) return;
      input.click();
    });

    box.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') {
        ev.preventDefault();
        input.click();
      }
    });

    input.addEventListener('change', () => {
      if (input.files && input.files.length) {
        addFiles(input.files);
      }
      input.value = '';
    });

    box.addEventListener('dragover', (ev) => {
      ev.preventDefault();
      box.classList.add('dz-dragover');
    });

    box.addEventListener('dragleave', (ev) => {
      if (!box.contains(ev.relatedTarget)) {
        box.classList.remove('dz-dragover');
      }
    });

    box.addEventListener('drop', (ev) => {
      ev.preventDefault();
      box.classList.remove('dz-dragover');
      if (ev.dataTransfer?.files?.length) {
        addFiles(ev.dataTransfer.files);
      }
    });

    refreshView();
  });
}

export function promptLoadSample(onLoaded) {
  const hasData = store.sampleLoaded || store.tt.inputs !== null || store.se.campus !== null;
  const run = async () => {
    try {
      await loadSampleDataIntoStore();
      if (onLoaded) onLoaded();
    } catch (err) {
      showToast(err.message, 'error');
    }
  };
  if (hasData) {
    confirmModal({
      title: 'Confirm: Load sample data',
      body: 'Loading sample data will replace any current inputs and results in both tools. Continue?',
      confirmLabel: 'Yes, load sample data',
      onConfirm: run,
    });
  } else {
    run();
  }
}
