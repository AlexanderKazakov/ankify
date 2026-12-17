// The popup of the Ankify Sync extension: a text box, the list of added texts,
// and the Google Translate status. The list is rendered from the array stored
// under `textInput` in chrome.storage.local. Every change writes that array back
// at once. The service worker (background.js) delivers it. The lines below the Google
// Translate status are in public_server_panel.js.

import {
  addText,
  deleteText,
  editText,
  formatRelativeTime,
  restoreText,
  sanitizeRows,
} from './text_input_store.js';

const TEXTS_KEY = 'textInput';
const STATUS_KEYS = ['lastSyncAt', 'lastRowCount', 'lastAccount', 'lastError', 'lastTextInputError'];
const UNDO_MS = 5000;

const input = document.getElementById('input');
const composerHint = document.getElementById('composer-hint');
const list = document.getElementById('list');
const writeError = document.getElementById('write-error');
const footer = document.getElementById('footer');
const statusText = document.getElementById('status');
const syncButton = document.getElementById('sync');

/** @type {ReturnType<typeof sanitizeRows>} */
let rows = [];
let editingIndex = -1;
/** The row as it was before the edit started. Restored on Esc or on an empty result. */
let editingOriginal = null;
/** @type {{index: number, row: object, timer: number} | null} */
let pendingUndo = null;

void init();

async function init() {
  const state = await chrome.storage.local.get([TEXTS_KEY, ...STATUS_KEYS]);
  rows = sanitizeRows(state[TEXTS_KEY]);
  render();
  renderStatus(state);
  input.focus();
  // Opening the popup also syncs Google Translate. The list is delivered only
  // when it changed. "Sync now" always delivers it.
  void requestSync(false);
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local') {
    return;
  }
  if (changes[TEXTS_KEY]) {
    const incoming = sanitizeRows(changes[TEXTS_KEY].newValue);
    if (JSON.stringify(incoming) !== JSON.stringify(rows)) {
      rows = incoming;
      render();
    }
  }
  if (STATUS_KEYS.some((key) => key in changes)) {
    void chrome.storage.local.get(STATUS_KEYS).then(renderStatus);
  }
});

// Text box

input.addEventListener('input', () => {
  autoGrow(input);
  composerHint.hidden = input.value.trim() === '';
});

input.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    void submit();
  }
});

async function submit() {
  const result = addText(rows, input.value);
  if (result.index === -1) {
    return;
  }
  finishEditIfAny();
  dropPendingUndo();
  input.value = '';
  autoGrow(input);
  composerHint.hidden = true;
  if (result.added) {
    rows = result.rows;
    await saveRows();
  }
  render();
  revealRow(result.index);
}

// List

function render() {
  list.replaceChildren();
  if (rows.length === 0 && !pendingUndo) {
    const empty = document.createElement('div');
    empty.className = 'empty';
    empty.append('Nothing added yet.', document.createElement('br'), 'Paste a word or a sentence and press Enter.');
    list.append(empty);
    return;
  }
  rows.forEach((row, index) => {
    if (pendingUndo && pendingUndo.index === index) {
      list.append(undoLine());
    }
    list.append(index === editingIndex ? editingRow(row, index) : rowElement(row, index));
  });
  if (pendingUndo && pendingUndo.index >= rows.length) {
    list.append(undoLine());
  }
}

function rowElement(row, index) {
  const element = document.createElement('div');
  element.className = 'row';
  element.dataset.index = String(index);

  const text = document.createElement('div');
  text.className = 'text';
  text.textContent = row.text;
  text.title = 'Click to edit';
  text.addEventListener('click', () => startEdit(index));

  const time = document.createElement('span');
  time.className = 'time';
  time.textContent = formatRelativeTime(row.added_at);
  time.title = `Added ${new Date(row.added_at).toLocaleString()}`;
  if (row.edited_at) {
    time.title += `, edited ${new Date(row.edited_at).toLocaleString()}`;
  }

  const remove = document.createElement('button');
  remove.className = 'delete';
  remove.type = 'button';
  remove.textContent = '×';
  remove.title = 'Delete';
  remove.addEventListener('click', () => void deleteRow(index));

  element.append(text, time, remove);
  return element;
}

function editingRow(row, index) {
  const element = document.createElement('div');
  element.className = 'row editing';
  element.dataset.index = String(index);

  const area = document.createElement('textarea');
  area.rows = 1;
  area.value = row.text;
  // Every keystroke is stored, so nothing is lost when the popup closes.
  area.addEventListener('input', () => {
    autoGrow(area);
    rows = editText(rows, index, area.value);
    void saveRows();
  });
  area.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      void finishEdit(area.value);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      void cancelEdit();
    }
  });
  area.addEventListener('blur', () => {
    if (editingIndex === index) {
      void finishEdit(area.value);
    }
  });

  const hint = document.createElement('div');
  hint.className = 'hint';
  hint.textContent = 'Enter saves · Esc cancels';

  element.append(area, hint);
  return element;
}

function startEdit(index) {
  finishEditIfAny();
  dropPendingUndo();
  editingIndex = index;
  editingOriginal = rows[index];
  render();
  const area = list.querySelector('.row.editing textarea');
  if (area) {
    autoGrow(area);
    area.focus();
    area.setSelectionRange(area.value.length, area.value.length);
  }
}

