// Timetable Scheduler 7-step wizard.

import {
  apiJson,
  createInitialTimetableState,
  downloadFilePost,
  stopPolling,
  store,
} from './api.js';
import {
  clearDropzones,
  confirmModal,
  datesBetween,
  esc,
  formatDateWithWeekday,
  getDropzoneFiles,
  humanMethodName,
  humanOutcome,
  initDropzones,
  initNumberSteppers,
  promptLoadSample,
  renderCalendarGrid,
  renderCleaningFixesCard,
  renderDayFilterBar,
  renderDropzone,
  renderEmptySampleCard,
  renderErrorsTable,
  renderKpiCards,
  renderNavButtons,
  renderNumberStepper,
  renderReadinessList,
  renderStepHeader,
  renderStepper,
  severityBadge,
  shortMethodInfo,
  showToast,
} from './ui.js';

const METHODS = [
  ['auto', 'Auto (best for dataset)'],
  ['plain', 'Plain backtracking'],
  ['mrv_fc', 'MRV + forward checking'],
  ['ga', 'Genetic algorithm'],
];

function currentSettingsPayload() {
  const tt = store.tt;
  const layout = tt.seatingLayout || 'column_alternating';
  return {
    dates: tt.dates,
    day_start: tt.dayStart,
    day_end: tt.dayEnd,
    wait_minutes: Number(tt.waitMinutes),
    alpha: Number(tt.alpha),
    beta: Number(tt.beta),
    gap: Number(tt.gap),
    col_gap: layout === 'column_alternating' ? Number(tt.colGap) : Math.max(1, Number(tt.colGap)),
    max_courses_per_room: Number(tt.maxCoursesPerRoom),
    seating_layout: layout,
  };
}

export function resetTimetableResults() {
  const tt = store.tt;
  store.handoffTimetable = null;
  store.handoffInputs = null;
  tt.resultMeta = null;
  tt.timetable = null;
  tt.originalTimetable = null;
  tt.clashes = [];
  tt.violations = [];
  tt.verified = false;
  tt.skipped = [];
  tt.roomAllocations = [];
  tt.allocationsByCourse = {};
  tt.roomsUsed = 0;
  tt.scheduleDay = '';
  tt.roomAllocDay = '';
  tt.fixedCount = 0;
  tt.checkCount = 0;
  tt.activeRunId = null;
  tt.job = null;
  tt.valid[6] = false;
  tt.valid[7] = false;
}

function startOverTimetable() {
  stopPolling();
  store.tt = createInitialTimetableState();
  store.handoffTimetable = null;
  store.handoffInputs = null;
  clearDropzones([
    'tt-courses-file',
    'tt-students-file',
    'tt-attendance-files',
    'tt-buildings-file',
    'tt-rooms-file',
    'tt-blocked-file',
    'tt-upload-file',
  ]);
  window.dispatchEvent(new CustomEvent('sep:status-update'));
  const url = new URL(window.location.href);
  url.searchParams.delete('run');
  history.replaceState(null, '', url.toString());
  showToast('Timetable Scheduler cleared.', 'info');
  renderTimetableView(document.getElementById('app-view'));
}

export async function restoreTimetableRun(runId, preloaded = null) {
  const data = preloaded || (await apiJson(`/api/runs/${encodeURIComponent(runId)}/restore`));
  const { job, payload, snapshot, evaluated } = data;
  const tt = store.tt;
  tt.activeRunId = runId;
  tt.job = job;
  tt.workerId = job.worker_id || 'local-worker';

  if (payload?.inputs && payload?.settings) {
    tt.inputs = payload.inputs;
    tt.courses = payload.inputs.courses.map((c) => ({
      course_code: c.course_code,
      duration_minutes: Number(c.duration_minutes),
      section: c.section || '',
      teacher_name: c.teacher_name || '',
    }));
    tt.dates = [...payload.settings.dates];
    tt.dayStart = payload.settings.day_start;
    tt.dayEnd = payload.settings.day_end;
    tt.waitMinutes = Number(payload.settings.wait_minutes);
    tt.alpha = Math.min(5, Math.max(0, Math.round(Number(payload.settings.alpha ?? 1))));
    tt.beta = Math.min(3, Math.max(0, Math.round(Number(payload.settings.beta ?? 1) * 2) / 2));
    const layout = payload.settings.seating_layout || 'row_alternating';
    tt.seatingLayout = layout;
    tt.gap = Number(payload.settings.gap ?? 0);
    tt.colGap =
      layout === 'column_alternating'
        ? Number(payload.settings.col_gap ?? 0)
        : Math.max(1, Number(payload.settings.col_gap ?? 1));
    tt.maxCoursesPerRoom = Number(payload.settings.max_courses_per_room ?? 2);
    tt.timeLimit = Number(payload.time_limit_seconds ?? 60);
    tt.seed = Number(payload.seed ?? 42);
    tt.method = job.method || 'mrv_fc';
    for (let s = 1; s <= 5; s++) tt.valid[s] = true;
  }

  if (job.status === 'done' && job.outcome === 'success' && snapshot && evaluated) {
    tt.timetable = evaluated.timetable;
    tt.originalTimetable = structuredClone(evaluated.timetable);
    tt.skipped = evaluated.skipped || [];
    tt.clashes = evaluated.clashes || [];
    tt.violations = evaluated.violations || [];
    tt.verified = Boolean(evaluated.verified);
    tt.colors = evaluated.colors || {};
    tt.daySlots = evaluated.day_slots || [];
    tt.dateOptions = evaluated.date_options || [];
    tt.sessionOptions = evaluated.session_options || [];
    tt.roomAllocations = evaluated.room_allocations || [];
    tt.allocationsByCourse = evaluated.allocations_by_course || {};
    tt.roomsUsed = Number(evaluated.rooms_used || 0);
    tt.courseSections = evaluated.course_sections || {};
    tt.scheduleDay = '';
    tt.roomAllocDay = '';
    tt.resultMeta = {
      method: job.method,
      duration_seconds: Number(job.duration_seconds || 0),
      outcome: 'verified',
      stats: snapshot.stats || {},
    };
    tt.valid[6] = true;
    tt.valid[7] = tt.verified;
    tt.step = 7;
    if (tt.verified) {
      store.handoffTimetable = tt.timetable;
      store.handoffInputs = tt.inputs;
    }
  } else {
    tt.step = 6;
  }
}

function renderStep1Dates() {
  const tt = store.tt;
  const guide = store.bootstrap.guide;
  const help = guide.help;
  const today = store.bootstrap.today;
  const startVal = tt.dates[0] || today;
  const endVal = tt.dates[tt.dates.length - 1] || today;
  const hasWeekends = tt.dates.some((d) => {
    const day = new Date(d + 'T00:00:00Z').getUTCDay();
    return day === 0 || day === 6;
  });

  const sampleCard = !tt.valid[1] && !store.sampleLoaded ? renderEmptySampleCard('tt-sample-shortcut-1') : '';
  const pastWarning =
    tt.valid[1] && tt.dates.some((d) => d < today)
      ? `<div class="alert alert-warn">One or more selected exam dates are in the past.</div>`
      : '';
  const okBanner =
    tt.valid[1] && tt.dates.length
      ? `
      <div class="alert alert-ok">
        <div>
          <strong>${esc(guide.looks_good)}</strong> ${tt.dates.length} exam date(s) selected.
        </div>
      </div>
      <div class="chip-list">
        ${tt.dates
          .map((d) => `<span class="date-chip">${esc(formatDateWithWeekday(d).shortDay)} ${esc(d)}</span>`)
          .join('')}
      </div>
    `
      : '';

  return `
    ${sampleCard}
    <form class="card" id="tt-form-dates">
      <div class="form-grid-2">
        <div class="field">
          <label class="field-label" for="tt-start-date">First exam day</label>
          <input class="input" type="date" id="tt-start-date" value="${esc(startVal)}" title="${esc(help.start_date[0])}" required>
          <span class="field-hint">${esc(help.start_date[1])}</span>
        </div>
        <div class="field">
          <label class="field-label" for="tt-end-date">Last exam day</label>
          <input class="input" type="date" id="tt-end-date" value="${esc(endVal)}" title="${esc(help.end_date[0])}" required>
          <span class="field-hint">${esc(help.end_date[1])}</span>
        </div>
      </div>
      <label class="checkbox-row">
        <input type="checkbox" id="tt-weekends" ${hasWeekends ? 'checked' : ''}>
        <span>Include weekends</span>
        <span class="field-hint" style="margin-left:auto;">${esc(help.weekends[1])}</span>
      </label>
      <div id="tt-dates-msg"></div>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">Save dates</button>
      </div>
    </form>
    ${pastWarning}
    ${okBanner}
  `;
}

