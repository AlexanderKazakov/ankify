// Background service worker of the Ankify Sync extension.
//
// On a timer it fetches https://translate.google.com/saved with the Google
// cookies of this Chrome profile, extracts the saved phrases, and writes them
// as JSON to ~/Downloads/ankify/saved-<install id>.json. The Ankify MCP server
// reads that file. See README.md in this folder.

import { buildSnapshot } from './saved_page_parser.js';

const SAVED_PAGE_URL = 'https://translate.google.com/saved';
const ALARM_NAME = 'sync-saved-phrases';
const SYNC_PERIOD_MINUTES = 15;
// Relative to the Chrome download directory. Chrome creates the folder.
const SNAPSHOT_FILE_PREFIX = 'ankify/saved-';
const DOWNLOAD_TIMEOUT_MS = 30_000;

chrome.runtime.onInstalled.addListener(() => {
  void ensureAlarm();
  void sync({ force: true });
});

chrome.runtime.onStartup.addListener(() => {
  void ensureAlarm();
  void sync({ force: false });
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    void sync({ force: false });
  }
});

// Clicking the extension icon syncs now and always rewrites the file.
chrome.action.onClicked.addListener(() => {
  void sync({ force: true });
});

async function ensureAlarm() {
  const existing = await chrome.alarms.get(ALARM_NAME);
  if (!existing) {
    await chrome.alarms.create(ALARM_NAME, { periodInMinutes: SYNC_PERIOD_MINUTES });
  }
}

/**
 * One sync run. `force` writes the file even when nothing changed.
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
      await writeSnapshotFile(snapshot);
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
    await showOk(snapshot, changed || force);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    await chrome.storage.local.set({
      lastError: message,
      lastErrorAt: new Date().toISOString(),
    });
    await showError(message);
  }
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
 * Writes the snapshot through the downloads API, replacing the previous file.
 * @param {ReturnType<typeof buildSnapshot>} snapshot
 */
async function writeSnapshotFile(snapshot) {
  const installId = await getInstallId();
  const json = JSON.stringify(snapshot, null, 1);
  const url = `data:application/json;base64,${toBase64(json)}`;
  const downloadId = await chrome.downloads.download({
    url,
    filename: `${SNAPSHOT_FILE_PREFIX}${installId}.json`,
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
      reject(new Error('Writing the snapshot file timed out'));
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
        reject(new Error(`Writing the snapshot file failed: ${reason}`));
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
        reject(new Error(`Writing the snapshot file failed: ${item.error ?? 'interrupted'}`));
      }
    });
  });
}

/**
 * @param {ReturnType<typeof buildSnapshot>} snapshot
 * @param {boolean} written
 */
async function showOk(snapshot, written) {
  const time = new Date(snapshot.fetched_at).toLocaleTimeString();
  const account = snapshot.account ? ` (${snapshot.account})` : '';
  const action = written ? 'file written' : 'no change';
  await chrome.action.setBadgeText({ text: '' });
  await chrome.action.setTitle({
    title: `Ankify Sync: ${snapshot.row_count} saved phrases${account}, ${action} at ${time}. Click to sync now.`,
  });
}

/**
 * @param {string} message
 */
async function showError(message) {
  await chrome.action.setBadgeBackgroundColor({ color: '#d93025' });
  await chrome.action.setBadgeText({ text: '!' });
  await chrome.action.setTitle({
    title: `Ankify Sync error: ${message} Click to retry.`,
  });
}
