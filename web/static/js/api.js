// Client API layer, browser session token, and shared client state store.

function getOrCreateSessionId() {
  const key = 'sep_session_id';
  let sid = localStorage.getItem(key);
  if (!sid || !/^[A-Za-z0-9_-]{8,64}$/.test(sid)) {
    const arr = new Uint8Array(12);
    crypto.getRandomValues(arr);
    sid = 'sep_' + Array.from(arr, (b) => b.toString(16).padStart(2, '0')).join('');
    localStorage.setItem(key, sid);
  }
  return sid;
}

export const SESSION_ID = getOrCreateSessionId();

export function freshValidMap() {
  return { 1: false, 2: false, 3: false, 4: false, 5: false, 6: false, 7: false };
}

export function createInitialTimetableState() {
  return {
    step: 1,
    valid: freshValidMap(),
    dates: [],
    dayStart: '09:00',
    dayEnd: '17:00',
    waitMinutes: 15,
    alpha: 1.0,
    beta: 1.0,
    courses: [],
    sessionPreview: null,
    inputs: null,
    cleanPending: null,
    errors: [],
    gap: 1,
    colGap: 0,
    maxCoursesPerRoom: 2,
    seatingLayout: 'column_alternating',
    readiness: [],
    recommendation: null,
    mode: 'generate',
    method: 'auto',
    timeLimit: 60,
    seed: 42,
    activeRunId: null,
    job: null,
    resultMeta: null,
    timetable: null,
    originalTimetable: null,
    skipped: [],
    clashes: [],
    violations: [],
    verified: false,
    colors: {},
    daySlots: [],
    dateOptions: [],
    sessionOptions: [],
    roomAllocations: [],
    allocationsByCourse: {},
    roomsUsed: 0,
    courseSections: {},
    activeTab: 'schedule',
    scheduleDay: '',
    roomAllocDay: '',
    fixedCount: 0,
    checkCount: 0,
    workerId: 'local-worker',
  };
}

export function createInitialSeatingState() {
  return {
    step: 1,
    valid: freshValidMap(),
    timetable: null,
    source: 'upload',
    campus: null,
    people: null,
    inputs: null,
    runTimetable: null,
    cleanCampusPending: null,
    cleanPeoplePending: null,
    errors: [],
    gap: 1,
    colGap: 0,
    maxCoursesPerRoom: 2,
    seatingLayout: 'column_alternating',
    method: 'auto',
    timeLimit: 60,
    seed: 42,
    readiness: [],
    ruleBreaks: [],
    readinessBlocked: false,
    recommendation: null,
    activeRunId: null,
    job: null,
    resultMeta: null,
    assignments: null,
    originalAssignments: null,
    editedKeys: new Set(),
    verified: false,
    violations: [],
    stats: null,
    colors: {},
    roomSchedule: [],
    studentSeats: [],
    buildings: [],
    roomOptions: [],
    blocked: [],
    courseSections: {},
    previewSession: '',
    previewBuilding: '',
    previewFloor: '',
    previewRoom: '',
    activeTab: 'room',
    roomScheduleDay: '',
    studentSeatsDay: '',
    studentSeatsQuery: '',
    workerId: 'local-worker',
  };
}

export const store = {
  route: 'home',
  bootstrap: null,
  status: null,
  sampleLoaded: false,
  handoffTimetable: null,
  handoffInputs: null,
  tt: createInitialTimetableState(),
  se: createInitialSeatingState(),
  pendingFiles: {},
  pollTimer: null,
  onNavigate: null,
};

export function stopPolling() {
  if (store.pollTimer !== null) {
    clearInterval(store.pollTimer);
    store.pollTimer = null;
  }
}

export async function apiJson(url, options = {}) {
  const headers = {
    'X-Session-Id': SESSION_ID,
    ...(options.headers || {}),
  };
  if (options.body && !(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  const resp = await fetch(url, { ...options, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(data.error || `Request failed (${resp.status})`);
    err.status = resp.status;
    err.data = data;
    throw err;
  }
  return data;
}

export async function downloadFilePost(url, payload, fallbackFilename) {
  const resp = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Session-Id': SESSION_ID,
    },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    const errData = await resp.json().catch(() => ({}));
    throw new Error(errData.error || `Download failed (${resp.status})`);
  }
  const blob = await resp.blob();
  const disp = resp.headers.get('Content-Disposition') || '';
  const match = disp.match(/filename="([^"]+)"/i);
  const filename = match ? match[1] : fallbackFilename;
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}