function renderStep2Times() {
  const tt = store.tt;
  const guide = store.bootstrap.guide;
  const help = guide.help;

  const okBanner = tt.valid[2]
    ? `<div class="alert alert-ok"><div><strong>${esc(guide.looks_good)}</strong> Day window ${esc(tt.dayStart)}–${esc(tt.dayEnd)}, waiting period ${tt.waitMinutes} min.</div></div>`
    : '';

  return `
    <form class="card" id="tt-form-times">
      <div class="form-grid-2">
        <div class="field">
          <label class="field-label" for="tt-day-start">Day starts</label>
          <input class="input" type="time" id="tt-day-start" value="${esc(tt.dayStart)}" step="900" required>
          <span class="field-hint">${esc(help.day_start[1])}</span>
        </div>
        <div class="field">
          <label class="field-label" for="tt-day-end">Day ends</label>
          <input class="input" type="time" id="tt-day-end" value="${esc(tt.dayEnd)}" step="900" required>
          <span class="field-hint">${esc(help.day_end[1])}</span>
        </div>
      </div>
      <div class="field" style="max-width:360px;">
        <label class="field-label" for="tt-wait">Break between exams (waiting period in minutes)</label>
        ${renderNumberStepper({ id: 'tt-wait', value: tt.waitMinutes, min: 0, max: 120, step: 5, required: true })}
        <span class="field-hint">${esc(help.wait[1])}</span>
      </div>
      <details class="accordion">
        <summary>Advanced: scheduling preferences (optional)</summary>
        <div class="accordion-body">
          <div class="form-grid-2">
            <div class="field">
              <label class="field-label" for="tt-alpha">Keep the exam week short (0–5 levels)</label>
              ${renderNumberStepper({ id: 'tt-alpha', value: tt.alpha, min: 0, max: 5, step: 1 })}
              <span class="field-hint">${esc(help.alpha[1])}</span>
            </div>
            <div class="field">
              <label class="field-label" for="tt-beta">Rest days between exams (0–3 days)</label>
              ${renderNumberStepper({ id: 'tt-beta', value: tt.beta, min: 0, max: 3, step: 0.5 })}
              <span class="field-hint">${esc(help.beta[1])}</span>
            </div>
          </div>
        </div>
      </details>
      <div id="tt-times-msg"></div>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">Save times</button>
      </div>
    </form>
    ${okBanner}
  `;
}

function renderStep3Courses() {
  const tt = store.tt;
  const guide = store.bootstrap.guide;
  const help = guide.help;
  const rowsList = tt.courses.length
    ? tt.courses
    : [{ course_code: '', section: '', teacher_name: '', duration_minutes: 120 }];

  const rowsHtml = rowsList
    .map(
      (c, idx) => `
      <tr data-course-row="${idx}">
        <td>
          <input class="input input-sm tt-course-code" type="text" placeholder="e.g. C001" value="${esc(c.course_code)}">
        </td>
        <td>
          <input class="input input-sm tt-course-section" type="text" placeholder="e.g. BSCS-A" value="${esc(c.section || '')}">
        </td>
        <td>
          <input class="input input-sm tt-course-teacher" type="text" placeholder="e.g. Dr. Nadia Khan" value="${esc(c.teacher_name || '')}">
        </td>
        <td>
          <input class="input input-sm tt-course-dur" type="number" min="1" max="600" step="1" value="${esc(c.duration_minutes)}">
        </td>
        <td style="width:90px;">
          <button type="button" class="btn btn-outline btn-sm tt-del-course-btn" data-row="${idx}">Remove</button>
        </td>
      </tr>
    `
    )
    .join('');

  let previewHtml = '';
  if (tt.valid[3] && tt.sessionPreview) {
    const p = tt.sessionPreview;
    const sessRows = p.sessions
      .map((s) => `<tr><td>${s.session}</td><td>${esc(s.start)}</td><td>${esc(s.end)}</td></tr>`)
      .join('');
    previewHtml = `
      <div class="alert alert-ok">
        <div><strong>${esc(guide.looks_good)}</strong> ${tt.courses.length} course(s) saved.</div>
      </div>
      <div class="card">
        <h3>Session preview</h3>
        <p class="field-hint">Longest exam ${p.longest} min, waiting period ${p.wait_minutes} min, ${p.per_day} session(s)/day.</p>
        ${
          p.sessions.length
            ? `<div class="table-scroll"><table class="data-table"><thead><tr><th>Session</th><th>Start</th><th>End</th></tr></thead><tbody>${sessRows}</tbody></table></div>`
            : `<div class="alert alert-warn">${esc(guide.msg.tt_day_too_short)}</div>`
        }
      </div>
    `;
  }

  return `
    <form class="card" id="tt-form-courses">
      <div class="card-header-row">
        <div>
          <h3>Course list</h3>
          <span class="field-hint">${esc(help.courses_table[1])}</span>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" id="tt-add-course-btn">+ Add course</button>
      </div>
      <div class="table-scroll table-scroll-bounded">
        <table class="data-table" id="tt-courses-table">
          <thead>
            <tr><th>Course code</th><th>Section</th><th>Teacher</th><th>Duration (min)</th><th>Action</th></tr>
          </thead>
          <tbody id="tt-courses-tbody">${rowsHtml}</tbody>
        </table>
      </div>
      ${renderDropzone({
        id: 'tt-courses-file',
        label: 'Or upload courses.csv (replaces table above)',
        accept: '.csv',
        required: false,
        templateHref: '/api/templates/courses.csv',
        templateName: 'courses.csv',
        hint: help.courses_file[1],
      })}
      <div id="tt-courses-errors"></div>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">Save courses</button>
      </div>
    </form>
    ${previewHtml}
  `;
}

function renderStep4Students() {
  const tt = store.tt;
  const guide = store.bootstrap.guide;
  const help = guide.help;

  const sampleCard =
    tt.inputs === null && !store.sampleLoaded ? renderEmptySampleCard('tt-sample-shortcut-4') : '';

  const cleanCard = tt.cleanPending
    ? renderCleaningFixesCard(tt.cleanPending.changes, 'tt-apply-fixes-btn')
    : '';

  const errHtml = tt.errors && tt.errors.length ? renderErrorsTable(tt.errors) : '';

  const okBanner =
    tt.valid[4] && tt.inputs
      ? `<div class="alert alert-ok"><div><strong>${esc(guide.looks_good)}</strong> ${tt.inputs.students.length} students, ${tt.inputs.courses.length} courses, ${tt.inputs.rooms.length} rooms loaded.</div></div>`
      : '';

  const expectedCodes = (tt.courses || []).map((c) => c.course_code).filter(Boolean);
  const loadedAttCodes = tt.inputs ? Object.keys(tt.inputs.attendance || {}) : [];

  return `
    ${sampleCard}
    <form class="card" id="tt-form-students">
      <div class="card-grid-2">
        <div class="card" style="box-shadow:none;">
          <h3>Students &amp; class attendance</h3>
          ${renderDropzone({
            id: 'tt-students-file',
            label: 'Student list (students.csv)',
            accept: '.csv',
            required: true,
            templateHref: '/api/templates/students.csv',
            templateName: 'students.csv',
            hint: help.students_file[1],
            loadedText: tt.inputs ? `Loaded: ${tt.inputs.students.length} students` : '',
          })}
          ${renderDropzone({
            id: 'tt-attendance-files',
            label: 'Attendance lists (attendance_<course>.csv)',
            accept: '.csv',
            multiple: true,
            required: true,
            templateHref: '/api/templates/attendance_C001.csv',
            templateName: 'attendance_C001.csv',
            hint: help.attendance_files[1],
            loadedText: tt.inputs ? `Loaded: ${loadedAttCodes.length} course list(s)` : '',
            expectedCodes,
            loadedCodes: loadedAttCodes,
          })}
        </div>

        <div class="card" style="box-shadow:none;">
          <h3>Campus buildings &amp; exam rooms</h3>
          ${renderDropzone({
            id: 'tt-buildings-file',
            label: 'Campus buildings (buildings.csv)',
            accept: '.csv',
            required: true,
            templateHref: '/api/templates/buildings.csv',
            templateName: 'buildings.csv',
            hint: help.buildings_file[1],
            loadedText: tt.inputs ? `Loaded: ${tt.inputs.buildings.length} building(s)` : '',
          })}
          ${renderDropzone({
            id: 'tt-rooms-file',
            label: 'Exam rooms (rooms.csv)',
            accept: '.csv',
            required: true,
            templateHref: '/api/templates/rooms.csv',
            templateName: 'rooms.csv',
            hint: help.rooms_file[1],
            loadedText: tt.inputs ? `Loaded: ${tt.inputs.rooms.length} room(s)` : '',
          })}
          ${renderDropzone({
            id: 'tt-blocked-file',
            label: 'Unavailable or broken seats (blocked.csv)',
            accept: '.csv',
            required: false,
            templateHref: '/api/templates/blocked.csv',
            templateName: 'blocked.csv',
            hint: help.blocked_file[1],
            loadedText: tt.inputs ? `Loaded: ${tt.inputs.blocked.length} blocked seat(s)` : '',
          })}
        </div>
      </div>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">Check files</button>
      </div>
    </form>
    ${cleanCard}
    ${errHtml}
    ${okBanner}
  `;
}

