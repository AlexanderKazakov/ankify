// The part of the popup that connects the extension with a public Ankify server.
// The service worker (background.js) does the work and reports through
// chrome.storage.local. This file only shows the state and starts the actions.

import { normalizeServerUrl } from './public_server.js';

const STATE_KEYS = ['publicServer', 'publicServerBusy', 'publicServerError'];

const statusText = document.getElementById('server-status');
const signInButton = document.getElementById('server-sign-in');
const actionButton = document.getElementById('server-action');
const form = document.getElementById('server-form');
const formLabel = document.getElementById('server-form-label');
const urlInput = document.getElementById('server-url');
const confirmButton = document.getElementById('server-confirm');
const errorText = document.getElementById('server-error');

let connection = null;
let formIsOpen = false;

void chrome.storage.local.get(STATE_KEYS).then(render);

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === 'local' && STATE_KEYS.some((key) => key in changes)) {
    void chrome.storage.local.get(STATE_KEYS).then(render);
  }
});

function render(state) {
  connection = state.publicServer ?? null;
  const busy = Boolean(state.publicServerBusy);
  const error = state.publicServerError;
  if (busy) {
    statusText.textContent = 'Public server · please wait…';
  } else if (connection) {
    statusText.textContent = `Sends to ${new URL(connection.serverUrl).host}`;
  } else {
    statusText.textContent = 'Writes files for the local server';
  }
  // The sign-in can end, for example when the server forgets it.
  signInButton.hidden = busy || !connection || !error;
  actionButton.hidden = busy || formIsOpen;
  actionButton.textContent = connection ? 'Disconnect' : 'Use a public server';
  form.hidden = busy || !formIsOpen;
  formLabel.textContent = connection
    ? 'The server deletes the input that this browser sent. Then the extension writes files for the local server again.'
    : 'Address of the public server';
  urlInput.hidden = Boolean(connection);
  confirmButton.textContent = connection ? 'Disconnect' : 'Connect';
  errorText.hidden = !error || busy;
  errorText.textContent = error ?? '';
}

async function openForm(open) {
  formIsOpen = open;
  render(await chrome.storage.local.get(STATE_KEYS));
  if (open && !connection) {
    urlInput.focus();
  }
}

actionButton.addEventListener('click', () => void openForm(true));
document.getElementById('server-cancel').addEventListener('click', () => void openForm(false));
signInButton.addEventListener('click', () => connect(connection.serverUrl));

form.addEventListener('submit', (event) => {
  event.preventDefault();
  if (connection) {
    void openForm(false);
    void chrome.runtime.sendMessage({ type: 'disconnect-public-server' });
    return;
  }
  try {
    connect(normalizeServerUrl(urlInput.value));
  } catch (error) {
    errorText.hidden = false;
    errorText.textContent = error.message;
  }
});

/**
 * Chrome allows the question for the permission only directly after a click. So
 * nothing may be awaited before it.
 * @param {string} serverUrl
 */
function connect(serverUrl) {
  // The service worker finds the address here, also when Chrome closes this popup.
  const stored = chrome.storage.local.set({ pendingPublicServerUrl: serverUrl });
  const allowed = chrome.permissions.request({ origins: [`${serverUrl}/*`] });
  void (async () => {
    await stored;
    if (await allowed) {
      await openForm(false);
      await chrome.runtime.sendMessage({ type: 'connect-public-server' });
    } else {
      await chrome.storage.local.remove(['pendingPublicServerUrl']);
    }
  })();
}
