import assert from 'node:assert/strict';
import { after, beforeEach, test } from 'node:test';

import { createSimulatedChrome } from './simulated_chrome.js';

const SERVER = 'https://mcp.example.com';
const SAVED_PAGE = `
<script>window.WIZ_global_data = {"oPEP7c":"person@example.com"};</script>
<script>AF_initDataCallback({key: 'ds:1', hash: '9', data:[[["id-1","en","ru","excess","избыток",1791117421219284,null,[1]]]], sideChannel: {}});</script>`;

const realFetch = globalThis.fetch;
after(() => {
  globalThis.fetch = realFetch;
});

let copies = 0;
/** The state of the simulated public server. */
let server;
let simulated;

function simulateNetwork() {
  server = { uploads: {}, requests: [], acceptsAccount: true, isReachable: true, refreshes: 0 };
  globalThis.fetch = async (url, options = {}) => {
    const { origin, pathname } = new URL(url);
    if (origin === 'https://translate.google.com') {
      return new Response(SAVED_PAGE);
    }
    assert.equal(origin, SERVER);
    if (!server.isReachable) {
      throw new TypeError('Failed to fetch');
    }
    const method = options.method ?? 'GET';
    server.requests.push(`${method} ${pathname}`);
    if (pathname === '/.well-known/oauth-protected-resource/mcp') {
      return Response.json({ resource: `${SERVER}/mcp`, authorization_servers: [`${SERVER}/`] });
    }
    if (pathname === '/.well-known/oauth-authorization-server') {
      return Response.json({
        registration_endpoint: `${SERVER}/register`,
        authorization_endpoint: `${SERVER}/authorize`,
        token_endpoint: `${SERVER}/token`,
      });
    }
    if (pathname === '/register') {
      return Response.json({ client_id: 'client-1' });
    }
    if (pathname === '/token') {
      if (options.body.get('grant_type') === 'refresh_token') {
        // Each refresh token works one time.
        if (options.body.get('refresh_token') !== `refresh-${server.refreshes}`) {
          return Response.json({ error: 'invalid_grant' }, { status: 400 });
        }
        server.refreshes += 1;
      }
      return Response.json({
        access_token: `access-${server.refreshes}`,
        refresh_token: `refresh-${server.refreshes}`,
        expires_in: 3600,
      });
    }
    if (!server.acceptsAccount || options.headers.Authorization !== `Bearer access-${server.refreshes}`) {
      return new Response('Sign in first', { status: 401 });
    }
    const [, , installId, kind] = pathname.split('/');
    assert.equal(installId, simulated.stored.installId);
    if (method === 'DELETE') {
      server.uploads = {};
    } else {
      server.uploads[kind] = JSON.parse(options.body);
    }
    return new Response(null, { status: 204 });
  };
}

beforeEach(async () => {
  simulated = createSimulatedChrome(async ({ url }) => {
    const { searchParams } = new URL(url);
    return `${searchParams.get('redirect_uri')}?code=code-1&state=${searchParams.get('state')}`;
  });
  simulateNetwork();
  globalThis.chrome = simulated.chrome;
  // A new copy of the service worker for each test.
  copies += 1;
  await import(`../background.js?copy=${copies}`);
  await chrome.storage.local.set({
    textInput: [{ text: 'Schadenfreude', added_at: '2026-12-17T10:00:00.000Z', edited_at: null }],
  });
});

async function connect() {
  await chrome.storage.local.set({ pendingPublicServerUrl: SERVER });
  await simulated.sendMessage({ type: 'connect-public-server' });
}

function fileNames() {
  return Object.keys(simulated.files)
    .map((name) => name.replace(simulated.stored.installId, '<id>'))
    .sort();
}

function clearFiles() {
  for (const name of Object.keys(simulated.files)) {
    delete simulated.files[name];
  }
}

test('without a connection the extension writes files', async () => {
  await simulated.sendMessage({ type: 'sync-google-translate', force: true });

  assert.deepEqual(fileNames(), ['ankify/google-translate-<id>.json']);
  assert.deepEqual(server.requests, []);
});

test('a connected extension uploads both lists and writes no files', async () => {
  await connect();

  assert.equal(simulated.stored.publicServerError, null);
  assert.equal(simulated.stored.publicServerBusy, false);
  assert.equal(simulated.stored.publicServer.serverUrl, SERVER);
  assert.equal(server.uploads['text-input'].texts[0].text, 'Schadenfreude');
  assert.equal(server.uploads['google-translate'].rows[0].source_text, 'excess');
  assert.deepEqual(fileNames(), []);
});

test('a server that refuses the account does not get connected', async () => {
  server.acceptsAccount = false;
  await connect();

  assert.match(simulated.stored.publicServerError, /does not accept this account/);
  assert.equal(simulated.stored.publicServer, undefined);
  assert.deepEqual(fileNames(), ['ankify/google-translate-<id>.json', 'ankify/text-input-<id>.json']);
});

test('the popup message and the permission listener start only one sign-in', async () => {
  await chrome.storage.local.set({ pendingPublicServerUrl: SERVER });
  chrome.permissions.onAdded.emit({});
  await simulated.sendMessage({ type: 'connect-public-server' });
  while (simulated.stored.publicServerBusy || !simulated.stored.publicServer) {
    await new Promise((resolve) => setTimeout(resolve, 5));
  }

  assert.equal(server.requests.filter((request) => request === 'POST /register').length, 1);
});

test('uploads at the same time use each refresh token one time', async () => {
  await connect();
  await chrome.storage.local.set({
    publicServer: { ...simulated.stored.publicServer, expiresAt: 0 },
  });

  await Promise.all([
    simulated.sendMessage({ type: 'sync-google-translate', force: true }),
    simulated.sendMessage({ type: 'sync-google-translate', force: true }),
  ]);

  assert.equal(simulated.stored.lastError, null);
  assert.equal(server.refreshes, 1);
  assert.equal(simulated.stored.publicServer.refreshToken, 'refresh-1');
});

test('disconnect deletes the uploaded input and goes back to files', async () => {
  await connect();
  await simulated.sendMessage({ type: 'disconnect-public-server' });

  assert.deepEqual(server.uploads, {});
  assert.equal(simulated.stored.publicServer, undefined);
  assert.deepEqual(fileNames(), ['ankify/google-translate-<id>.json', 'ankify/text-input-<id>.json']);
});

test('disconnect without internet keeps the connection', async () => {
  await connect();
  clearFiles();
  server.isReachable = false;
  await simulated.sendMessage({ type: 'disconnect-public-server' });

  assert.match(simulated.stored.publicServerError, /Failed to fetch/);
  assert.equal(simulated.stored.publicServer.serverUrl, SERVER);
  assert.deepEqual(fileNames(), []);
});

test('when the sign-in ends, the popup gets an error and a new sign-in continues', async () => {
  await connect();
  server.acceptsAccount = false;
  await simulated.sendMessage({ type: 'sync-google-translate', force: true });

  assert.match(simulated.stored.publicServerError, /sign-in has ended/);
  assert.equal(simulated.stored.publicServer.serverUrl, SERVER);
  assert.deepEqual(fileNames(), []);

  server.acceptsAccount = true;
  await connect();

  assert.equal(simulated.stored.publicServerError, null);
  assert.equal(simulated.stored.lastError, null);
});