function renderStep5Readiness() {
  const tt = store.tt;
  if (!tt.inputs) {
    return renderEmptySampleCard('tt-sample-shortcut-5');
  }
  const guide = store.bootstrap.guide;
  const help = guide.help;

  const layout = tt.seatingLayout || 'column_alternating';
  const isCol = layout === 'column_alternating';
  const colMin = isCol ? 0 : 1;
  const colHint = isCol
    ? 'Empty columns between occupied columns (0–5)'
    : 'Minimum 1 empty column between students (1–5)';
  const rowHint = isCol
    ? 'Minimum empty rows between students in the same column (0–5)'
    : 'Empty rows between occupied rows (0–5)';

  return `
    <form class="card" id="tt-form-readiness">
      <div class="field" style="margin-bottom:16px;">
        <span class="field-label">How should courses be arranged in a room?</span>
        <div class="radio-group">
          <label class="radio-card">
            <input type="radio" name="tt-seating-layout" value="column_alternating" ${isCol ? 'checked' : ''}>
            <span><strong>Alternate by columns (Default)</strong><br><small class="field-hint">Each column has one course (Col 1: Course A, Col 2: Course B, Col 3: Course A). Recommended with 1 empty row between students.</small></span>
          </label>
          <label class="radio-card">
            <input type="radio" name="tt-seating-layout" value="row_alternating" ${!isCol ? 'checked' : ''}>
            <span><strong>Alternate by rows</strong><br><small class="field-hint">Each row has one course (Row 1: Course A, Row 2: Course B, Row 3: Course A). Recommended with 1 empty column between students.</small></span>
          </label>
        </div>
      </div>
      <div class="form-grid-3">
        <div class="field">
          <label class="field-label" for="tt-gap">Empty-row gap</label>
          ${renderNumberStepper({ id: 'tt-gap', value: tt.gap, min: 0, max: 5, step: 1 })}
          <span class="field-hint" id="tt-gap-hint">${esc(rowHint)}</span>
        </div>
        <div class="field">
          <label class="field-label" for="tt-col-gap">Empty-column gap</label>
          ${renderNumberStepper({ id: 'tt-col-gap', value: tt.colGap, min: colMin, max: 5, step: 1, required: true })}
          <span class="field-hint" id="tt-col-gap-hint">${esc(colHint)}</span>
        </div>
        <div class="field">
          <label class="field-label" for="tt-max-courses">Max courses per room</label>
          ${renderNumberStepper({ id: 'tt-max-courses', value: tt.maxCoursesPerRoom, min: 1, max: 4, step: 1 })}
          <span class="field-hint">${esc(help.max_courses_per_room[1])}</span>
        </div>
      </div>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">Save settings &amp; recheck</button>
      </div>
    </form>
    <div class="card">
      <h3>Readiness summary</h3>
      ${renderReadinessList(tt.readiness)}
    </div>
    <div class="alert alert-ok">
      <div><strong>${esc(guide.looks_good)}</strong> ${esc(guide.msg.ready_timetable)}</div>
    </div>
  `;
}

function renderJobPanelHtml(job) {
  if (!job) return '';
  const st = job.status;
  const pct = Math.round(Math.max(0, Math.min(1, Number(job.progress || 0))) * 100);
  const qPos = job.queue_position;
  const gen = job.generation;
  const guide = store.bootstrap.guide;

  let title = '';
  let badge = '';
  if (st === 'pending') {
    title = `Queued (position ${qPos || 1} in queue)…`;
    badge = severityBadge('info', 'QUEUED');
  } else if (st === 'running') {
    title = `Solving & verifying run ${job.run_id}…`;
    badge = severityBadge('info', 'RUNNING');
  } else if (st === 'done') {
    title = `Finished: ${humanOutcome(job.outcome)}`;
    badge = job.outcome === 'success' ? severityBadge('ok', 'VERIFIED') : severityBadge('hard', job.outcome);
  } else {
    title = 'Failed';
    badge = severityBadge('hard', 'FAILED');
  }

  let extra = '';
  if (st === 'done' && job.outcome !== 'success') {
    const out = job.outcome || 'limit_reached';
    extra = `
      <div class="alert alert-error">
        <div>
          <strong>Run did not verify: ${esc(out)}</strong><br>
          <span>${esc(guide.outcome_help[out] || guide.not_verified_note)}</span>
          ${job.error ? `<br><small>${esc(job.error)}</small>` : ''}
        </div>
      </div>
      <div class="alert alert-info"><span>${esc(guide.msg.tt_failed_card)}</span></div>
    `;
  } else if (st === 'failed') {
    extra = `
      <div class="alert alert-error">
        <div>
          <strong>Job failed after maximum attempts.</strong><br>
          <span>${esc(guide.outcome_help.failed)}</span>
          ${job.error ? `<br><small>${esc(job.error)}</small>` : ''}
        </div>
      </div>
    `;
  }

  return `
    <div class="card">
      <div class="card-header-row">
        <h3>${esc(title)}</h3>
        ${badge}
      </div>
      <p class="field-hint">
        Run ID: <code>${esc(job.run_id)}</code> · Status: <strong>${esc(st)}</strong> ·
        Queue position: <strong>${qPos ?? '—'}</strong> · Worker: <code>${esc(job.worker_id || 'waiting')}</code>
      </p>
      <div class="progress-track"><div class="progress-fill" style="width:${pct}%;"></div></div>
      <p class="field-hint">Progress: ${pct}%${gen !== null && gen !== undefined ? ` (GA generation ${gen})` : ''}</p>
      ${extra}
    </div>
  `;
}

function renderStep6Generate() {
  const tt = store.tt;
  const guide = store.bootstrap.guide;
  const help = guide.help;

  const rec = tt.recommendation;
  const recBanner = rec
    ? `<div class="alert alert-info"><div><strong>Auto solver:</strong> ${esc(rec.method_name)} — ${esc(rec.reason)}</div></div>`
    : '';

  const methodRadios = METHODS.map(
    ([val, lbl]) => `
    <label class="radio-card">
      <input type="radio" name="tt-method" value="${val}" ${tt.method === val ? 'checked' : ''}>
      <span>${esc(lbl)}</span>
    </label>
  `
  ).join('');

  return `
    ${recBanner}
    <form class="card" id="tt-form-generate">
      <div class="field">
        <span class="field-label">What do you want to do?</span>
        <div class="radio-group">
          <label class="radio-card">
            <input type="radio" name="tt-mode" value="generate" ${tt.mode === 'generate' ? 'checked' : ''}>
            <span>Generate a new timetable</span>
          </label>
          <label class="radio-card">
            <input type="radio" name="tt-mode" value="upload" ${tt.mode === 'upload' ? 'checked' : ''}>
            <span>Check my own timetable</span>
          </label>
        </div>
      </div>

      <div id="tt-upload-own-box" ${tt.mode === 'upload' ? '' : 'hidden'}>
        ${renderDropzone({
          id: 'tt-upload-file',
          label: 'Your timetable (.csv or .xlsx)',
          accept: '.csv,.xlsx',
          required: true,
          templateHref: '/api/templates/timetable_upload.csv',
          templateName: 'timetable_upload.csv',
          hint: help.timetable_file[1],
        })}
      </div>

      <details class="accordion">
        <summary>Advanced options (solver, time limit &amp; seed)</summary>
        <div class="accordion-body">
          <div class="field">
            <span class="field-label">Method</span>
            <div class="radio-group">${methodRadios}</div>
          </div>
          <div class="form-grid-2">
            <div class="field">
              <label class="field-label" for="tt-time-limit">Time limit (seconds)</label>
              ${renderNumberStepper({ id: 'tt-time-limit', value: tt.timeLimit, min: 5, max: 600, step: 5 })}
              <span class="field-hint">${esc(help.time_limit[1])}</span>
            </div>
            <div class="field">
              <label class="field-label" for="tt-seed">GA seed</label>
              ${renderNumberStepper({ id: 'tt-seed', value: tt.seed, min: 0, step: 1 })}
              <span class="field-hint">${esc(help.seed[1])}</span>
            </div>
          </div>
        </div>
      </details>

      <div id="tt-generate-errors"></div>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary" id="tt-generate-btn" ${tt.job && (tt.job.status === 'pending' || tt.job.status === 'running') ? 'disabled' : ''}>
          ${
            tt.job && (tt.job.status === 'pending' || tt.job.status === 'running')
              ? 'Generating…'
              : tt.mode === 'upload'
              ? 'Check timetable'
              : 'Generate'
          }
        </button>
      </div>
    </form>
    <div id="tt-job-panel">${renderJobPanelHtml(tt.job)}</div>
  `;
}

