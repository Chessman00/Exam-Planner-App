// Seating Arrangement 7-step wizard & interactive room seat map.

import {
  apiJson,
  createInitialSeatingState,
  downloadFilePost,
  stopPolling,
  store,
} from './api.js';
import {
  clearDropzones,
  confirmModal,
  esc,
  formatDateWithWeekday,
  getDropzoneFiles,
  humanMethodName,
  humanOutcome,
  initDropzones,
  initNumberSteppers,
  promptLoadSample,
  renderCleaningFixesCard,
  renderDayFilterBar,
  renderDropzone,
  renderEmptySampleCard,
  renderErrorsTable,
  renderKpiCards,
  renderNavButtons,
  renderNumberStepper,
  renderReadinessList,
  renderRoomSeatMap,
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

function resetSeatingResults() {
  const se = store.se;
  se.resultMeta = null;
  se.assignments = null;
  se.originalAssignments = null;
  se.editedKeys = new Set();
  se.verified = false;
  se.violations = [];
  se.stats = null;
  se.roomSchedule = [];
  se.studentSeats = [];
  se.buildings = [];
  se.courseSections = {};
  se.roomScheduleDay = '';
  se.studentSeatsDay = '';
  se.studentSeatsQuery = '';
  se.previewSession = '';
  se.previewBuilding = '';
  se.previewFloor = '';
  se.previewRoom = '';
  se.activeRunId = null;
  se.job = null;
  se.valid[6] = false;
  se.valid[7] = false;
}

export function syncSeatingHandoff() {
  const se = store.se;
  const handoff = store.handoffTimetable;
  if (
    handoff &&
    se._lastHandoff !== handoff &&
    (!se.timetable || se.source === 'sample' || se.source === 'handoff')
  ) {
    se.timetable = handoff;
    se.source = 'handoff';
    se._lastHandoff = handoff;
    se.valid[1] = true;
    const inp = store.handoffInputs;
    if (inp) {
      se.campus = { buildings: inp.buildings, rooms: inp.rooms, blocked: inp.blocked };
      se.people = { students: inp.students, attendance: inp.attendance };
      se.valid[2] = true;
      se.valid[3] = true;
      if (store.tt) {
        const ttLayout = store.tt.seatingLayout || 'column_alternating';
        se.seatingLayout = ttLayout;
        se.gap = Number(store.tt.gap ?? (ttLayout === 'column_alternating' ? 1 : 0));
        se.colGap =
          ttLayout === 'column_alternating'
            ? Number(store.tt.colGap ?? 0)
            : Math.max(1, Number(store.tt.colGap ?? 1));
        se.maxCoursesPerRoom = Number(store.tt.maxCoursesPerRoom ?? 2);
      }
      se.valid[4] = true;
    }
    se.inputs = null;
    resetSeatingResults();
  } else if (!handoff) {
    se._lastHandoff = null;
    if (se.source === 'handoff' && se.timetable !== null && !se.assignments) {
      se.timetable = null;
      se.source = 'upload';
      se.inputs = null;
      se.valid[1] = false;
      se.valid[5] = false;
      resetSeatingResults();
      se.step = 1;
    }
  }
}

function startOverSeating() {
  stopPolling();
  store.se = createInitialSeatingState();
  clearDropzones([
    'se-tt-file',
    'se-buildings-file',
    'se-rooms-file',
    'se-blocked-file',
    'se-students-file',
    'se-attendance-files',
  ]);
  window.dispatchEvent(new CustomEvent('sep:status-update'));
  const url = new URL(window.location.href);
  url.searchParams.delete('run');
  history.replaceState(null, '', url.toString());
  showToast('Seating Arrangement cleared.', 'info');
  renderSeatingView(document.getElementById('app-view'));
}

export async function restoreSeatingRun(runId, preloaded = null) {
  const data = preloaded || (await apiJson(`/api/runs/${encodeURIComponent(runId)}/restore`));
  const { job, payload, snapshot, evaluated } = data;
  const se = store.se;
  se.activeRunId = runId;
  se.job = job;
  se.workerId = job.worker_id || 'local-worker';
  // Acknowledge current handoff reference so syncSeatingHandoff() never wipes this restored run.
  se._lastHandoff = store.handoffTimetable || null;

  if (payload?.inputs && payload?.timetable) {
    const inp = payload.inputs;
    se.inputs = inp;
    se.timetable = payload.timetable;
    se.runTimetable = payload.timetable;
    se.campus = { buildings: inp.buildings, rooms: inp.rooms, blocked: inp.blocked };
    se.people = { students: inp.students, attendance: inp.attendance };
    const layout = payload.seating_layout || 'row_alternating';
    se.seatingLayout = layout;
    se.gap = Number(payload.gap ?? 0);
    se.colGap =
      layout === 'column_alternating'
        ? Number(payload.col_gap ?? 0)
        : Math.max(1, Number(payload.col_gap ?? 1));
    se.maxCoursesPerRoom = Number(payload.max_courses_per_room ?? 2);
    se.timeLimit = Number(payload.time_limit_seconds ?? 60);
    se.seed = Number(payload.seed ?? 42);
    se.method = job.method || 'mrv_fc';
    for (let s = 1; s <= 5; s++) se.valid[s] = true;
  }

  if (job.status === 'done' && job.outcome === 'success' && snapshot && evaluated) {
    if (snapshot.timetable) se.runTimetable = snapshot.timetable;
    se.assignments = evaluated.assignments;
    se.originalAssignments = structuredClone(evaluated.assignments);
    se.editedKeys = new Set();
    se.verified = Boolean(evaluated.verified);
    se.violations = evaluated.violations || [];
    se.stats = evaluated.stats;
    se.colors = evaluated.colors || {};
    se.roomSchedule = evaluated.room_schedule || [];
    se.studentSeats = evaluated.student_seats || [];
    se.buildings = evaluated.buildings || [];
    se.roomOptions = evaluated.room_options || [];
    se.blocked = evaluated.blocked || [];
    se.courseSections = evaluated.course_sections || {};
    se.roomScheduleDay = '';
    se.studentSeatsDay = '';
    se.studentSeatsQuery = '';
    se.previewSession = '';
    se.previewBuilding = '';
    se.previewFloor = '';
    se.previewRoom = '';
    se.resultMeta = {
      method: job.method,
      duration_seconds: Number(job.duration_seconds || 0),
      outcome: 'verified',
      stats: snapshot.stats || {},
    };
    se.valid[6] = true;
    se.valid[7] = se.verified;
    se.step = 7;
  } else {
    se.step = 6;
  }
}

function sessionsOf(timetable) {
  const map = new Map();
  for (const e of timetable || []) {
    const key = `${e.date}::${e.start}`;
    if (!map.has(key)) map.set(key, { date: e.date, start: e.start, courses: [] });
    map.get(key).courses.push(e.course_code);
  }
  return Array.from(map.values()).sort(
    (a, b) => a.date.localeCompare(b.date) || a.start.localeCompare(b.start)
  );
}

function renderStep1Timetable() {
  const se = store.se;
  const guide = store.bootstrap.guide;
  const help = guide.help;
  const sampleCard =
    se.timetable === null && !store.sampleLoaded ? renderEmptySampleCard('se-sample-shortcut-1') : '';

  const hasHandoff = Boolean(store.handoffTimetable);
  const hasSample = Boolean(store.sampleTimetable);
  let activeSource = se.source;
  if (activeSource === 'handoff' && !hasHandoff) {
    activeSource = hasSample ? 'sample' : 'upload';
  } else if (activeSource === 'sample' && !hasSample) {
    activeSource = hasHandoff ? 'handoff' : 'upload';
  }
  const sessions = sessionsOf(se.timetable);
  const okBanner =
    se.valid[1] && se.timetable
      ? `
      <div class="alert alert-ok">
        <div><strong>${esc(guide.looks_good)}</strong> ${se.timetable.length} exam(s) across ${sessions.length} session(s) loaded.</div>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>Date</th><th>Start</th><th>Courses</th></tr></thead>
          <tbody>
            ${sessions
              .map(
                (s) =>
                  `<tr><td>${esc(s.date)}</td><td>${esc(s.start)}</td><td>${esc(s.courses.sort().join(', '))}</td></tr>`
              )
              .join('')}
          </tbody>
        </table>
      </div>
    `
      : '';

  return `
    ${sampleCard}
    <form class="card" id="se-form-timetable">
      <div class="field">
        <span class="field-label">Where is the timetable?</span>
        <div class="radio-group">
          ${
            hasHandoff
              ? `<label class="radio-card"><input type="radio" name="se-source" value="handoff" ${activeSource === 'handoff' ? 'checked' : ''}><span>Use the timetable from the Timetable Scheduler</span></label>`
              : ''
          }
          ${
            hasSample
              ? `<label class="radio-card"><input type="radio" name="se-source" value="sample" ${activeSource === 'sample' ? 'checked' : ''}><span>Use preloaded sample timetable (verified)</span></label>`
              : ''
          }
          <label class="radio-card">
            <input type="radio" name="se-source" value="upload" ${activeSource === 'upload' ? 'checked' : ''}>
            <span>Upload a timetable file</span>
          </label>
        </div>
      </div>
      <div id="se-tt-upload-box" ${activeSource !== 'upload' ? 'hidden' : ''}>
        ${renderDropzone({
          id: 'se-tt-file',
          label: 'Timetable file (.csv or .xlsx)',
          accept: '.csv,.xlsx',
          required: true,
          templateHref: '/api/templates/timetable_upload.csv',
          templateName: 'timetable_upload.csv',
          hint: help.timetable_file[1],
          loadedText: se.source === 'upload' && se.timetable ? `Loaded: ${se.timetable.length} exam(s)` : '',
        })}
      </div>
      <div id="se-tt-errors"></div>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">Load timetable</button>
      </div>
    </form>
    ${okBanner}
  `;
}

function renderStep2Campus() {
  const se = store.se;
  const guide = store.bootstrap.guide;
  const help = guide.help;

  const sampleCard =
    se.campus === null && !store.sampleLoaded ? renderEmptySampleCard('se-sample-shortcut-2') : '';
  const cleanCard = se.cleanCampusPending
    ? renderCleaningFixesCard(se.cleanCampusPending.changes, 'se-apply-campus-fixes-btn')
    : '';
  const errHtml = se.errors?.length ? renderErrorsTable(se.errors) : '';
  const okBanner =
    se.valid[2] && se.campus
      ? `<div class="alert alert-ok"><div><strong>${esc(guide.looks_good)}</strong> ${se.campus.buildings.length} building(s) and ${se.campus.rooms.length} room(s) loaded.</div></div>`
      : '';

  return `
    ${sampleCard}
    <form class="card" id="se-form-campus">
      <div class="dropzone-grid-2">
        ${renderDropzone({
          id: 'se-buildings-file',
          label: 'Campus buildings (buildings.csv)',
          accept: '.csv',
          required: true,
          templateHref: '/api/templates/buildings.csv',
          templateName: 'buildings.csv',
          hint: help.buildings_file[1],
          loadedText: se.campus ? `Loaded: ${se.campus.buildings.length} building(s)` : '',
        })}
        ${renderDropzone({
          id: 'se-rooms-file',
          label: 'Exam rooms (rooms.csv)',
          accept: '.csv',
          required: true,
          templateHref: '/api/templates/rooms.csv',
          templateName: 'rooms.csv',
          hint: help.rooms_file[1],
          loadedText: se.campus ? `Loaded: ${se.campus.rooms.length} room(s)` : '',
        })}
      </div>
      ${renderDropzone({
        id: 'se-blocked-file',
        label: 'Unavailable or broken seats (blocked.csv)',
        accept: '.csv',
        required: false,
        templateHref: '/api/templates/blocked.csv',
        templateName: 'blocked.csv',
        hint: help.blocked_file[1],
        loadedText: se.campus ? `Loaded: ${se.campus.blocked.length} blocked seat(s)` : '',
      })}
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">Check campus files</button>
      </div>
    </form>
    ${cleanCard}
    ${errHtml}
    ${okBanner}
  `;
}

function renderStep3Students() {
  const se = store.se;
  const guide = store.bootstrap.guide;
  const help = guide.help;

  const sampleCard =
    se.people === null && !store.sampleLoaded ? renderEmptySampleCard('se-sample-shortcut-3') : '';
  const codes = Array.from(new Set((se.timetable || []).map((e) => e.course_code))).sort();
  const loadedAttCodes = se.people ? Object.keys(se.people.attendance || {}) : [];
  const cleanCard = se.cleanPeoplePending
    ? renderCleaningFixesCard(se.cleanPeoplePending.changes, 'se-apply-people-fixes-btn')
    : '';
  const errHtml = se.errors?.length ? renderErrorsTable(se.errors) : '';
  const okBanner =
    se.valid[3] && se.people
      ? `<div class="alert alert-ok"><div><strong>${esc(guide.looks_good)}</strong> ${se.people.students.length} student(s) loaded.</div></div>`
      : '';

  return `
    ${sampleCard}
    <form class="card" id="se-form-students">
      <div class="dropzone-grid-2">
        ${renderDropzone({
          id: 'se-students-file',
          label: 'Student list (students.csv)',
          accept: '.csv',
          required: true,
          templateHref: '/api/templates/students.csv',
          templateName: 'students.csv',
          hint: help.students_file[1],
          loadedText: se.people ? `Loaded: ${se.people.students.length} student(s)` : '',
        })}
        ${renderDropzone({
          id: 'se-attendance-files',
          label: 'Attendance lists (attendance_<course>.csv)',
          accept: '.csv',
          multiple: true,
          required: true,
          templateHref: '/api/templates/attendance_C001.csv',
          templateName: 'attendance_C001.csv',
          hint: help.attendance_files[1],
          loadedText: se.people ? `Loaded: ${loadedAttCodes.length} course list(s)` : '',
          expectedCodes: codes,
          loadedCodes: loadedAttCodes,
        })}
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

function renderStep4Settings() {
  const se = store.se;
  const guide = store.bootstrap.guide;
  const help = guide.help;

  const methodRadios = METHODS.map(
    ([val, lbl]) => `
    <label class="radio-card">
      <input type="radio" name="se-method" value="${val}" ${se.method === val ? 'checked' : ''}>
      <span>${esc(lbl)}</span>
    </label>
  `
  ).join('');

  const layout = se.seatingLayout || 'column_alternating';
  const isCol = layout === 'column_alternating';
  const layoutText = isCol ? 'Alternate by columns' : 'Alternate by rows';
  const colMin = isCol ? 0 : 1;
  const colHint = isCol
    ? 'Empty columns between occupied columns (0–5)'
    : 'Minimum 1 empty column between students (1–5)';
  const rowHint = isCol
    ? 'Minimum empty rows between students in the same column (0–5)'
    : 'Empty rows between occupied rows (0–5)';

  const okBanner = se.valid[4]
    ? `<div class="alert alert-ok"><div><strong>${esc(guide.looks_good)}</strong> ${esc(layoutText)} · Row gap ${se.gap} · Column gap ${se.colGap} · Max courses/room ${se.maxCoursesPerRoom} · ${esc(humanMethodName(se.method))} · ${se.timeLimit} s.</div></div>`
    : '';

  return `
    <form class="card" id="se-form-settings">
      <div class="field" style="margin-bottom:16px;">
        <span class="field-label">How should courses be arranged in a room?</span>
        <div class="radio-group">
          <label class="radio-card">
            <input type="radio" name="se-seating-layout" value="column_alternating" ${isCol ? 'checked' : ''}>
            <span><strong>Alternate by columns (Default)</strong><br><small class="field-hint">Each column has one course (Col 1: Course A, Col 2: Course B, Col 3: Course A). Recommended with 1 empty row between students.</small></span>
          </label>
          <label class="radio-card">
            <input type="radio" name="se-seating-layout" value="row_alternating" ${!isCol ? 'checked' : ''}>
            <span><strong>Alternate by rows</strong><br><small class="field-hint">Each row has one course (Row 1: Course A, Row 2: Course B, Row 3: Course A). Recommended with 1 empty column between students.</small></span>
          </label>
        </div>
      </div>
      <div class="form-grid-3">
        <div class="field">
          <label class="field-label" for="se-gap">Empty-row gap</label>
          ${renderNumberStepper({ id: 'se-gap', value: se.gap, min: 0, max: 5, step: 1 })}
          <span class="field-hint" id="se-gap-hint">${esc(rowHint)}</span>
        </div>
        <div class="field">
          <label class="field-label" for="se-col-gap">Empty-column gap</label>
          ${renderNumberStepper({ id: 'se-col-gap', value: se.colGap, min: colMin, max: 5, step: 1, required: true })}
          <span class="field-hint" id="se-col-gap-hint">${esc(colHint)}</span>
        </div>
        <div class="field">
          <label class="field-label" for="se-max-courses">Max courses per room</label>
          ${renderNumberStepper({ id: 'se-max-courses', value: se.maxCoursesPerRoom, min: 1, max: 4, step: 1 })}
          <span class="field-hint">${esc(help.max_courses_per_room[1])}</span>
        </div>
      </div>
      <details class="accordion">
        <summary>Advanced: solver &amp; timing options (optional)</summary>
        <div class="accordion-body">
          <div class="field">
            <span class="field-label">Method</span>
            <div class="radio-group">${methodRadios}</div>
          </div>
          <div class="form-grid-2">
            <div class="field">
              <label class="field-label" for="se-time-limit">Time limit (seconds)</label>
              ${renderNumberStepper({ id: 'se-time-limit', value: se.timeLimit, min: 5, max: 600, step: 5 })}
              <span class="field-hint">${esc(help.time_limit[1])}</span>
            </div>
            <div class="field">
              <label class="field-label" for="se-seed">GA seed</label>
              ${renderNumberStepper({ id: 'se-seed', value: se.seed, min: 0, step: 1 })}
              <span class="field-hint">${esc(help.seed[1])}</span>
            </div>
          </div>
        </div>
      </details>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary">Save settings</button>
      </div>
    </form>
    ${okBanner}
  `;
}

function renderStep5Readiness() {
  const se = store.se;
  if (!se.timetable || !se.campus || !se.people) {
    return renderEmptySampleCard('se-sample-shortcut-5');
  }
  const guide = store.bootstrap.guide;
  const statusBanner = se.readinessBlocked
    ? `<div class="alert alert-error"><div><strong>${esc(guide.msg.se_upload_overlap)}</strong> ${esc(guide.msg.fix_red)}</div></div>`
    : `<div class="alert alert-ok"><div><strong>${esc(guide.looks_good)}</strong> ${esc(guide.msg.ready_seating)}</div></div>`;

  return `
    <div class="card">
      <div class="card-header-row">
        <h3>Readiness summary</h3>
        <button type="button" class="btn btn-secondary btn-sm" id="se-recheck-btn">Recheck</button>
      </div>
      ${renderReadinessList(se.readiness, se.ruleBreaks)}
    </div>
    ${statusBanner}
  `;
}

function renderSeatingJobPanelHtml(job) {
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
    title = `Seating & verifying run ${job.run_id}…`;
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
      <div class="alert alert-info"><span>${esc(guide.msg.se_failed_card)}</span></div>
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
  const se = store.se;
  const help = store.bootstrap.guide.help;
  const rec = se.recommendation;
  const recBanner = rec
    ? `<div class="alert alert-info"><div><strong>Auto solver:</strong> ${esc(rec.method_name)} — ${esc(rec.reason)}</div></div>`
    : '';

  const methodRadios = METHODS.map(
    ([val, lbl]) => `
    <label class="radio-card">
      <input type="radio" name="se-gen-method" value="${val}" ${se.method === val ? 'checked' : ''}>
      <span>${esc(lbl)}</span>
    </label>
  `
  ).join('');

  const isRunning = Boolean(
    se.job && (se.job.status === 'pending' || se.job.status === 'running')
  );

  const curLayout = se.seatingLayout || 'column_alternating';
  const isCol = curLayout === 'column_alternating';

  return `
    ${recBanner}
    <form class="card" id="se-form-generate">
      <div class="field" style="margin-bottom:14px;">
        <span class="field-label">How should students sit in each room?</span>
        <div class="radio-group">
          <label class="radio-card">
            <input type="radio" name="se-gen-layout" value="column_alternating" ${isCol ? 'checked' : ''}>
            <span><strong>Alternate by columns (Default)</strong><br><small class="field-hint">Col 1: Course A, Col 2: Course B, Col 3: Course A (1 empty row between students).</small></span>
          </label>
          <label class="radio-card">
            <input type="radio" name="se-gen-layout" value="row_alternating" ${!isCol ? 'checked' : ''}>
            <span><strong>Alternate by rows</strong><br><small class="field-hint">Row 1: Course A, Row 2: Course B, Row 3: Course A (1 empty column between students).</small></span>
          </label>
        </div>
      </div>
      <p id="se-gen-summary">Pattern: <strong>${isCol ? 'Alternate by columns' : 'Alternate by rows'}</strong> · Row gap: <strong>${se.gap}</strong> · Column gap: <strong>${se.colGap}</strong> · Max courses/room: <strong>${se.maxCoursesPerRoom}</strong></p>
      <details class="accordion">
        <summary>Advanced options (solver &amp; time limit)</summary>
        <div class="accordion-body">
          <div class="field">
            <span class="field-label">Method</span>
            <div class="radio-group">${methodRadios}</div>
          </div>
          <div class="field" style="max-width:320px;">
            <label class="field-label" for="se-gen-limit">Time limit (seconds)</label>
            ${renderNumberStepper({ id: 'se-gen-limit', value: se.timeLimit, min: 5, max: 600, step: 5 })}
            <span class="field-hint">${esc(help.time_limit[1])}</span>
          </div>
        </div>
      </details>
      <div class="form-actions">
        <button type="submit" class="btn btn-primary" id="se-generate-btn" ${isRunning ? 'disabled' : ''}>
          ${isRunning ? 'Generating…' : 'Generate seating'}
        </button>
      </div>
    </form>
    <div id="se-job-panel">${renderSeatingJobPanelHtml(se.job)}</div>
  `;
}

function renderStep7Review() {
  const se = store.se;
  const guide = store.bootstrap.guide;
  const meta = se.resultMeta || { method: 'mrv_fc', duration_seconds: 0 };
  const stats = se.stats || { sessions_count: 0, rooms_used: 0, util_pct: 0, students_seated: 0 };
  const assignments = se.assignments || [];

  const mInfo = shortMethodInfo(meta.method);
  const kpis = [
    ['Method', mInfo.short, { sub: mInfo.sub, title: mInfo.full, isText: true }],
    ['Time', `${Number(meta.duration_seconds || 0).toFixed(2)} s`],
    ['Rooms used', String(stats.rooms_used)],
    ['Utilisation', `${Number(stats.util_pct).toFixed(1)}%`],
    ['Students seated', String(stats.students_seated)],
  ];

  const statusBanner = se.verified
    ? `<div class="alert alert-ok"><div><strong>${esc(`Verified: all ${stats.sessions_count} session(s) passed independent checks.`)}</strong></div></div>`
    : `
      <div class="alert alert-error">
        <div>
          <strong>Not verified: ${se.violations.length} seating rule violation(s) found after manual edits.</strong>
          <div class="issue-list" style="margin-top:8px;">
            ${se.violations
              .slice(0, 6)
              .map(
                (v) =>
                  `<div class="issue-line">${severityBadge('hard', v.rule || v.check_id || 'S2')}<span>${esc(v.message || v.detail || JSON.stringify(v))}</span></div>`
              )
              .join('')}
          </div>
        </div>
      </div>
    `;

  // Room seat map controls (Session -> Building -> Floor -> Room)
  const sessKeys = Array.from(new Set(assignments.map((s) => `${s.date}::${s.start}`))).sort();
  if (!se.previewSession || !sessKeys.includes(se.previewSession)) {
    se.previewSession = sessKeys[0] || '';
  }
  const [pDate, pStart] = (se.previewSession || '::').split('::');
  const sessSeats = assignments.filter((s) => s.date === pDate && s.start === pStart);

  const roomMetaByLabel = new Map((se.roomOptions || []).map((r) => [r.label, r]));
  const buildingNameById = new Map();
  for (const b of se.buildings || []) {
    buildingNameById.set(b.building_id, b.name || b.building_id);
  }
  for (const r of se.roomOptions || []) {
    if (!buildingNameById.has(r.building_id)) {
      buildingNameById.set(r.building_id, r.building_name || r.building_id);
    }
  }

  const usedRoomLabels = Array.from(
    new Set(sessSeats.map((s) => `${s.building_id}-${s.room_id}`))
  );
  const usedRooms = usedRoomLabels
    .map((lbl) => {
      const meta = roomMetaByLabel.get(lbl);
      if (meta) return meta;
      const sampleSeat = sessSeats.find((s) => `${s.building_id}-${s.room_id}` === lbl);
      const bId = sampleSeat?.building_id || '';
      return {
        label: lbl,
        building_id: bId,
        building_name: buildingNameById.get(bId) || bId,
        room_id: sampleSeat?.room_id || lbl,
        floor: 0,
        rows: 0,
        columns: 0,
      };
    })
    .sort(
      (a, b) =>
        a.building_id.localeCompare(b.building_id, undefined, { numeric: true, sensitivity: 'base' }) ||
        Number(a.floor) - Number(b.floor) ||
        a.room_id.localeCompare(b.room_id, undefined, { numeric: true, sensitivity: 'base' })
    );

  const buildingIds = Array.from(new Set(usedRooms.map((r) => r.building_id))).sort((a, b) =>
    a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' })
  );
  if (!se.previewBuilding || !buildingIds.includes(se.previewBuilding)) {
    se.previewBuilding = buildingIds[0] || '';
  }

  const buildingRooms = usedRooms.filter((r) => r.building_id === se.previewBuilding);
  const floors = Array.from(new Set(buildingRooms.map((r) => Number(r.floor)))).sort(
    (a, b) => a - b
  );
  const floorStrings = floors.map((f) => String(f));
  if (
    se.previewFloor === undefined ||
    se.previewFloor === null ||
    !floorStrings.includes(String(se.previewFloor))
  ) {
    se.previewFloor = floorStrings[0] ?? '';
  }

  const floorRooms = buildingRooms.filter((r) => String(r.floor) === String(se.previewFloor));
  const roomLabels = floorRooms.map((r) => r.label);
  if (!se.previewRoom || !roomLabels.includes(se.previewRoom)) {
    se.previewRoom = roomLabels[0] || '';
  }
  const pickedRoomMeta =
    floorRooms.find((r) => r.label === se.previewRoom) || roomMetaByLabel.get(se.previewRoom);
  const roomSeats = sessSeats.filter((s) => `${s.building_id}-${s.room_id}` === se.previewRoom);
  const roomBlocked = (se.blocked || []).filter(
    (b) => `${b.building_id}-${b.room_id}` === se.previewRoom
  );

  // Compute Okabe-Ito colors scoped to current session if available, fallback to global colors
  const sessionCourses = new Set(sessSeats.map((s) => s.course_code));
  const mapColors = {};
  for (const code of Array.from(sessionCourses).sort()) {
    if (se.colors[code]) mapColors[code] = se.colors[code];
  }

  const activeBId = pickedRoomMeta?.building_id || se.previewBuilding;
  const activeBName = pickedRoomMeta?.building_name || buildingNameById.get(activeBId) || activeBId;
  const buildingDisplay =
    activeBName && activeBName !== activeBId ? `${activeBId} (${activeBName})` : activeBId;
  const activeFloor = pickedRoomMeta ? Number(pickedRoomMeta.floor) : Number(se.previewFloor || 0);
  const activeRoomId = pickedRoomMeta?.room_id || se.previewRoom;
  const roomCapacity = pickedRoomMeta
    ? Number(pickedRoomMeta.rows) * Number(pickedRoomMeta.columns)
    : 0;
  const roomCourses = Array.from(new Set(roomSeats.map((s) => s.course_code))).sort();
  const roomCoursesDisplay = roomCourses
    .map((code) => {
      const sec = String(se.courseSections?.[code] || '').trim();
      return sec ? `${code} (${sec})` : code;
    })
    .join(', ');

  const roomMetaStripHtml = pickedRoomMeta
    ? `
      <div class="room-meta-strip">
        <span class="room-meta-pill">Building: ${esc(buildingDisplay)}</span>
        <span class="room-meta-pill">Floor ${esc(activeFloor)}</span>
        <span class="room-meta-pill">Room ${esc(activeRoomId)}</span>
        <span class="room-meta-pill">Occupancy: ${roomSeats.length} / ${roomCapacity}</span>
        <span class="room-meta-pill">Courses: ${esc(roomCoursesDisplay || '—')}</span>
      </div>
    `
    : '';

  const roomMapHtml = sessKeys.length
    ? `
      <div class="card">
        <h3>${esc(guide.msg.se_by_day)}</h3>
        <div class="filter-grid-4">
          <div class="field">
            <label class="field-label" for="se-preview-session">Session</label>
            <select class="select" id="se-preview-session">
              ${sessKeys
                .map((k) => {
                  const [d, t] = k.split('::');
                  return `<option value="${esc(k)}" ${k === se.previewSession ? 'selected' : ''}>${esc(d)} · ${esc(t)}</option>`;
                })
                .join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="se-preview-building">Building</label>
            <select class="select" id="se-preview-building">
              ${buildingIds
                .map((bId) => {
                  const name = buildingNameById.get(bId) || bId;
                  const lbl = name && name !== bId ? `${bId} — ${name}` : bId;
                  return `<option value="${esc(bId)}" ${bId === se.previewBuilding ? 'selected' : ''}>${esc(lbl)}</option>`;
                })
                .join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="se-preview-floor">Floor</label>
            <select class="select" id="se-preview-floor">
              ${floors
                .map(
                  (fl) =>
                    `<option value="${esc(fl)}" ${String(fl) === String(se.previewFloor) ? 'selected' : ''}>Floor ${esc(fl)}</option>`
                )
                .join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="se-preview-room">Room</label>
            <select class="select" id="se-preview-room">
              ${floorRooms
                .map(
                  (rm) =>
                    `<option value="${esc(rm.label)}" ${rm.label === se.previewRoom ? 'selected' : ''}>${esc(rm.room_id)}</option>`
                )
                .join('')}
            </select>
          </div>
        </div>
        ${roomMetaStripHtml}
        ${renderRoomSeatMap({
          roomMeta: pickedRoomMeta,
          seats: roomSeats,
          blockedPositions: roomBlocked,
          colors: mapColors,
          heading: `Building ${buildingDisplay} · Floor ${activeFloor} · Room ${activeRoomId} · ${pDate} ${pStart}`,
          courseSections: se.courseSections || {},
        })}
      </div>
    `
    : '';

  // Tab 1: Room schedule by day (with day picker & bounded scroll container)
  const rsDays = Array.from(new Set((se.roomSchedule || []).map((r) => r.date))).sort();
  if (se.roomScheduleDay !== '__all__' && (!se.roomScheduleDay || !rsDays.includes(se.roomScheduleDay))) {
    se.roomScheduleDay = rsDays[0] || '';
  }
  const rsCounts = {};
  for (const d of rsDays) {
    rsCounts[d] = (se.roomSchedule || []).filter((r) => r.date === d).length;
  }
  const rsVisibleDays =
    se.roomScheduleDay === '__all__' ? rsDays : se.roomScheduleDay ? [se.roomScheduleDay] : [];
  const rsFilterHtml = renderDayFilterBar({
    id: 'se-rs-day-select',
    days: rsDays,
    selectedDay: se.roomScheduleDay,
    countsByDay: rsCounts,
    countUnit: 'room block(s)',
    includeAll: true,
  });
  const rsCardsInner = rsVisibleDays
    .map((day) => {
      const dayRows = se.roomSchedule.filter((r) => r.date === day);
      const { weekday } = formatDateWithWeekday(day);
      const totalSeated = dayRows.reduce((acc, r) => acc + Number(r.students_seated), 0);
      return `
        <div class="day-card">
          <div class="day-banner">
            <div class="day-title">${esc(day)} (${esc(weekday)})</div>
            <div class="day-meta">${dayRows.length} room block(s) · ${totalSeated} student seatings</div>
          </div>
          <div class="table-scroll table-scroll-bounded">
            <table class="data-table">
              <thead><tr><th>Start</th><th>End</th><th>Building</th><th>Floor</th><th>Room</th><th>Course</th><th>Section</th><th>Teacher</th><th>Seated</th><th>Rows used</th></tr></thead>
              <tbody>
                ${dayRows
                  .map(
                    (r) =>
                      `<tr><td>${esc(r.start)}</td><td>${esc(r.end)}</td><td>${esc(r.building_display || r.building_id)}</td><td>${esc(r.floor ?? '—')}</td><td>${esc(r.room_id)}</td><td><strong>${esc(r.course_code)}</strong></td><td>${esc(r.section || se.courseSections?.[r.course_code] || '—')}</td><td>${esc(r.teacher_name || '—')}</td><td>${r.students_seated}</td><td>${esc(r.rows_used)}</td></tr>`
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
        </div>
      `;
    })
    .join('');
  const roomScheduleHtml = `
    ${rsFilterHtml}
    ${
      se.roomScheduleDay === '__all__' && rsVisibleDays.length > 1
        ? `<div class="day-cards-viewport">${rsCardsInner}</div>`
        : rsCardsInner
    }
  `;

  // Tab 2: Editable Student seats by day (with day picker, live filter & bounded scroll container)
  const maxRows = Math.max(1, ...(se.roomOptions || []).map((r) => r.rows));
  const maxCols = Math.max(1, ...(se.roomOptions || []).map((r) => r.columns));
  const ssDays = Array.from(new Set((se.studentSeats || []).map((r) => r.date))).sort();
  if (se.studentSeatsDay !== '__all__' && (!se.studentSeatsDay || !ssDays.includes(se.studentSeatsDay))) {
    se.studentSeatsDay = ssDays[0] || '';
  }
  const ssCounts = {};
  for (const d of ssDays) {
    ssCounts[d] = (se.studentSeats || []).filter((r) => r.date === d).length;
  }
  const ssQuery = String(se.studentSeatsQuery || '').trim().toLowerCase();
  const ssVisibleDays =
    se.studentSeatsDay === '__all__' ? ssDays : se.studentSeatsDay ? [se.studentSeatsDay] : [];
  const ssFilterHtml = renderDayFilterBar({
    id: 'se-ss-day-select',
    days: ssDays,
    selectedDay: se.studentSeatsDay,
    countsByDay: ssCounts,
    countUnit: 'seat(s)',
    includeAll: true,
    searchId: 'se-ss-search',
    searchValue: se.studentSeatsQuery || '',
    searchPlaceholder: 'Filter roll no, name, course, or room…',
  });
  const ssCardsInner = ssVisibleDays
    .map((day) => {
      const dayRows = se.studentSeats.filter((r) => r.date === day);
      const { weekday } = formatDateWithWeekday(day);
      const dayEdited = dayRows.some((r) =>
        se.editedKeys.has(`${r.date}::${r.start}::${r.course_code}::${r.roll_no}`)
      );
      const badge = !se.verified
        ? severityBadge('hard', 'Check')
        : dayEdited
        ? severityBadge('soft', 'Edited')
        : '';

      let visibleCount = 0;
      const bodyHtml = dayRows
        .map((r) => {
          const key = `${r.date}::${r.start}::${r.course_code}::${r.roll_no}`;
          const isEd = se.editedKeys.has(key);
          const roomOpts = (se.roomOptions || [])
            .map(
              (rm) =>
                `<option value="${esc(rm.label)}" ${rm.label === r.room_label ? 'selected' : ''}>${esc(rm.label)}</option>`
            )
            .join('');
          const sec = r.section || se.courseSections?.[r.course_code] || '—';
          const searchBlob = `${r.roll_no} ${r.name} ${r.course_code} ${sec} ${r.room_label} ${r.start}`.toLowerCase();
          const hidden = ssQuery && !searchBlob.includes(ssQuery);
          if (!hidden) visibleCount += 1;
          return `
            <tr data-seat-key="${esc(key)}" data-search-text="${esc(searchBlob)}" ${hidden ? 'hidden' : ''}>
              <td><code>${esc(r.roll_no)}</code></td>
              <td>${esc(r.name)}</td>
              <td><strong>${esc(r.course_code)}</strong></td>
              <td>${esc(sec)}</td>
              <td>${esc(r.start)}</td>
              <td>${esc(r.end)}</td>
              <td><select class="select select-sm se-edit-room">${roomOpts}</select></td>
              <td style="width:82px;"><input class="input input-sm se-edit-row" type="number" min="1" max="${maxRows}" value="${r.row}"></td>
              <td style="width:82px;"><input class="input input-sm se-edit-col" type="number" min="1" max="${maxCols}" value="${r.column}"></td>
              <td>${isEd ? severityBadge('soft', 'Edited') : '—'}</td>
            </tr>
          `;
        })
        .join('');

      return `
        <div class="day-card" data-ss-day-card="${esc(day)}">
          <div class="day-banner">
            <div class="day-title">${esc(day)} (${esc(weekday)})</div>
            <div class="day-meta"><span class="ss-day-count" data-total="${dayRows.length}">${ssQuery ? `${visibleCount} of ${dayRows.length}` : dayRows.length} student seat(s)</span>${badge}</div>
          </div>
          <div class="table-scroll table-scroll-bounded">
            <table class="data-table">
              <thead><tr><th>Roll No</th><th>Name</th><th>Course</th><th>Section</th><th>Start</th><th>End</th><th>Room</th><th>Row</th><th>Seat</th><th>Edited</th></tr></thead>
              <tbody>${bodyHtml}</tbody>
            </table>
          </div>
        </div>
      `;
    })
    .join('');
  const studentSeatsHtml = `
    ${ssFilterHtml}
    ${
      se.studentSeatsDay === '__all__' && ssVisibleDays.length > 1
        ? `<div class="day-cards-viewport">${ssCardsInner}</div>`
        : ssCardsInner
    }
  `;

  const today = store.bootstrap.today;
  const downloadsHtml = se.verified
    ? `
      <div class="card">
        <h3>Download your files</h3>
        <div class="download-list">
          <div class="download-row">
            <strong>Room Schedule (Excel — by day, Section, Teacher &amp; Venue)</strong>
            <button type="button" class="btn btn-secondary btn-sm se-dl-btn" data-fmt="room_schedule_xlsx" data-name="room_schedule_${today}.xlsx">Download .xlsx</button>
          </div>
          <div class="download-row">
            <strong>Detailed Student Seating (Excel — Building, Floor &amp; Room)</strong>
            <button type="button" class="btn btn-secondary btn-sm se-dl-btn" data-fmt="xlsx" data-name="seating_${today}.xlsx">Download .xlsx</button>
          </div>
          <div class="download-row">
            <strong>Room Seat Maps Visual Report (PDF — with Section)</strong>
            <button type="button" class="btn btn-secondary btn-sm se-dl-btn" data-fmt="pdf" data-name="seating_${today}.pdf">Download .pdf</button>
          </div>
        </div>
      </div>
    `
    : `<div class="alert alert-info"><span>${esc(guide.not_verified_note)}</span></div>`;

  return `
    ${renderKpiCards(kpis)}
    <div class="card">
      <strong>What happened</strong>
      <p class="field-hint">
        Method: ${esc(humanMethodName(meta.method))} · Time: ${Number(meta.duration_seconds || 0).toFixed(2)} s ·
        Outcome: ${se.verified ? 'Verified' : 'Not verified'} · Worker: ${esc(se.workerId || 'local-worker')}.
      </p>
      <p class="field-hint">
        ${stats.students_seated} student(s) seated across ${stats.sessions_count} session(s) · Clashes found: 0 · Clashes fixed: 0.
      </p>
    </div>
    ${statusBanner}
    ${roomMapHtml}
    <div class="card">
      <div class="card-header-row">
        <div class="tabs-bar">
          <button type="button" class="tab-btn ${se.activeTab === 'room' ? 'active' : ''}" data-se-tab="room">Room schedule</button>
          <button type="button" class="tab-btn ${se.activeTab === 'student' ? 'active' : ''}" data-se-tab="student">Student seats</button>
        </div>
        ${
          se.editedKeys.size > 0 && se.originalAssignments
            ? `<button type="button" class="btn btn-outline btn-sm" id="se-reset-edits-btn">Reset edits</button>`
            : ''
        }
      </div>
      <p class="field-hint">
        ${
          se.activeTab === 'room'
            ? 'Broken by exam day. Automatically reflects any manual seat adjustments.'
            : 'Broken by exam day. Edit Room, Row, or Seat to adjust placements — seat maps, checks, and exports update automatically.'
        }
      </p>
      ${se.activeTab === 'room' ? roomScheduleHtml : studentSeatsHtml}
    </div>
    ${downloadsHtml}
  `;
}

async function refreshSeatingReadiness() {
  const se = store.se;
  const coursesMeta =
    store.handoffInputs?.courses ||
    se.inputs?.courses ||
    (store.tt?.courses?.length ? store.tt.courses : null);
  const res = await apiJson('/api/seating/readiness', {
    method: 'POST',
    body: JSON.stringify({
      timetable: se.timetable,
      campus: se.campus,
      people: se.people,
      courses: coursesMeta,
      gap: Number(se.gap),
      col_gap:
        (se.seatingLayout || 'row_alternating') === 'column_alternating'
          ? Number(se.colGap)
          : Math.max(1, Number(se.colGap)),
      max_courses_per_room: se.maxCoursesPerRoom,
      seating_layout: se.seatingLayout || 'row_alternating',
      source: se.source === 'upload' ? 'upload' : 'handoff',
      time_limit_seconds: se.timeLimit,
    }),
  });
  se.inputs = res.inputs;
  se.runTimetable = res.run_timetable;
  se.readiness = res.items || [];
  se.ruleBreaks = res.rule_breaks || [];
  se.readinessBlocked = Boolean(res.blocked);
  se.recommendation = res.recommendation || null;
  const secMap = {};
  for (const c of res.inputs?.courses || []) {
    secMap[c.course_code] = c.section || '';
  }
  se.courseSections = secMap;
  se.valid[5] = !se.readinessBlocked;
}

function attachSeatingHandlers(container) {
  const se = store.se;
  const rerender = () => renderSeatingView(container);
  initNumberSteppers(container);
  initDropzones(container);

  container.querySelectorAll('[data-step-jump]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!btn.classList.contains('step-clickable')) return;
      const target = Number(btn.getAttribute('data-step-jump'));
      if (target >= 1 && target <= 7) {
        stopPolling();
        se.step = target;
        if ((target === 5 || target === 6) && se.timetable && se.campus && se.people) {
          try {
            await refreshSeatingReadiness();
          } catch (err) {
            showToast(err.message, 'error');
          }
        }
        rerender();
      }
    });
  });

  document.getElementById('se-start-over-btn')?.addEventListener('click', () => {
    confirmModal({
      title: 'Confirm: Start over',
      body: 'Start over in Seating Arrangement? Current inputs and results on this page will be cleared.',
      confirmLabel: 'Yes, start over',
      danger: true,
      onConfirm: startOverSeating,
    });
  });

  ['se-sample-shortcut-1', 'se-sample-shortcut-2', 'se-sample-shortcut-3', 'se-sample-shortcut-5'].forEach((id) => {
    document.getElementById(id)?.addEventListener('click', () => promptLoadSample(rerender));
  });

  document.getElementById('wizard-back-btn')?.addEventListener('click', () => {
    stopPolling();
    se.step = Math.max(1, se.step - 1);
    rerender();
  });

  document.getElementById('wizard-next-btn')?.addEventListener('click', async () => {
    stopPolling();
    se.step = Math.min(7, se.step + 1);
    if ((se.step === 5 || se.step === 6) && se.timetable && se.campus && se.people) {
      try {
        await refreshSeatingReadiness();
      } catch (err) {
        showToast(err.message, 'error');
      }
    }
    rerender();
  });

  // Step 1
  const formTT = document.getElementById('se-form-timetable');
  if (formTT) {
    formTT.querySelectorAll('input[name="se-source"]').forEach((r) => {
      r.addEventListener('change', () => {
        document.getElementById('se-tt-upload-box').hidden = r.value !== 'upload';
      });
    });

    formTT.addEventListener('submit', async (e) => {
      e.preventDefault();
      const chosenSrc = formTT.querySelector('input[name="se-source"]:checked').value;
      const errBox = document.getElementById('se-tt-errors');
      if (chosenSrc === 'handoff' && store.handoffTimetable) {
        se.timetable = store.handoffTimetable;
        se.source = 'handoff';
        se._lastHandoff = store.handoffTimetable;
        se.inputs = null;
        se.valid[1] = true;
        if (store.handoffInputs) {
          se.campus = {
            buildings: store.handoffInputs.buildings,
            rooms: store.handoffInputs.rooms,
            blocked: store.handoffInputs.blocked,
          };
          se.people = {
            students: store.handoffInputs.students,
            attendance: store.handoffInputs.attendance,
          };
          se.valid[2] = true;
          se.valid[3] = true;
          se.valid[4] = true;
        }
        resetSeatingResults();
        rerender();
        return;
      }

      if (chosenSrc === 'sample' && store.sampleTimetable) {
        se.timetable = store.sampleTimetable;
        se.source = 'sample';
        se.inputs = null;
        se.valid[1] = true;
        se.valid[5] = false;
        resetSeatingResults();
        rerender();
        return;
      }

      const file = getDropzoneFiles('se-tt-file')[0];
      if (!file) {
        se.valid[1] = false;
        errBox.innerHTML = `<div class="alert alert-error"><span>${esc(store.bootstrap.guide.msg.se_upload_first)}</span></div>`;
        return;
      }
      const fd = new FormData();
      fd.append('file', file);
      try {
        const res = await apiJson('/api/seating/validate-timetable', { method: 'POST', body: fd });
        if (!res.valid) {
          se.valid[1] = false;
          errBox.innerHTML = renderErrorsTable(res.errors);
          return;
        }
        clearDropzones(['se-tt-file']);
        se.timetable = res.timetable;
        se.source = 'upload';
        se.inputs = null;
        se.valid[1] = true;
        if (se.people) {
          const allPresent = se.timetable.every((en) => Boolean(se.people.attendance[en.course_code]));
          if (!allPresent) se.valid[3] = false;
        }
        resetSeatingResults();
        rerender();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }

  // Step 2
  const formCampus = document.getElementById('se-form-campus');
  if (formCampus) {
    formCampus.addEventListener('submit', async (e) => {
      e.preventDefault();
      const bFile = getDropzoneFiles('se-buildings-file')[0];
      const rFile = getDropzoneFiles('se-rooms-file')[0];
      const blFile = getDropzoneFiles('se-blocked-file')[0];
      if (!bFile && !rFile && !blFile && se.campus) {
        showToast(store.bootstrap.guide.msg.no_new_campus, 'info');
        se.valid[2] = true;
        rerender();
        return;
      }
      const fd = new FormData();
      if (bFile) fd.append('buildings', bFile);
      if (rFile) fd.append('rooms', rFile);
      if (blFile) fd.append('blocked', blFile);
      try {
        const res = await apiJson('/api/seating/upload-campus', { method: 'POST', body: fd });
        if (res.needs_clean_confirm) {
          se.cleanCampusPending = res;
          se.errors = [];
          se.valid[2] = false;
        } else if (!res.valid) {
          se.cleanCampusPending = null;
          se.errors = res.errors || [];
          se.campus = null;
          se.valid[2] = false;
        } else {
          se.cleanCampusPending = null;
          se.errors = [];
          se.campus = res.campus;
          se.inputs = null;
          se.valid[2] = true;
          clearDropzones(['se-buildings-file', 'se-rooms-file', 'se-blocked-file']);
          resetSeatingResults();
        }
        rerender();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }

  document.getElementById('se-apply-campus-fixes-btn')?.addEventListener('click', async () => {
    if (!se.cleanCampusPending) return;
    try {
      const res = await apiJson('/api/seating/confirm-campus', {
        method: 'POST',
        body: JSON.stringify({ cleaned_tables: se.cleanCampusPending.cleaned_tables }),
      });
      se.cleanCampusPending = null;
      if (!res.valid) {
        se.errors = res.errors || [];
        se.campus = null;
        se.valid[2] = false;
      } else {
        se.errors = [];
        se.campus = res.campus;
        se.inputs = null;
        se.valid[2] = true;
        clearDropzones(['se-buildings-file', 'se-rooms-file', 'se-blocked-file']);
        resetSeatingResults();
        showToast('Campus formatting fixes applied.', 'ok');
      }
      rerender();
    } catch (err) {
      showToast(err.message, 'error');
    }
  });

  // Step 3
  const formStudents = document.getElementById('se-form-students');
  if (formStudents) {
    formStudents.addEventListener('submit', async (e) => {
      e.preventDefault();
      const sFile = getDropzoneFiles('se-students-file')[0];
      const attFiles = getDropzoneFiles('se-attendance-files');
      const codes = Array.from(new Set((se.timetable || []).map((en) => en.course_code))).sort();

      if (
        !sFile &&
        !attFiles.length &&
        se.people &&
        codes.every((c) => Boolean(se.people.attendance[c]))
      ) {
        showToast(store.bootstrap.guide.msg.no_new_people, 'info');
        se.valid[3] = true;
        rerender();
        return;
      }
      const fd = new FormData();
      fd.append('course_codes_json', JSON.stringify(codes));
      if (sFile) fd.append('students', sFile);
      attFiles.forEach((f) => fd.append('attendance', f));
      try {
        const res = await apiJson('/api/seating/upload-students', { method: 'POST', body: fd });
        if (res.needs_clean_confirm) {
          se.cleanPeoplePending = res;
          se.errors = [];
          se.valid[3] = false;
        } else if (!res.valid) {
          se.cleanPeoplePending = null;
          se.errors = res.errors || [];
          se.people = null;
          se.valid[3] = false;
        } else {
          se.cleanPeoplePending = null;
          se.errors = [];
          se.people = res.people;
          se.inputs = null;
          se.valid[3] = true;
          clearDropzones(['se-students-file', 'se-attendance-files']);
          resetSeatingResults();
        }
        rerender();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }

  document.getElementById('se-apply-people-fixes-btn')?.addEventListener('click', async () => {
    if (!se.cleanPeoplePending) return;
    try {
      const res = await apiJson('/api/seating/confirm-students', {
        method: 'POST',
        body: JSON.stringify({
          cleaned_tables: se.cleanPeoplePending.cleaned_tables,
          course_codes: se.cleanPeoplePending.course_codes || [],
          name_errors: se.cleanPeoplePending.name_errors || [],
        }),
      });
      se.cleanPeoplePending = null;
      if (!res.valid) {
        se.errors = res.errors || [];
        se.people = null;
        se.valid[3] = false;
      } else {
        se.errors = [];
        se.people = res.people;
        se.inputs = null;
        se.valid[3] = true;
        clearDropzones(['se-students-file', 'se-attendance-files']);
        resetSeatingResults();
        showToast('Student formatting fixes applied.', 'ok');
      }
      rerender();
    } catch (err) {
      showToast(err.message, 'error');
    }
  });

  // Step 4
  const formSettings = document.getElementById('se-form-settings');
  if (formSettings) {
    formSettings.querySelectorAll('input[name="se-seating-layout"]').forEach((r) => {
      r.addEventListener('change', () => {
        const isCol = r.value === 'column_alternating';
        const gapEl = document.getElementById('se-gap');
        const colEl = document.getElementById('se-col-gap');
        const gapHint = document.getElementById('se-gap-hint');
        const colHint = document.getElementById('se-col-gap-hint');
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

    formSettings.addEventListener('submit', (e) => {
      e.preventDefault();
      const layoutEl = formSettings.querySelector('input[name="se-seating-layout"]:checked');
      const seatingLayout = layoutEl ? layoutEl.value : 'row_alternating';
      const isCol = seatingLayout === 'column_alternating';
      const gap = Number(document.getElementById('se-gap').value);
      const colGap = Number(document.getElementById('se-col-gap').value);
      const maxC = Number(document.getElementById('se-max-courses').value);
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
      const changed =
        seatingLayout !== (se.seatingLayout || 'row_alternating') ||
        gap !== se.gap ||
        colGap !== se.colGap ||
        maxC !== se.maxCoursesPerRoom;
      se.seatingLayout = seatingLayout;
      se.gap = gap;
      se.colGap = colGap;
      se.maxCoursesPerRoom = maxC;
      se.method = formSettings.querySelector('input[name="se-method"]:checked').value;
      se.timeLimit = Number(document.getElementById('se-time-limit').value);
      se.seed = Number(document.getElementById('se-seed').value);
      se.valid[4] = true;
      if (changed) resetSeatingResults();
      rerender();
    });
  }

  // Step 5
  document.getElementById('se-recheck-btn')?.addEventListener('click', async () => {
    try {
      await refreshSeatingReadiness();
      rerender();
    } catch (err) {
      showToast(err.message, 'error');
    }
  });

  // Step 6
  const formGen = document.getElementById('se-form-generate');
  if (formGen) {
    let genLayoutChanged = false;
    formGen.querySelectorAll('input[name="se-gen-layout"]').forEach((r) => {
      r.addEventListener('change', () => {
        const nextLayout = r.value;
        const isCol = nextLayout === 'column_alternating';
        se.seatingLayout = nextLayout;
        if (isCol) {
          if (Number(se.gap) === 0 && Number(se.colGap) === 1) {
            se.gap = 1;
            se.colGap = 0;
          }
        } else {
          if (Number(se.gap) === 1 && Number(se.colGap) === 0) {
            se.gap = 0;
            se.colGap = 1;
          } else if (Number(se.colGap) < 1) {
            se.colGap = 1;
          }
        }
        genLayoutChanged = true;
        const summary = document.getElementById('se-gen-summary');
        if (summary) {
          summary.innerHTML = `Pattern: <strong>${isCol ? 'Alternate by columns' : 'Alternate by rows'}</strong> · Row gap: <strong>${se.gap}</strong> · Column gap: <strong>${se.colGap}</strong> · Max courses/room: <strong>${se.maxCoursesPerRoom}</strong>`;
        }
      });
    });

    formGen.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (genLayoutChanged || !se.inputs || !se.runTimetable) {
        try {
          await refreshSeatingReadiness();
          genLayoutChanged = false;
        } catch (err) {
          showToast(err.message, 'error');
          return;
        }
      }
      const layoutChoice = se.seatingLayout || 'column_alternating';
      se.method = formGen.querySelector('input[name="se-gen-method"]:checked').value;
      se.timeLimit = Number(document.getElementById('se-gen-limit').value);
      try {
        const res = await apiJson('/api/seating/submit', {
          method: 'POST',
          body: JSON.stringify({
            inputs: se.inputs,
            run_timetable: se.runTimetable,
            method: se.method,
            gap: Number(se.gap),
            col_gap:
              layoutChoice === 'column_alternating'
                ? Number(se.colGap)
                : Math.max(1, Number(se.colGap)),
            max_courses_per_room: se.maxCoursesPerRoom,
            seating_layout: layoutChoice,
            time_limit_seconds: se.timeLimit,
            seed: se.seed,
          }),
        });
        se.activeRunId = res.run_id;
        se.job = res.job;
        window.dispatchEvent(new CustomEvent('sep:status-update'));
        const url = new URL(window.location.href);
        url.searchParams.set('run', res.run_id);
        url.hash = '#seating';
        history.replaceState(null, '', url.toString());
        rerender();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });

    if (se.activeRunId && se.job && (se.job.status === 'pending' || se.job.status === 'running')) {
      stopPolling();
      let pollErrors = 0;
      let inFlight = false;
      store.pollTimer = setInterval(async () => {
        if (inFlight) return;
        inFlight = true;
        try {
          const data = await apiJson(`/api/jobs/${encodeURIComponent(se.activeRunId)}`);
          pollErrors = 0;
          se.job = data.job;
          const panel = document.getElementById('se-job-panel');
          if (panel) panel.innerHTML = renderSeatingJobPanelHtml(se.job);
          if (se.job.status === 'done' || se.job.status === 'failed') {
            stopPolling();
            window.dispatchEvent(new CustomEvent('sep:status-update'));
            if (se.job.status === 'done' && se.job.outcome === 'success') {
              await restoreSeatingRun(se.activeRunId);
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

  // Step 7
  document.getElementById('se-preview-session')?.addEventListener('change', (e) => {
    se.previewSession = e.target.value;
    rerender();
  });

  document.getElementById('se-preview-building')?.addEventListener('change', (e) => {
    se.previewBuilding = e.target.value;
    se.previewFloor = '';
    se.previewRoom = '';
    rerender();
  });

  document.getElementById('se-preview-floor')?.addEventListener('change', (e) => {
    se.previewFloor = e.target.value;
    se.previewRoom = '';
    rerender();
  });

  document.getElementById('se-preview-room')?.addEventListener('change', (e) => {
    se.previewRoom = e.target.value;
    rerender();
  });

  container.querySelectorAll('.seat-cell-occupied').forEach((cell) => {
    cell.addEventListener('click', () => {
      const hint = document.getElementById('seat-inspect-hint');
      if (hint) hint.textContent = cell.getAttribute('data-seat-info') || '';
    });
  });

  container.querySelectorAll('[data-se-tab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      se.activeTab = btn.getAttribute('data-se-tab');
      rerender();
    });
  });

  document.getElementById('se-rs-day-select')?.addEventListener('change', (e) => {
    se.roomScheduleDay = e.target.value;
    rerender();
  });

  document.getElementById('se-ss-day-select')?.addEventListener('change', (e) => {
    se.studentSeatsDay = e.target.value;
    rerender();
  });

  container.querySelectorAll('.day-pill[data-day-target]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.getAttribute('data-day-target');
      const val = btn.getAttribute('data-day-pick');
      if (target === 'se-rs-day-select') {
        se.roomScheduleDay = val;
        rerender();
      } else if (target === 'se-ss-day-select') {
        se.studentSeatsDay = val;
        rerender();
      }
    });
  });

  document.getElementById('se-ss-search')?.addEventListener('input', (e) => {
    se.studentSeatsQuery = e.target.value;
    const q = String(e.target.value || '').trim().toLowerCase();
    container.querySelectorAll('[data-ss-day-card]').forEach((card) => {
      let shown = 0;
      const rows = card.querySelectorAll('tr[data-search-text]');
      rows.forEach((tr) => {
        const match = !q || (tr.getAttribute('data-search-text') || '').includes(q);
        tr.hidden = !match;
        if (match) shown += 1;
      });
      const countEl = card.querySelector('.ss-day-count');
      if (countEl) {
        const total = Number(countEl.getAttribute('data-total') || rows.length);
        countEl.textContent = q
          ? `${shown} of ${total} student seat(s)`
          : `${total} student seat(s)`;
      }
    });
  });

  const applySeatChange = async (tr) => {
    const key = tr.getAttribute('data-seat-key');
    const [day, start, course, roll] = key.split('::');
    const roomLabel = tr.querySelector('.se-edit-room').value;
    const rowVal = Number(tr.querySelector('.se-edit-row').value);
    const colVal = Number(tr.querySelector('.se-edit-col').value);
    const rmObj = (se.roomOptions || []).find((r) => r.label === roomLabel);
    if (!rmObj) return;
    if (!se.originalAssignments) se.originalAssignments = structuredClone(se.assignments);

    se.assignments = se.assignments.map((s) => {
      if (s.date === day && s.start === start && s.course_code === course && s.roll_no === roll) {
        return {
          ...s,
          building_id: rmObj.building_id,
          room_id: rmObj.room_id,
          row: rowVal,
          column: colVal,
        };
      }
      return s;
    });
    se.editedKeys.add(key);

    try {
      const evalPayload = se.activeRunId
        ? {
            run_id: se.activeRunId,
            assignments: se.assignments,
          }
        : {
            inputs: se.inputs,
            run_timetable: se.runTimetable,
            assignments: se.assignments,
            gap: Number(se.gap),
            col_gap:
              (se.seatingLayout || 'row_alternating') === 'column_alternating'
                ? Number(se.colGap)
                : Math.max(1, Number(se.colGap)),
            max_courses_per_room: se.maxCoursesPerRoom,
            seating_layout: se.seatingLayout || 'row_alternating',
          };
      const evaluated = await apiJson('/api/seating/evaluate', {
        method: 'POST',
        body: JSON.stringify(evalPayload),
      });
      se.assignments = evaluated.assignments;
      se.verified = Boolean(evaluated.verified);
      se.violations = evaluated.violations || [];
      se.stats = evaluated.stats;
      se.colors = evaluated.colors || {};
      se.roomSchedule = evaluated.room_schedule || [];
      se.studentSeats = evaluated.student_seats || [];
      se.buildings = evaluated.buildings || se.buildings || [];
      se.roomOptions = evaluated.room_options || se.roomOptions || [];
      se.courseSections = evaluated.course_sections || se.courseSections || {};
      se.valid[7] = se.verified;
      rerender();
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  container.querySelectorAll('tr[data-seat-key]').forEach((tr) => {
    tr.querySelector('.se-edit-room').addEventListener('change', () => applySeatChange(tr));
    tr.querySelector('.se-edit-row').addEventListener('change', () => applySeatChange(tr));
    tr.querySelector('.se-edit-col').addEventListener('change', () => applySeatChange(tr));
  });

  document.getElementById('se-reset-edits-btn')?.addEventListener('click', async () => {
    if (!se.originalAssignments) return;
    se.assignments = structuredClone(se.originalAssignments);
    se.editedKeys = new Set();
    try {
      const resetPayload = se.activeRunId
        ? { run_id: se.activeRunId }
        : {
            inputs: se.inputs,
            run_timetable: se.runTimetable,
            assignments: se.assignments,
            gap: Number(se.gap),
            col_gap:
              (se.seatingLayout || 'row_alternating') === 'column_alternating'
                ? Number(se.colGap)
                : Math.max(1, Number(se.colGap)),
            max_courses_per_room: se.maxCoursesPerRoom,
            seating_layout: se.seatingLayout || 'row_alternating',
          };
      const evaluated = await apiJson('/api/seating/evaluate', {
        method: 'POST',
        body: JSON.stringify(resetPayload),
      });
      se.assignments = evaluated.assignments;
      se.verified = Boolean(evaluated.verified);
      se.violations = evaluated.violations || [];
      se.stats = evaluated.stats;
      se.colors = evaluated.colors || {};
      se.roomSchedule = evaluated.room_schedule || [];
      se.studentSeats = evaluated.student_seats || [];
      se.buildings = evaluated.buildings || se.buildings || [];
      se.roomOptions = evaluated.room_options || se.roomOptions || [];
      se.courseSections = evaluated.course_sections || se.courseSections || {};
      se.valid[7] = se.verified;
      rerender();
    } catch (err) {
      showToast(err.message, 'error');
    }
  });

  container.querySelectorAll('.se-dl-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const fmt = btn.getAttribute('data-fmt');
      const name = btn.getAttribute('data-name');
      try {
        const isModified = Boolean(se.editedKeys && se.editedKeys.size > 0);
        let exportPayload;
        if (se.activeRunId) {
          exportPayload = {
            run_id: se.activeRunId,
            method: se.resultMeta?.method || 'mrv_fc',
            duration_seconds: se.resultMeta?.duration_seconds || 0,
          };
          if (isModified) {
            exportPayload.assignments = se.assignments;
          }
        } else {
          exportPayload = {
            inputs: se.inputs,
            run_timetable: se.runTimetable,
            assignments: se.assignments,
            gap: Number(se.gap),
            col_gap:
              (se.seatingLayout || 'row_alternating') === 'column_alternating'
                ? Number(se.colGap)
                : Math.max(1, Number(se.colGap)),
            max_courses_per_room: se.maxCoursesPerRoom,
            seating_layout: se.seatingLayout || 'row_alternating',
            method: se.resultMeta?.method || 'mrv_fc',
            duration_seconds: se.resultMeta?.duration_seconds || 0,
          };
        }
        await downloadFilePost(
          `/api/seating/export/${encodeURIComponent(fmt)}`,
          exportPayload,
          name
        );
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  });
}

export function renderSeatingView(container) {
  syncSeatingHandoff();
  const se = store.se;
  const stepsMeta = store.bootstrap.guide.seating_steps;
  if (se.step === 7 && (!se.assignments || !se.runTimetable || !se.inputs)) {
    se.step = 6;
  }

  const renderers = {
    1: renderStep1Timetable,
    2: renderStep2Campus,
    3: renderStep3Students,
    4: renderStep4Settings,
    5: renderStep5Readiness,
    6: renderStep6Generate,
    7: renderStep7Review,
  };

  container.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Seating Arrangement</h1>
        <p class="page-header-subtitle">Seat every student across rooms with empty-row and empty-column spacing and accessible ground-floor allocation.</p>
      </div>
      <button type="button" class="btn btn-outline btn-sm" id="se-start-over-btn">Start over</button>
    </div>
    ${renderStepper(se.step, stepsMeta, se.valid)}
    ${renderStepHeader(stepsMeta, se.step)}
    ${renderers[se.step]()}
    ${renderNavButtons('se', Boolean(se.valid[se.step]))}
  `;

  attachSeatingHandlers(container);
}