/**
 * Ends the edit. An empty text restores the original row. A text that equals
 * another row merges into that row: the edited row is removed and the other
 * one is shown.
 * @param {string} value
 */
async function finishEdit(value) {
  if (editingIndex === -1) {
    return;
  }
  const index = editingIndex;
  const original = editingOriginal;
  editingIndex = -1;
  editingOriginal = null;

  const normalized = value.trim();
  if (normalized === '') {
    rows = rows.map((row, position) => (position === index ? original : row));
    await saveRows();
    render();
    return;
  }
  const other = rows.findIndex((row, position) => position !== index && row.text === normalized);
  if (other !== -1) {
    rows = deleteText(rows, index);
    await saveRows();
    render();
    revealRow(other > index ? other - 1 : other);
    return;
  }
  rows = editText(rows, index, normalized);
  await saveRows();
  render();
}

async function cancelEdit() {
  if (editingIndex === -1) {
    return;
  }
  const index = editingIndex;
  const original = editingOriginal;
  editingIndex = -1;
  editingOriginal = null;
  rows = rows.map((row, position) => (position === index ? original : row));
  await saveRows();
  render();
}

function finishEditIfAny() {
  if (editingIndex !== -1) {
    const area = list.querySelector('.row.editing textarea');
    void finishEdit(area ? area.value : '');
  }
}

async function deleteRow(index) {
  finishEditIfAny();
  dropPendingUndo();
  const row = rows[index];
  if (!row) {
    return;
  }
  rows = deleteText(rows, index);
  pendingUndo = {
    index,
    row,
    timer: setTimeout(() => {
      pendingUndo = null;
      render();
    }, UNDO_MS),
  };
  await saveRows();
  render();
}

function undoLine() {
  const element = document.createElement('div');
  element.className = 'undo';
  const label = document.createElement('span');
  label.textContent = 'Deleted';
  const spacer = document.createElement('span');
  spacer.className = 'spacer';
  const undo = document.createElement('button');
  undo.type = 'button';
  undo.className = 'link';
  undo.textContent = 'Undo';
  undo.addEventListener('click', () => void undoDelete());
  element.append(label, spacer, undo);
  return element;
}

async function undoDelete() {
  if (!pendingUndo) {
    return;
  }
  const { index, row } = pendingUndo;
  clearTimeout(pendingUndo.timer);
  pendingUndo = null;
  rows = restoreText(rows, index, row);
  await saveRows();
  render();
  revealRow(index);
}

/** Forgets a pending undo without rendering. The caller renders. */
function dropPendingUndo() {
  if (pendingUndo) {
    clearTimeout(pendingUndo.timer);
    pendingUndo = null;
  }
}

/**
 * Scrolls the row into view and highlights it for a moment.
 * @param {number} index
 */
function revealRow(index) {
  const element = list.querySelector(`.row[data-index="${index}"]`);
  if (!element) {
    return;
  }
  element.scrollIntoView({ block: 'center' });
  element.classList.remove('flash');
  // Force a reflow so that the animation restarts when the class is re-added.
  void element.offsetWidth;
  element.classList.add('flash');
  element.addEventListener('animationend', () => element.classList.remove('flash'), { once: true });
}

async function saveRows() {
  await chrome.storage.local.set({ [TEXTS_KEY]: rows });
}

/**
 * @param {HTMLTextAreaElement} area
 */
function autoGrow(area) {
  area.style.height = 'auto';
  area.style.height = `${area.scrollHeight}px`;
}

// Footer: Google Translate status

function renderStatus(state) {
  footer.classList.toggle('error', Boolean(state.lastError));
  if (state.lastError) {
    statusText.textContent = `Google Translate: ${state.lastError}`;
    statusText.title = state.lastError;
    syncButton.textContent = 'Retry';
  } else if (state.lastSyncAt) {
    const time = new Date(state.lastSyncAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    statusText.textContent = `Google Translate · ${state.lastRowCount ?? 0} saved · synced ${time}`;
    statusText.title = state.lastAccount ? `Account ${state.lastAccount}` : '';
    syncButton.textContent = 'Sync now';
  } else {
    statusText.textContent = 'Google Translate · not synced yet';
    statusText.title = '';
    syncButton.textContent = 'Sync now';
  }
  writeError.hidden = !state.lastTextInputError;
  writeError.textContent = state.lastTextInputError
    ? `Could not deliver the texts: ${state.lastTextInputError}`
    : '';
}

syncButton.addEventListener('click', () => void requestSync(true));

/**
 * Asks the service worker to sync Google Translate. The result arrives through
 * the storage change listener above.
 * @param {boolean} force Deliver the list also when nothing changed.
 */
async function requestSync(force) {
  syncButton.disabled = true;
  syncButton.textContent = 'Syncing…';
  try {
    await chrome.runtime.sendMessage({ type: 'sync-google-translate', force });
  } catch {
    // The service worker reports errors through storage.
  }
  syncButton.disabled = false;
  renderStatus(await chrome.storage.local.get(STATUS_KEYS));
}
