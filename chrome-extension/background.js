// Background service worker of the Ankify Sync extension.
//
// Two inputs end up as JSON files in ~/Downloads/ankify, where the Ankify MCP
// server reads them:
// - google-translate-<install id>.json: on a timer the worker fetches
//   https://translate.google.com/saved with the Google cookies of this Chrome
//   profile and extracts the saved phrases.
// - text-input-<install id>.json: the texts the app user adds in the popup or
//   through the right-click menu. The popup stores them in chrome.storage.local,
//   and this worker writes the file 1.5 seconds after the last change.
//
// When the app user connected the extension with a public Ankify server, the worker
// uploads the same JSON to that server and writes no files.
// See README.md in this folder.

import { SignInNeededError, normalizeServerUrl, sendToServer, signIn } from './public_server.js';
import { buildSnapshot } from './saved_page_parser.js';
import { addText, buildTextInputFile, sanitizeRows } from './text_input_store.js';

const SAVED_PAGE_URL = 'https://translate.google.com/saved';
const ALARM_NAME = 'sync-saved-phrases';
const SYNC_PERIOD_MINUTES = 15;
// The kinds of input. They are a part of the file names and of the upload addresses.
const GOOGLE_TRANSLATE = 'google-translate';
const TEXT_INPUT = 'text-input';
// Relative to the Chrome download directory. Chrome creates the folder.
const FILES_FOLDER = 'ankify';
const DOWNLOAD_TIMEOUT_MS = 30_000;
const TEXT_INPUT_WRITE_DELAY_MS = 1500;
const MENU_ITEM_ID = 'add-text';
const BADGE_FLASH_MS = 2000;

// Chrome can stop this worker during a sign-in. Then nothing is busy after the restart.
void chrome.storage.local.set({ publicServerBusy: false });

chrome.runtime.onInstalled.addListener(() => {
  void ensureAlarm();
  void ensureContextMenu();
  void sync({ force: true });
  void deliverTextInputIfChanged();
});

chrome.runtime.onStartup.addListener(() => {
  void ensureAlarm();
  void sync({ force: false });
  void deliverTextInputIfChanged();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    void sync({ force: false });
    void deliverTextInputIfChanged();
  }
});

// A click on the icon opens the popup. The popup asks for a sync when it opens
// and when "Sync now" is clicked. It also starts the connection with a public server.
const MESSAGE_HANDLERS = {
  'sync-google-translate': (message) => sync({ force: Boolean(message.force) }),
  'connect-public-server': () => connectPendingPublicServer(),
  'disconnect-public-server': () => disconnectPublicServer(),
};

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  const handler = message && MESSAGE_HANDLERS[message.type];
  if (!handler) {
    return false;
  }
  handler(message).then(() => sendResponse({ done: true }));
  return true;
});

// Chrome can close the popup while it asks the app user for the permission. Then the
// popup cannot send its message, and this listener continues.
chrome.permissions.onAdded.addListener(() => void connectPendingPublicServer());

chrome.contextMenus.onClicked.addListener((info) => {
  if (info.menuItemId === MENU_ITEM_ID && typeof info.selectionText === 'string') {
    void addSelectedText(info.selectionText);
  }
});

// The popup changes the stored texts. Deliver them a moment after the last change.
let textInputWriteTimer;
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === 'local' && changes.textInput) {
    clearTimeout(textInputWriteTimer);
    textInputWriteTimer = setTimeout(() => void deliverTextInputIfChanged(), TEXT_INPUT_WRITE_DELAY_MS);
  }
});

async function ensureAlarm() {
  const existing = await chrome.alarms.get(ALARM_NAME);
  if (!existing) {
    await chrome.alarms.create(ALARM_NAME, { periodInMinutes: SYNC_PERIOD_MINUTES });
  }
}

async function ensureContextMenu() {
  await chrome.contextMenus.removeAll();
  chrome.contextMenus.create({
    id: MENU_ITEM_ID,
    title: 'Add to Ankify',
    contexts: ['selection'],
  });
}

// Text input

/**
 * Adds the selected text of a web page and shows "+1" on the icon for a moment.
 * A text that is already in the list shows "+0".
 * @param {string} selectionText
 */
async function addSelectedText(selectionText) {
  const { textInput } = await chrome.storage.local.get(['textInput']);
  const result = addText(sanitizeRows(textInput), selectionText);
  if (result.added) {
    await chrome.storage.local.set({ textInput: result.rows });
  }
  if (result.index !== -1) {
    await flashBadge(result.added ? '+1' : '+0');
  }
}

/**
 * Delivers the stored texts when they differ from the texts delivered last time.
 */