function renderStep7Review() {
  const tt = store.tt;
  const guide = store.bootstrap.guide;
  const entries = tt.timetable || [];
  const meta = tt.resultMeta || { method: 'mrv_fc', duration_seconds: 0 };
  const roomAllocs = tt.roomAllocations || [];
  const allocByCourse = tt.allocationsByCourse || {};
  const roomsUsed =
    Number(tt.roomsUsed || 0) ||
    new Set(roomAllocs.map((r) => `${r.building_id}-${r.room_id}`)).size;

  const distinctDays = new Set(entries.map((e) => e.date)).size;
  const mInfo = shortMethodInfo(meta.method);
  const kpis = [
    ['Method', mInfo.short, { sub: mInfo.sub, title: mInfo.full, isText: true }],
    ['Time', `${Number(meta.duration_seconds || 0).toFixed(2)} s`],
    ['Days used', String(distinctDays)],
    ['Exams', String(entries.length)],
    ['Rooms assigned', String(roomsUsed)],
  ];

  const clashCount = Math.max(tt.clashes.length, tt.violations.length);
  const outcomeText = tt.verified ? 'Verified' : `not verified (${clashCount} clash(es) remain)`;

  const statusBanner = tt.verified
    ? `<div class="alert alert-ok"><div><strong>${esc(guide.msg.tt_all_good)}</strong></div></div>`
    : `<div class="alert alert-error"><div><strong>Timetable — not verified (${clashCount} clash(es))</strong></div></div>`;

  const slotPills = (tt.daySlots || [])
    .map((s, i) => `<span class="slot-pill">S${i + 1} · ${esc(s.start)}</span>`)
    .join('');

  const clashCodes = new Set(tt.clashes.map((c) => c.course_code));
  const sortedDays = Array.from(new Set(entries.map((e) => e.date))).sort();
  if (tt.scheduleDay !== '__all__' && (!tt.scheduleDay || !sortedDays.includes(tt.scheduleDay))) {
    tt.scheduleDay = sortedDays[0] || '';
  }
  const schedCounts = {};
  const clashDays = new Set();
  for (const d of sortedDays) {
    const dItems = entries.filter((e) => e.date === d);
    schedCounts[d] = dItems.length;
    if (dItems.some((e) => clashCodes.has(e.course_code))) clashDays.add(d);
  }
  const schedVisibleDays =
    tt.scheduleDay === '__all__' ? sortedDays : tt.scheduleDay ? [tt.scheduleDay] : [];
  const schedFilterHtml = renderDayFilterBar({
    id: 'tt-sched-day-select',
    days: sortedDays,
    selectedDay: tt.scheduleDay,
    countsByDay: schedCounts,
    countUnit: 'exam(s)',
    alertDays: clashDays,
    includeAll: true,
  });

  const examDayCardsInner = schedVisibleDays
    .map((day) => {
      const dayEntries = entries
        .filter((e) => e.date === day)
        .sort((a, b) => a.start.localeCompare(b.start) || a.course_code.localeCompare(b.course_code));
      const { weekday } = formatDateWithWeekday(day);
      const dayStudents = dayEntries.reduce((acc, e) => acc + Number(e.student_count || 0), 0);
      const hasClash = dayEntries.some((e) => clashCodes.has(e.course_code));
      const hasMoved = dayEntries.some((e) => e.pinned);
      const badge = hasClash
        ? severityBadge('hard', 'Clash')
        : hasMoved
        ? severityBadge('soft', 'Edited')
        : '';

      const rows = dayEntries
        .map((e) => {
          const dateOpts = (tt.dateOptions || [])
            .map(
              (d) => `<option value="${esc(d)}" ${d === e.date ? 'selected' : ''}>${esc(d)}</option>`
            )
            .join('');
          const sessOpts = (tt.sessionOptions || [1])
            .map(
              (n) =>
                `<option value="${n}" ${n === Number(e.session_index) + 1 ? 'selected' : ''}>S${n}</option>`
            )
            .join('');
          const alloc = allocByCourse[e.course_code] || {};
          const sec = e.section || tt.courseSections?.[e.course_code] || '—';
          const teacher = e.teacher_name || alloc.teacher_name || '—';
          const bDisp = e.building_display || alloc.building_display || '—';
          const fDisp = e.floor_display !== undefined && e.floor_display !== '' ? e.floor_display : (alloc.floor_display || '—');
          const rDisp = e.room_display || alloc.room_display || '—';
          return `
            <tr>
              <td><select class="select select-sm tt-move-date" data-course="${esc(e.course_code)}" data-orig-sess="${Math.max(0, Number(e.session_index))}">${dateOpts}</select></td>
              <td><select class="select select-sm tt-move-sess" data-course="${esc(e.course_code)}" data-orig-date="${esc(e.date)}">${sessOpts}</select></td>
              <td>${esc(e.start)}</td>
              <td>${esc(e.end)}</td>
              <td><strong>${esc(e.course_code)}</strong></td>
              <td>${esc(sec)}</td>
              <td>${esc(teacher)}</td>
              <td>${Number(e.student_count)}</td>
              <td>${esc(bDisp)}</td>
              <td>${esc(fDisp)}</td>
              <td>${esc(rDisp)}</td>
            </tr>
          `;
        })
        .join('');

      return `
        <div class="day-card">
          <div class="day-banner">
            <div class="day-title">${esc(day)} (${esc(weekday)})</div>
            <div class="day-meta">
              <span>${dayEntries.length} exam(s) · ${dayStudents} student seats</span>
              ${badge}
            </div>
          </div>
          <div class="table-scroll table-scroll-bounded">
            <table class="data-table">
              <thead>
                <tr><th>Date</th><th>Session</th><th>Start</th><th>End</th><th>Course</th><th>Section</th><th>Teacher</th><th>Students</th><th>Building</th><th>Floor</th><th>Room(s)</th></tr>
              </thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        </div>
      `;
    })
    .join('');

  const examDayCardsHtml = `
    ${schedFilterHtml}
    ${
      tt.scheduleDay === '__all__' && schedVisibleDays.length > 1
        ? `<div class="day-cards-viewport">${examDayCardsInner}</div>`
        : examDayCardsInner
    }
  `;

  const allocDays = Array.from(new Set(roomAllocs.map((r) => r.date))).sort();
  if (tt.roomAllocDay !== '__all__' && (!tt.roomAllocDay || !allocDays.includes(tt.roomAllocDay))) {
    tt.roomAllocDay = allocDays[0] || '';
  }
  const allocCounts = {};
  for (const d of allocDays) {
    allocCounts[d] = roomAllocs.filter((r) => r.date === d).length;
  }
  const allocVisibleDays =
    tt.roomAllocDay === '__all__' ? allocDays : tt.roomAllocDay ? [tt.roomAllocDay] : [];
  const allocFilterHtml = renderDayFilterBar({
    id: 'tt-alloc-day-select',
    days: allocDays,
    selectedDay: tt.roomAllocDay,
    countsByDay: allocCounts,
    countUnit: 'room block(s)',
    includeAll: true,
  });
  const roomAllocInner = allocVisibleDays
    .map((day) => {
      const dayRows = roomAllocs.filter((r) => r.date === day);
      const { weekday } = formatDateWithWeekday(day);
      const totalSeated = dayRows.reduce((acc, r) => acc + Number(r.students_seated || 0), 0);
      return `
        <div class="day-card">
          <div class="day-banner">
            <div class="day-title">${esc(day)} (${esc(weekday)})</div>
            <div class="day-meta">${dayRows.length} room block(s) · ${totalSeated} student seatings</div>
          </div>
          <div class="table-scroll table-scroll-bounded">
            <table class="data-table">
              <thead>
                <tr><th>Start</th><th>End</th><th>Building</th><th>Floor</th><th>Room</th><th>Course</th><th>Section</th><th>Teacher</th><th>Seated</th><th>Rows used</th></tr>
              </thead>
              <tbody>
                ${dayRows
                  .map(
                    (r) =>
                      `<tr><td>${esc(r.start)}</td><td>${esc(r.end)}</td><td>${esc(r.building_display || r.building_id)}</td><td>${esc(r.floor)}</td><td>${esc(r.room_id)}</td><td><strong>${esc(r.course_code)}</strong></td><td>${esc(r.section || '—')}</td><td>${esc(r.teacher_name || '—')}</td><td>${Number(r.students_seated)}</td><td>${esc(r.rows_used)}</td></tr>`
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
        </div>
      `;
    })
    .join('');

  const roomAllocCardsHtml = allocDays.length
    ? `
      ${allocFilterHtml}
      ${
        tt.roomAllocDay === '__all__' && allocVisibleDays.length > 1
          ? `<div class="day-cards-viewport">${roomAllocInner}</div>`
          : roomAllocInner
      }
    `
    : `<p class="field-hint">${tt.verified ? 'No room blocks assigned yet.' : 'Fix all clashes to compute verified room allocations.'}</p>`;

  const hasPinned = entries.some((e) => e.pinned) && tt.originalTimetable;

  const skippedHtml =
    tt.skipped && tt.skipped.length
      ? `<div class="alert alert-warn"><span>${esc(guide.msg.tt_skipped + tt.skipped.join(', '))}</span></div>`
      : '';

  let clashesHtml = '';
  if (tt.clashes && tt.clashes.length) {
    const cards = tt.clashes
      .map((item, idx) => {
        const opts = [
          ...(item.valid_slots || []).map(
            (s) =>
              `<option value="${esc(s.date)}::${s.session_index}">${esc(s.label)}</option>`
          ),
          `<option value="skip">${esc(guide.skip_option)}</option>`,
        ].join('');
        return `
          <div class="clash-card">
            <div>
              ${severityBadge('hard', item.rule)}
              <strong>${esc(item.course_code)}:</strong> ${esc(item.detail)}
            </div>
            ${!item.valid_slots?.length ? `<p class="field-hint">${esc(guide.no_valid_slot)}</p>` : ''}
            <div class="clash-controls">
              <select class="select select-sm" id="tt-clash-pick-${idx}">${opts}</select>
              <button type="button" class="btn btn-primary btn-sm tt-apply-clash-btn" data-idx="${idx}" data-course="${esc(item.course_code)}">Apply</button>
            </div>
          </div>
        `;
      })
      .join('');
    clashesHtml = `
      <div class="card">
        <h3>${esc(guide.msg.tt_clashes_heading)}</h3>
        <p class="field-hint">${esc(guide.clash_help)}</p>
        ${cards}
      </div>
    `;
  } else if (tt.violations && tt.violations.length) {
    clashesHtml = `
      <div class="card">
        <div class="alert alert-error"><span>${esc(guide.msg.tt_verifier_breaks)}</span></div>
        ${tt.violations
          .slice(0, 5)
          .map((v) => `<p class="field-hint">${esc(v.message || v.detail || JSON.stringify(v))}</p>`)
          .join('')}
      </div>
    `;
  }

  const today = store.bootstrap.today;
  const downloadsHtml = tt.verified
    ? `
      <div class="card">
        <div class="card-header-row">
          <h3>Download your files</h3>
          <button type="button" class="btn btn-primary" id="tt-send-seating-btn">Send to Seating &rarr;</button>
        </div>
        <div class="download-list">
          <div class="download-row">
            <strong>Timetable Schedule (Excel — all days, Section, Teacher &amp; Venue)</strong>
            <button type="button" class="btn btn-secondary btn-sm tt-dl-btn" data-fmt="schedule_xlsx" data-name="timetable_schedule_${today}.xlsx">Download .xlsx</button>
          </div>
          <div class="download-row">
            <strong>Timetable Visual Report (PDF — Calendar Grid, Section &amp; Venue)</strong>
            <button type="button" class="btn btn-secondary btn-sm tt-dl-btn" data-fmt="pdf" data-name="timetable_${today}.pdf">Download .pdf</button>
          </div>
        </div>
      </div>
    `
    : `<div class="alert alert-info"><span>${esc(guide.msg.tt_xlsx_later)}</span></div>`;

  const activeTab = tt.activeTab === 'rooms' ? 'rooms' : 'schedule';

  return `
    ${renderKpiCards(kpis)}
    <div class="card">
      <strong>What happened</strong>
      <p class="field-hint">
        Method: ${esc(humanMethodName(meta.method))} · Time: ${Number(meta.duration_seconds || 0).toFixed(2)} s ·
        Outcome: ${esc(outcomeText)} · Worker: ${esc(tt.workerId || 'local-worker')}.
      </p>
      <p class="field-hint">
        Clashes found: ${tt.checkCount} · Clashes fixed: ${tt.fixedCount} · Exams skipped: ${tt.skipped.length}.
      </p>
    </div>
    ${statusBanner}
    <div class="card">
      <div class="panel-header-bar">
        <h3>Calendar grid</h3>
        ${slotPills ? `<div class="slot-strip">${slotPills}</div>` : ''}
      </div>
      <p class="field-hint">Visual overview showing Course, Section, and assigned Building / Floor / Room(s).</p>
      ${renderCalendarGrid(entries, tt.colors || {}, { allocationsByCourse: allocByCourse, courseSections: tt.courseSections || {} })}
    </div>
    <div class="card">
      <div class="card-header-row">
        <div class="tabs-bar">
          <button type="button" class="tab-btn ${activeTab === 'schedule' ? 'active' : ''}" data-tt-tab="schedule">Exam schedule</button>
          <button type="button" class="tab-btn ${activeTab === 'rooms' ? 'active' : ''}" data-tt-tab="rooms">Room allocation</button>
        </div>
        ${hasPinned ? `<button type="button" class="btn btn-outline btn-sm" id="tt-reset-edits-btn">Reset edits</button>` : ''}
      </div>
      <p class="field-hint">
        ${
          activeTab === 'schedule'
            ? 'Broken by exam day. Change Date or Session to move an exam — venue allocations, visuals, and checks update automatically.'
            : 'Verified room allocation breakdown by exam day, matching Seating Arrangement room blocks.'
        }
      </p>
      ${activeTab === 'schedule' ? examDayCardsHtml : roomAllocCardsHtml}
    </div>
    ${skippedHtml}
    ${clashesHtml}
    ${downloadsHtml}
  `;
}