async function deliverTextInputIfChanged() {
  try {
    const { textInput, lastTextInputJson } = await chrome.storage.local.get([
      'textInput',
      'lastTextInputJson',
    ]);
    const rows = sanitizeRows(textInput);
    const rowsJson = JSON.stringify(rows);
    if (rowsJson === lastTextInputJson) {
      return;
    }
    const file = buildTextInputFile(rows);
    await deliver(TEXT_INPUT, file);
    await chrome.storage.local.set({
      lastTextInputJson: rowsJson,
      lastTextInputWriteAt: file.written_at,
      lastTextInputError: null,
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    await chrome.storage.local.set({ lastTextInputError: message });
  }
}

// Google Translate

/**
 * One sync run. `force` delivers the list even when nothing changed.
 * @param {{force: boolean}} options
 */
async function sync({ force }) {
  try {
    const html = await fetchSavedPage();
    const snapshot = buildSnapshot(html);
    const rowsJson = JSON.stringify(snapshot.rows);
    const state = await chrome.storage.local.get(['lastRowsJson']);
    const changed = rowsJson !== state.lastRowsJson;

    if (changed || force) {
      await deliver(GOOGLE_TRANSLATE, snapshot);
      await chrome.storage.local.set({
        lastRowsJson: rowsJson,
        lastWriteAt: snapshot.fetched_at,
      });
    }
    await chrome.storage.local.set({
      lastSyncAt: snapshot.fetched_at,
      lastRowCount: snapshot.row_count,
      lastAccount: snapshot.account,
      lastError: null,
      lastErrorAt: null,
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    await chrome.storage.local.set({
      lastError: message,
      lastErrorAt: new Date().toISOString(),
    });
  }
  await refreshBadge();
}

async function fetchSavedPage() {
  // A signed-out profile is redirected to the Google sign-in page. With
  // redirect: 'manual' that shows up as an opaque redirect response, which is
  // easier to detect than following it to a host without permission.
  const response = await fetch(SAVED_PAGE_URL, {
    credentials: 'include',
    cache: 'no-store',
    redirect: 'manual',
  });
  if (response.type === 'opaqueredirect') {
    throw new Error(
      'Google redirected the Saved page, most likely to the sign-in page. Sign in to Google in this Chrome profile.',
    );
  }
  if (!response.ok) {
    throw new Error(`Google Translate answered HTTP ${response.status}`);
  }
  return response.text();
}

// Public server

// The tasks for the public server run one after the other. One reason is that each
// refresh token works one time.
let lastServerTask = Promise.resolve();

/**
 * @template T
 * @param {() => Promise<T>} task
 * @returns {Promise<T>}
 */
function afterOtherServerTasks(task) {
  const result = lastServerTask.then(task);
  lastServerTask = result.catch(() => {});
  return result;
}

/**
 * Connects with the server whose address the popup stored. The popup and the listener
 * for new permissions both call this. Only the first call finds the address.
 */
async function connectPendingPublicServer() {
  const pendingPublicServerUrl = await afterOtherServerTasks(async () => {
    const stored = await chrome.storage.local.get(['pendingPublicServerUrl']);
    await chrome.storage.local.remove(['pendingPublicServerUrl']);
    return stored.pendingPublicServerUrl;
  });
  if (!pendingPublicServerUrl) {
    return;
  }
  await changePublicServer(async () => {
    const connection = await signIn({
      serverUrl: normalizeServerUrl(pendingPublicServerUrl),
      redirectUrl: chrome.identity.getRedirectURL(),
      openSignInPage: (url) => chrome.identity.launchWebAuthFlow({ url, interactive: true }),
    });
    await afterOtherServerTasks(async () => {
      // The first upload shows whether the server accepts this account.
      const { textInput } = await chrome.storage.local.get(['textInput']);
      const path = `/extension-input/${await getInstallId()}/${TEXT_INPUT}`;
      const file = buildTextInputFile(sanitizeRows(textInput));
      let checkedConnection = connection;
      await sendToServer(connection, path, { method: 'PUT', json: file }, async (newConnection) => {
        checkedConnection = newConnection;
      });
      await savePublicServer(checkedConnection);
    });
  });
}

/** Deletes the uploaded input from the server and forgets the connection. */
async function disconnectPublicServer() {
  await changePublicServer(() =>
    afterOtherServerTasks(async () => {
      const { publicServer } = await chrome.storage.local.get(['publicServer']);
      if (publicServer) {
        const path = `/extension-input/${await getInstallId()}`;
        await sendToServer(publicServer, path, { method: 'DELETE' }, savePublicServer);
        await chrome.storage.local.remove(['publicServer']);
      }
    }),
  );
}

/**
 * Runs `change`. Afterwards everything is delivered again, to the new place.
 * @param {() => Promise<void>} change
 */
async function changePublicServer(change) {
  await chrome.storage.local.set({ publicServerBusy: true, publicServerError: null });
  try {
    await change();
    await chrome.storage.local.remove(['lastRowsJson', 'lastTextInputJson']);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    await chrome.storage.local.set({ publicServerError: message });
  }
  await chrome.storage.local.set({ publicServerBusy: false });
  await deliverTextInputIfChanged();
  await sync({ force: false });
}

async function savePublicServer(publicServer) {
  await chrome.storage.local.set({ publicServer });
}

// Shared

/**
 * Uploads the input to the connected public server. Without a connection it writes
 * the file ~/Downloads/ankify/<kind>-<install id>.json.
 * @param {string} kind
 * @param {object} content
 */
async function deliver(kind, content) {
  const installId = await getInstallId();
  await afterOtherServerTasks(async () => {
    const { publicServer } = await chrome.storage.local.get(['publicServer']);
    if (publicServer) {
      const path = `/extension-input/${installId}/${kind}`;
      try {
        await sendToServer(publicServer, path, { method: 'PUT', json: content }, savePublicServer);
      } catch (error) {
        if (error instanceof SignInNeededError) {
          // With this error the popup offers "Sign in again".
          await chrome.storage.local.set({ publicServerError: error.message });
        }
        throw error;
      }
    } else {
      await writeJsonFile(`${FILES_FOLDER}/${kind}-${installId}.json`, content);
    }
  });
}

async function getInstallId() {
  const { installId } = await chrome.storage.local.get(['installId']);
  if (installId) {
    return installId;
  }
  const newId = crypto.randomUUID();
  await chrome.storage.local.set({ installId: newId });
  return newId;
}

/**
 * Writes a JSON file through the downloads API, replacing the previous file.
 * @param {string} filename Relative to the Chrome download directory.
 * @param {object} content
 */
async function writeJsonFile(filename, content) {
  const json = JSON.stringify(content, null, 1);
  const url = `data:application/json;base64,${toBase64(json)}`;
  const downloadId = await chrome.downloads.download({
    url,
    filename,
    conflictAction: 'overwrite',
    saveAs: false,
  });
  await waitForDownload(downloadId);
  // Keep the file, drop the entry from the download list.
  await chrome.downloads.erase({ id: downloadId });
}

/**
 * @param {string} text
 */
function toBase64(text) {
  const bytes = new TextEncoder().encode(text);
  let binary = '';
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

/**
 * Resolves when the download is complete, rejects when it fails or times out.
 * @param {number} downloadId
 */
function waitForDownload(downloadId) {
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      cleanup();
      reject(new Error('Writing the file timed out'));
    }, DOWNLOAD_TIMEOUT_MS);

    function cleanup() {
      clearTimeout(timeout);
      chrome.downloads.onChanged.removeListener(onChanged);
    }

    function onChanged(delta) {
      if (delta.id !== downloadId || !delta.state) {
        return;
      }
      if (delta.state.current === 'complete') {
        cleanup();
        resolve();
      } else if (delta.state.current === 'interrupted') {
        cleanup();
        const reason = delta.error ? delta.error.current : 'interrupted';
        reject(new Error(`Writing the file failed: ${reason}`));
      }
    }

    chrome.downloads.onChanged.addListener(onChanged);

    // The download may have finished before the listener was attached.
    chrome.downloads.search({ id: downloadId }).then((items) => {
      const item = items[0];
      if (item && item.state === 'complete') {
        cleanup();
        resolve();
      } else if (item && item.state === 'interrupted') {
        cleanup();
        reject(new Error(`Writing the file failed: ${item.error ?? 'interrupted'}`));
      }
    });
  });
}

// Badge: a red "!" while the last Google Translate sync failed, otherwise empty.

let badgeTimer;

async function refreshBadge() {
  clearTimeout(badgeTimer);
  const { lastError } = await chrome.storage.local.get(['lastError']);
  if (lastError) {
    await chrome.action.setBadgeBackgroundColor({ color: '#d93025' });
    await chrome.action.setBadgeText({ text: '!' });
  } else {
    await chrome.action.setBadgeText({ text: '' });
  }
}

/**
 * Shows a short green badge, then goes back to the normal badge.
 * @param {string} text
 */
async function flashBadge(text) {
  clearTimeout(badgeTimer);
  await chrome.action.setBadgeBackgroundColor({ color: '#1e8e3e' });
  await chrome.action.setBadgeText({ text });
  badgeTimer = setTimeout(() => void refreshBadge(), BADGE_FLASH_MS);
}