function attachStepHandlers(container) {
  const tt = store.tt;
  const rerender = () => renderTimetableView(container);
  initNumberSteppers(container);
  initDropzones(container);

  container.querySelectorAll('[data-step-jump]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!btn.classList.contains('step-clickable')) return;
      const target = Number(btn.getAttribute('data-step-jump'));
      if (target >= 1 && target <= 7) {
        stopPolling();
        tt.step = target;
        if (target === 5 && tt.inputs) {
          try {
            const res = await apiJson('/api/timetable/readiness', {
              method: 'POST',
              body: JSON.stringify({
                inputs: tt.inputs,
                settings: currentSettingsPayload(),
                time_limit_seconds: tt.timeLimit,
              }),
            });
            tt.readiness = res.items || [];
            tt.recommendation = res.recommendation || null;
            tt.valid[5] = true;
          } catch (err) {
            showToast(err.message, 'error');
          }
        }
        rerender();
      }
    });
  });

  const startOverBtn = document.getElementById('tt-start-over-btn');
  if (startOverBtn) {
    startOverBtn.addEventListener('click', () => {
      confirmModal({
        title: 'Confirm: Start over',
        body: 'Start over in Timetable Scheduler? Current inputs and results on this page will be cleared.',
        confirmLabel: 'Yes, start over',
        danger: true,
        onConfirm: startOverTimetable,
      });
    });
  }

  ['tt-sample-shortcut-1', 'tt-sample-shortcut-4', 'tt-sample-shortcut-5'].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('click', () => promptLoadSample(rerender));
  });

  document.getElementById('wizard-back-btn')?.addEventListener('click', () => {
    stopPolling();
    tt.step = Math.max(1, tt.step - 1);
    rerender();
  });

  document.getElementById('wizard-next-btn')?.addEventListener('click', async () => {
    stopPolling();
    tt.step = Math.min(7, tt.step + 1);
    if (tt.step === 5 && tt.inputs) {
      try {
        const res = await apiJson('/api/timetable/readiness', {
          method: 'POST',
          body: JSON.stringify({
            inputs: tt.inputs,
            settings: currentSettingsPayload(),
            time_limit_seconds: tt.timeLimit,
          }),
        });
        tt.readiness = res.items || [];
        tt.recommendation = res.recommendation || null;
        tt.valid[5] = true;
      } catch (err) {
        showToast(err.message, 'error');
      }
    } else if (tt.step === 6 && tt.inputs && !tt.recommendation) {
      try {
        const res = await apiJson('/api/timetable/readiness', {
          method: 'POST',
          body: JSON.stringify({
            inputs: tt.inputs,
            settings: currentSettingsPayload(),
            time_limit_seconds: tt.timeLimit,
          }),
        });
        tt.recommendation = res.recommendation || null;
      } catch {
        // non-fatal
      }
    }
    rerender();
  });

  // Step 1
  const formDates = document.getElementById('tt-form-dates');
  if (formDates) {
    formDates.addEventListener('submit', (e) => {
      e.preventDefault();
      const s = document.getElementById('tt-start-date').value;
      const end = document.getElementById('tt-end-date').value;
      const wk = document.getElementById('tt-weekends').checked;
      const msg = document.getElementById('tt-dates-msg');
      if (end < s) {
        tt.valid[1] = false;
        msg.innerHTML = `<div class="alert alert-error"><span>${esc(store.bootstrap.guide.msg.tt_last_before_first)}</span></div>`;
        return;
      }
      const chosen = datesBetween(s, end, wk);
      if (!chosen.length) {
        tt.valid[1] = false;
        msg.innerHTML = `<div class="alert alert-error"><span>${esc(store.bootstrap.guide.msg.tt_no_weekday)}</span></div>`;
        return;
      }
      if (JSON.stringify(chosen) !== JSON.stringify(tt.dates)) {
        resetTimetableResults();
      }
      tt.dates = chosen;
      tt.valid[1] = true;
      rerender();
    });
  }

  // Step 2
  const formTimes = document.getElementById('tt-form-times');
  if (formTimes) {
    formTimes.addEventListener('submit', (e) => {
      e.preventDefault();
      const dayStart = document.getElementById('tt-day-start').value;
      const dayEnd = document.getElementById('tt-day-end').value;
      const wait = Number(document.getElementById('tt-wait').value);
      const alpha = Number(document.getElementById('tt-alpha').value);
      const beta = Number(document.getElementById('tt-beta').value);
      const msg = document.getElementById('tt-times-msg');
      if (dayEnd <= dayStart) {
        tt.valid[2] = false;
        msg.innerHTML = `<div class="alert alert-error"><span>${esc(store.bootstrap.guide.msg.tt_day_before_start)}</span></div>`;
        return;
      }
      if (!Number.isFinite(alpha) || !Number.isInteger(alpha) || alpha < 0 || alpha > 5) {
        tt.valid[2] = false;
        msg.innerHTML = `<div class="alert alert-error"><span>Keep the exam week short must be a whole level between 0 and 5.</span></div>`;
        return;
      }
      if (
        !Number.isFinite(beta) ||
        beta < 0 ||
        beta > 3 ||
        Math.abs(beta * 2 - Math.round(beta * 2)) > 1e-9
      ) {
        tt.valid[2] = false;
        msg.innerHTML = `<div class="alert alert-error"><span>Rest days between exams must be between 0 and 3 days in 0.5-day increments.</span></div>`;
        return;
      }
      const changed = dayStart !== tt.dayStart || dayEnd !== tt.dayEnd || wait !== tt.waitMinutes;
      const weightsChanged = alpha !== tt.alpha || beta !== tt.beta;
      tt.dayStart = dayStart;
      tt.dayEnd = dayEnd;
      tt.waitMinutes = wait;
      tt.alpha = alpha;
      tt.beta = Math.round(beta * 2) / 2;
      if (changed || weightsChanged) resetTimetableResults();
      if (changed) tt.valid[5] = false;
      tt.valid[2] = true;
      rerender();
    });
  }

  // Step 3
  const coursesTbody = document.getElementById('tt-courses-tbody');
  if (coursesTbody) {
    const readCoursesRows = () =>
      Array.from(coursesTbody.querySelectorAll('tr')).map((tr) => ({
        course_code: tr.querySelector('.tt-course-code').value.trim(),
        section: tr.querySelector('.tt-course-section')?.value.trim() || '',
        teacher_name: tr.querySelector('.tt-course-teacher')?.value.trim() || '',
        duration_minutes: tr.querySelector('.tt-course-dur').value.trim(),
      }));

    document.getElementById('tt-add-course-btn')?.addEventListener('click', () => {
      tt.courses = [
        ...readCoursesRows(),
        { course_code: '', section: '', teacher_name: '', duration_minutes: 120 },
      ];
      rerender();
    });

    coursesTbody.querySelectorAll('.tt-del-course-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const idx = Number(btn.getAttribute('data-row'));
        const rows = readCoursesRows();
        rows.splice(idx, 1);
        tt.courses = rows;
        rerender();
      });
    });

    document.getElementById('tt-form-courses').addEventListener('submit', async (e) => {
      e.preventDefault();
      const uploadedCourseFiles = getDropzoneFiles('tt-courses-file');
      const errBox = document.getElementById('tt-courses-errors');
      try {
        let res;
        if (uploadedCourseFiles.length > 0) {
          const fd = new FormData();
          fd.append('file', uploadedCourseFiles[0]);
          res = await apiJson('/api/timetable/validate-courses', { method: 'POST', body: fd });
        } else {
          res = await apiJson('/api/timetable/validate-courses', {
            method: 'POST',
            body: JSON.stringify({ courses: readCoursesRows() }),
          });
        }
        if (!res.valid) {
          tt.valid[3] = false;
          errBox.innerHTML = renderErrorsTable(res.errors);
          return;
        }
        clearDropzones(['tt-courses-file']);
        const prevJson = JSON.stringify(tt.courses);
        tt.courses = res.courses;
        if (JSON.stringify(tt.courses) !== prevJson) {
          tt.inputs = null;
          tt.valid[4] = false;
          tt.valid[5] = false;
          resetTimetableResults();
        }
        tt.sessionPreview = await apiJson('/api/timetable/session-preview', {
          method: 'POST',
          body: JSON.stringify({
            day_start: tt.dayStart,
            day_end: tt.dayEnd,
            wait_minutes: tt.waitMinutes,
            courses: tt.courses,
          }),
        });
        tt.valid[3] = true;
        rerender();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }

  // Step 4
  const formStudents = document.getElementById('tt-form-students');
  if (formStudents) {
    formStudents.addEventListener('submit', async (e) => {
      e.preventDefault();
      const sFile = getDropzoneFiles('tt-students-file')[0];
      const attFiles = getDropzoneFiles('tt-attendance-files');
      const bFile = getDropzoneFiles('tt-buildings-file')[0];
      const rFile = getDropzoneFiles('tt-rooms-file')[0];
      const blFile = getDropzoneFiles('tt-blocked-file')[0];

      if (!sFile && !attFiles.length && !bFile && !rFile && !blFile && tt.inputs) {
        showToast(store.bootstrap.guide.msg.no_new_files, 'info');
        tt.valid[4] = true;
        rerender();
        return;
      }

      const fd = new FormData();
      fd.append('courses_json', JSON.stringify(tt.courses));
      if (tt.inputs) fd.append('existing_inputs_json', JSON.stringify(tt.inputs));
      if (sFile) fd.append('students', sFile);
      attFiles.forEach((f) => fd.append('attendance', f));
      if (bFile) fd.append('buildings', bFile);
      if (rFile) fd.append('rooms', rFile);
      if (blFile) fd.append('blocked', blFile);

      try {
        const res = await apiJson('/api/timetable/upload-data', { method: 'POST', body: fd });
        if (res.needs_clean_confirm) {
          tt.cleanPending = res;
          tt.errors = [];
          tt.valid[4] = false;
        } else if (!res.valid) {
          tt.cleanPending = null;
          tt.errors = res.errors || [];
          tt.inputs = null;
          tt.valid[4] = false;
          tt.valid[5] = false;
        } else {
          tt.cleanPending = null;
          tt.errors = [];
          tt.inputs = res.inputs;
          tt.valid[4] = true;
          clearDropzones([
            'tt-students-file',
            'tt-attendance-files',
            'tt-buildings-file',
            'tt-rooms-file',
            'tt-blocked-file',
          ]);
          resetTimetableResults();
        }
        rerender();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }

  document.getElementById('tt-apply-fixes-btn')?.addEventListener('click', async () => {
    if (!tt.cleanPending) return;
    try {
      const res = await apiJson('/api/timetable/confirm-cleaned', {
        method: 'POST',
        body: JSON.stringify({
          cleaned_tables: tt.cleanPending.cleaned_tables,
          courses: tt.courses,
          name_errors: tt.cleanPending.name_errors || [],
        }),
      });
      tt.cleanPending = null;
      if (!res.valid) {
        tt.errors = res.errors || [];
        tt.inputs = null;
        tt.valid[4] = false;
      } else {
        tt.errors = [];
        tt.inputs = res.inputs;
        tt.valid[4] = true;
        clearDropzones([
          'tt-students-file',
          'tt-attendance-files',
          'tt-buildings-file',
          'tt-rooms-file',
          'tt-blocked-file',
        ]);
        resetTimetableResults();
        showToast('Formatting fixes applied and files validated.', 'ok');
      }
      rerender();
    } catch (err) {
      showToast(err.message, 'error');
    }
  });

  // Step 5
  const formReady = document.getElementById('tt-form-readiness');
  if (formReady) {
    formReady.querySelectorAll('input[name="tt-seating-layout"]').forEach((r) => {
      r.addEventListener('change', () => {
        const nextLayout = r.value;
        const isCol = nextLayout === 'column_alternating';
        const gapEl = document.getElementById('tt-gap');
        const colEl = document.getElementById('tt-col-gap');
        const gapHint = document.getElementById('tt-gap-hint');
        const colHint = document.getElementById('tt-col-gap-hint');
        if (colEl) colEl.min = isCol ? '0' : '1';
        if (isCol) {
          if (Number(gapEl.value) === 0 && Number(colEl.value) === 1) {
            gapEl.value = '1';
            colEl.value = '0';
          }
        } else {
          if (Number(gapEl.value) === 1 && Number(colEl.value) === 0) {
            gapEl.value = '0';
            colEl.value = '1';
          } else if (Number(colEl.value) < 1) {
            colEl.value = '1';
          }
        }
        if (gapHint) {
          gapHint.textContent = isCol
            ? 'Minimum empty rows between students in the same column (0–5)'
            : 'Empty rows between occupied rows (0–5)';
        }
        if (colHint) {
          colHint.textContent = isCol
            ? 'Empty columns between occupied columns (0–5)'
            : 'Minimum 1 empty column between students (1–5)';
        }
      });
    });

    formReady.addEventListener('submit', async (e) => {
      e.preventDefault();
      const layoutEl = formReady.querySelector('input[name="tt-seating-layout"]:checked');
      const seatingLayout = layoutEl ? layoutEl.value : 'row_alternating';
      const isCol = seatingLayout === 'column_alternating';
      const gap = Number(document.getElementById('tt-gap').value);
      const colGap = Number(document.getElementById('tt-col-gap').value);
      const maxC = Number(document.getElementById('tt-max-courses').value);
      if (!Number.isFinite(colGap) || colGap < (isCol ? 0 : 1) || colGap > 5) {
        showToast(
          isCol ? 'Column gap must be between 0 and 5.' : 'Column gap must be at least 1 (1–5).',
          'error'
        );
        return;
      }
      if (!Number.isFinite(gap) || gap < 0 || gap > 5) {
        showToast('Empty-row gap must be between 0 and 5.', 'error');
        return;
      }
      if (
        seatingLayout !== (tt.seatingLayout || 'row_alternating') ||
        gap !== tt.gap ||
        colGap !== tt.colGap ||
        maxC !== tt.maxCoursesPerRoom
      ) {
        resetTimetableResults();
      }
      tt.seatingLayout = seatingLayout;
      tt.gap = gap;
      tt.colGap = colGap;
      tt.maxCoursesPerRoom = maxC;
      try {
        const res = await apiJson('/api/timetable/readiness', {
          method: 'POST',
          body: JSON.stringify({
            inputs: tt.inputs,
            settings: currentSettingsPayload(),
            time_limit_seconds: tt.timeLimit,
          }),
        });
        tt.readiness = res.items || [];
        tt.recommendation = res.recommendation || null;
        tt.valid[5] = true;
        rerender();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }

  // Step 6
  const formGen = document.getElementById('tt-form-generate');
  if (formGen) {
    formGen.querySelectorAll('input[name="tt-mode"]').forEach((r) => {
      r.addEventListener('change', () => {
        tt.mode = r.value;
        document.getElementById('tt-upload-own-box').hidden = tt.mode !== 'upload';
        document.getElementById('tt-generate-btn').textContent =
          tt.mode === 'upload' ? 'Check timetable' : 'Generate';
      });
    });

    formGen.addEventListener('submit', async (e) => {
      e.preventDefault();
      tt.mode = formGen.querySelector('input[name="tt-mode"]:checked').value;
      tt.method = formGen.querySelector('input[name="tt-method"]:checked').value;
      tt.timeLimit = Number(document.getElementById('tt-time-limit').value);
      tt.seed = Number(document.getElementById('tt-seed').value);
      const errBox = document.getElementById('tt-generate-errors');

      if (tt.mode === 'upload') {
        const file = getDropzoneFiles('tt-upload-file')[0];
        if (!file) {
          errBox.innerHTML = `<div class="alert alert-error"><span>${esc(store.bootstrap.guide.msg.tt_upload_first)}</span></div>`;
          return;
        }
        const fd = new FormData();
        fd.append('file', file);
        fd.append('inputs_json', JSON.stringify(tt.inputs));
        fd.append('settings_json', JSON.stringify(currentSettingsPayload()));
        try {
          const res = await apiJson('/api/timetable/check-upload', { method: 'POST', body: fd });
          if (!res.valid) {
            errBox.innerHTML = renderErrorsTable(res.errors);
            return;
          }
          clearDropzones(['tt-upload-file']);
          tt.activeRunId = null;
          tt.job = null;
          tt.timetable = res.timetable;
          tt.originalTimetable = structuredClone(res.timetable);
          tt.skipped = res.skipped || [];
          tt.clashes = res.clashes || [];
          tt.violations = res.violations || [];
          tt.verified = Boolean(res.verified);
          tt.colors = res.colors || {};
          tt.daySlots = res.day_slots || [];
          tt.dateOptions = res.date_options || [];
          tt.sessionOptions = res.session_options || [];
          tt.roomAllocations = res.room_allocations || [];
          tt.allocationsByCourse = res.allocations_by_course || {};
          tt.roomsUsed = Number(res.rooms_used || 0);
          tt.courseSections = res.course_sections || {};
          tt.checkCount = res.check_count || 0;
          tt.fixedCount = 0;
          tt.workerId = 'in-process-check';
          tt.resultMeta = { method: res.method, duration_seconds: 0.0, outcome: tt.verified ? 'verified' : 'not_verified' };
          tt.valid[6] = true;
          tt.valid[7] = tt.verified;
          tt.step = 7;
          if (tt.verified) {
            store.handoffTimetable = tt.timetable;
            store.handoffInputs = tt.inputs;
          }
          rerender();
        } catch (err) {
          showToast(err.message, 'error');
        }
        return;
      }

      // Generate queued job
      try {
        const res = await apiJson('/api/timetable/submit', {
          method: 'POST',
          body: JSON.stringify({
            inputs: tt.inputs,
            settings: currentSettingsPayload(),
            method: tt.method,
            time_limit_seconds: tt.timeLimit,
            seed: tt.seed,
          }),
        });
        tt.activeRunId = res.run_id;
        tt.job = res.job;
        window.dispatchEvent(new CustomEvent('sep:status-update'));
        const url = new URL(window.location.href);
        url.searchParams.set('run', res.run_id);
        url.hash = '#timetable';
        history.replaceState(null, '', url.toString());
        rerender();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });

    // Live 500ms polling when pending/running with inFlight guard
    if (tt.activeRunId && tt.job && (tt.job.status === 'pending' || tt.job.status === 'running')) {
      stopPolling();
      let pollErrors = 0;
      let inFlight = false;
      store.pollTimer = setInterval(async () => {
        if (inFlight) return;
        inFlight = true;
        try {
          const data = await apiJson(`/api/jobs/${encodeURIComponent(tt.activeRunId)}`);
          pollErrors = 0;
          tt.job = data.job;
          const panel = document.getElementById('tt-job-panel');
          if (panel) panel.innerHTML = renderJobPanelHtml(tt.job);
          if (tt.job.status === 'done' || tt.job.status === 'failed') {
            stopPolling();
            window.dispatchEvent(new CustomEvent('sep:status-update'));
            if (tt.job.status === 'done' && tt.job.outcome === 'success') {
              await restoreTimetableRun(tt.activeRunId);
              rerender();
            } else {
              rerender();
            }
          }
        } catch (err) {
          pollErrors += 1;
          if (pollErrors >= 3) {
            stopPolling();
            showToast(`Status polling stopped: ${err.message}`, 'warn');
            rerender();
          }
        } finally {
          inFlight = false;
        }
      }, 500);
    }
  }

  // Step 7 handlers
  container.querySelectorAll('[data-tt-tab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      tt.activeTab = btn.getAttribute('data-tt-tab') === 'rooms' ? 'rooms' : 'schedule';
      rerender();
    });
  });

  document.getElementById('tt-sched-day-select')?.addEventListener('change', (e) => {
    tt.scheduleDay = e.target.value;
    rerender();
  });

  document.getElementById('tt-alloc-day-select')?.addEventListener('change', (e) => {
    tt.roomAllocDay = e.target.value;
    rerender();
  });

  container.querySelectorAll('.day-pill[data-day-target]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.getAttribute('data-day-target');
      const val = btn.getAttribute('data-day-pick');
      if (target === 'tt-sched-day-select') {
        tt.scheduleDay = val;
        rerender();
      } else if (target === 'tt-alloc-day-select') {
        tt.roomAllocDay = val;
        rerender();
      }
    });
  });

  const applyMove = async (courseCode, choice) => {
    try {
      const movePayload = tt.activeRunId
        ? {
            run_id: tt.activeRunId,
            timetable: tt.timetable,
            skipped: tt.skipped,
            course_code: courseCode,
            choice,
          }
        : {
            inputs: tt.inputs,
            settings: currentSettingsPayload(),
            timetable: tt.timetable,
            skipped: tt.skipped,
            course_code: courseCode,
            choice,
          };
      const res = await apiJson('/api/timetable/move', {
        method: 'POST',
        body: JSON.stringify(movePayload),
      });
      if (!tt.originalTimetable) tt.originalTimetable = structuredClone(tt.timetable);
      tt.timetable = res.timetable;
      tt.skipped = res.skipped || [];
      tt.clashes = res.clashes || [];
      tt.violations = res.violations || [];
      tt.verified = Boolean(res.verified);
      tt.colors = res.colors || {};
      tt.daySlots = res.day_slots || [];
      tt.dateOptions = res.date_options || [];
      tt.sessionOptions = res.session_options || [];
      tt.roomAllocations = res.room_allocations || [];
      tt.allocationsByCourse = res.allocations_by_course || {};
      tt.roomsUsed = Number(res.rooms_used || 0);
      tt.courseSections = res.course_sections || {};
      tt.fixedCount += 1;
      tt.valid[7] = tt.verified;
      if (tt.verified) {
        store.handoffTimetable = tt.timetable;
        store.handoffInputs = tt.inputs;
      } else {
        store.handoffTimetable = null;
        store.handoffInputs = null;
      }
      rerender();
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  container.querySelectorAll('.tt-move-date').forEach((sel) => {
    sel.addEventListener('change', () => {
      const code = sel.getAttribute('data-course');
      const sess = Number(sel.getAttribute('data-orig-sess'));
      applyMove(code, { date: sel.value, session_index: sess });
    });
  });

  container.querySelectorAll('.tt-move-sess').forEach((sel) => {
    sel.addEventListener('change', () => {
      const code = sel.getAttribute('data-course');
      const day = sel.getAttribute('data-orig-date');
      applyMove(code, { date: day, session_index: Number(sel.value) - 1 });
    });
  });

  container.querySelectorAll('.tt-apply-clash-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.getAttribute('data-idx'));
      const code = btn.getAttribute('data-course');
      const val = document.getElementById(`tt-clash-pick-${idx}`).value;
      if (val === 'skip') {
        applyMove(code, 'skip');
      } else {
        const [d, s] = val.split('::');
        applyMove(code, { date: d, session_index: Number(s) });
      }
    });
  });

  document.getElementById('tt-reset-edits-btn')?.addEventListener('click', async () => {
    if (!tt.originalTimetable) return;
    tt.timetable = structuredClone(tt.originalTimetable);
    tt.skipped = [];
    tt.fixedCount = 0;
    try {
      const evalPayload = tt.activeRunId
        ? {
            run_id: tt.activeRunId,
            skipped: [],
          }
        : {
            inputs: tt.inputs,
            settings: currentSettingsPayload(),
            timetable: tt.timetable,
            skipped: [],
          };
      const res = await apiJson('/api/timetable/evaluate', {
        method: 'POST',
        body: JSON.stringify(evalPayload),
      });
      tt.timetable = res.timetable || tt.timetable;
      tt.clashes = res.clashes || [];
      tt.violations = res.violations || [];
      tt.verified = Boolean(res.verified);
      tt.colors = res.colors || {};
      tt.roomAllocations = res.room_allocations || [];
      tt.allocationsByCourse = res.allocations_by_course || {};
      tt.roomsUsed = Number(res.rooms_used || 0);
      tt.courseSections = res.course_sections || {};
      tt.valid[7] = tt.verified;
      if (tt.verified) {
        store.handoffTimetable = tt.timetable;
        store.handoffInputs = tt.inputs;
      } else {
        store.handoffTimetable = null;
        store.handoffInputs = null;
      }
      rerender();
    } catch (err) {
      showToast(err.message, 'error');
    }
  });

  container.querySelectorAll('.tt-dl-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const fmt = btn.getAttribute('data-fmt');
      const name = btn.getAttribute('data-name');
      try {
        const isModified =
          (tt.skipped && tt.skipped.length > 0) ||
          (tt.timetable || []).some((e) => e.pinned) ||
          tt.fixedCount > 0;
        let exportPayload;
        if (tt.activeRunId) {
          exportPayload = {
            run_id: tt.activeRunId,
            skipped: tt.skipped,
            method: tt.resultMeta?.method || 'mrv_fc',
            duration_seconds: tt.resultMeta?.duration_seconds || 0,
          };
          if (isModified) {
            exportPayload.timetable = tt.timetable;
          }
        } else {
          exportPayload = {
            inputs: tt.inputs,
            settings: currentSettingsPayload(),
            timetable: tt.timetable,
            skipped: tt.skipped,
            method: tt.resultMeta?.method || 'mrv_fc',
            duration_seconds: tt.resultMeta?.duration_seconds || 0,
          };
        }
        await downloadFilePost(
          `/api/timetable/export/${encodeURIComponent(fmt)}`,
          exportPayload,
          name
        );
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  });

  document.getElementById('tt-send-seating-btn')?.addEventListener('click', () => {
    store.handoffTimetable = tt.timetable;
    store.handoffInputs = tt.inputs;
    window.location.hash = '#seating';
  });
}

export function renderTimetableView(container) {
  const tt = store.tt;
  const stepsMeta = store.bootstrap.guide.timetable_steps;
  if (tt.step === 7 && (!tt.timetable || !tt.inputs)) {
    tt.step = 6;
  }

  const renderers = {
    1: renderStep1Dates,
    2: renderStep2Times,
    3: renderStep3Courses,
    4: renderStep4Students,
    5: renderStep5Readiness,
    6: renderStep6Generate,
    7: renderStep7Review,
  };

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Timetable Scheduler</h1>
        <p class="page-header-subtitle">Build and verify clash-free exam schedules across dates, sessions, and rooms.</p>
      </div>
      <button type="button" class="btn btn-outline btn-sm" id="tt-start-over-btn">Start over</button>
    </div>
    ${renderStepper(tt.step, stepsMeta, tt.valid)}
    ${renderStepHeader(stepsMeta, tt.step)}
    ${renderers[tt.step]()}
    ${renderNavButtons('tt', Boolean(tt.valid[tt.step]))}
  `;

  attachStepHandlers(container);
}
