import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { afterEach, test } from 'node:test';

import { SignInNeededError, normalizeServerUrl, sendToServer, signIn } from '../public_server.js';

const SERVER = 'https://mcp.example.com';
const REDIRECT = 'https://extension-id.chromiumapp.org/';
const realFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = realFetch;
});

/**
 * Replaces fetch. `answers` maps "METHOD url" to a function that returns
 * [status, JSON body]. Returns the list of requests.
 */
function simulateServer(answers) {
  const requests = [];
  globalThis.fetch = async (url, options = {}) => {
    const method = options.method ?? 'GET';
    const request = { method, url, headers: options.headers ?? {}, body: options.body };
    requests.push(request);
    const answer = answers[`${method} ${url}`];
    assert.ok(answer, `Unexpected request: ${method} ${url}`);
    const [status, body] = answer(request);
    return new Response(body === undefined ? null : JSON.stringify(body), { status });
  };
  return requests;
}

const SIGN_IN_ANSWERS = {
  [`GET ${SERVER}/.well-known/oauth-protected-resource/mcp`]: () => [
    200,
    { resource: `${SERVER}/mcp`, authorization_servers: ['https://login.example.com/'] },
  ],
  'GET https://login.example.com/.well-known/oauth-authorization-server': () => [
    200,
    {
      registration_endpoint: 'https://login.example.com/register',
      authorization_endpoint: 'https://login.example.com/authorize',
      token_endpoint: 'https://login.example.com/token',
    },
  ],
  'POST https://login.example.com/register': () => [201, { client_id: 'client-1' }],
  'POST https://login.example.com/token': () => [
    200,
    { access_token: 'access-1', refresh_token: 'refresh-1', expires_in: 3600 },
  ],
};

function connection(changes = {}) {
  return {
    serverUrl: SERVER,
    resource: `${SERVER}/mcp`,
    clientId: 'client-1',
    tokenEndpoint: 'https://login.example.com/token',
    accessToken: 'access-1',
    refreshToken: 'refresh-1',
    expiresAt: Date.now() + 3600_000,
    ...changes,
  };
}

test('normalizeServerUrl accepts an address with and without https', () => {
  assert.equal(normalizeServerUrl(' mcp.example.com '), SERVER);
  assert.equal(normalizeServerUrl('https://mcp.example.com/mcp'), SERVER);
  assert.equal(normalizeServerUrl('http://localhost:8000'), 'http://localhost:8000');
  assert.throws(() => normalizeServerUrl('http://mcp.example.com'), /https/);
  assert.throws(() => normalizeServerUrl(''), /not an address/);
});

test('signIn runs OAuth with PKCE and returns a connection', async () => {
  const requests = simulateServer(SIGN_IN_ANSWERS);
  let challenge;

  const result = await signIn({
    serverUrl: SERVER,
    redirectUrl: REDIRECT,
    openSignInPage: async (href) => {
      const { origin, pathname, searchParams } = new URL(href);
      assert.equal(origin + pathname, 'https://login.example.com/authorize');
      assert.equal(searchParams.get('client_id'), 'client-1');
      assert.equal(searchParams.get('redirect_uri'), REDIRECT);
      assert.equal(searchParams.get('code_challenge_method'), 'S256');
      assert.equal(searchParams.get('resource'), `${SERVER}/mcp`);
      challenge = searchParams.get('code_challenge');
      return `${REDIRECT}?code=code-1&state=${searchParams.get('state')}`;
    },
  });

  const tokenRequest = Object.fromEntries(requests.at(-1).body);
  assert.equal(tokenRequest.code, 'code-1');
  assert.equal(createHash('sha256').update(tokenRequest.code_verifier).digest('base64url'), challenge);
  assert.equal(result.accessToken, 'access-1');
  assert.equal(result.refreshToken, 'refresh-1');
  assert.equal(result.serverUrl, SERVER);
  assert.ok(result.expiresAt > Date.now());
});

test('signIn fails when the app user refuses or the answer is foreign', async () => {
  simulateServer(SIGN_IN_ANSWERS);
  const start = (openSignInPage) => signIn({ serverUrl: SERVER, redirectUrl: REDIRECT, openSignInPage });

  await assert.rejects(
    start(async (href) => {
      const state = new URL(href).searchParams.get('state');
      return `${REDIRECT}?error=access_denied&state=${state}`;
    }),
    /access_denied/,
  );
  await assert.rejects(
    start(async () => `${REDIRECT}?code=stolen&state=other`),
    /does not belong to this sign-in/,
  );
});

test('signIn explains that the address is not an Ankify server', async () => {
  simulateServer({ [`GET ${SERVER}/.well-known/oauth-protected-resource/mcp`]: () => [404] });

  await assert.rejects(signIn({ serverUrl: SERVER, redirectUrl: REDIRECT }), /not an Ankify server/);
});

test('sendToServer sends the JSON with the access token', async () => {
  const requests = simulateServer({ [`PUT ${SERVER}/x`]: () => [204] });

  await sendToServer(connection(), '/x', { method: 'PUT', json: { a: 'ä' } }, async () => assert.fail());

  assert.equal(requests.length, 1);
  assert.equal(requests[0].headers.Authorization, 'Bearer access-1');
  assert.equal(requests[0].body, '{"a":"ä"}');
});

for (const [name, expired] of [
  ['an expired token', true],
  ['a token that the server refuses', false],
]) {
  test(`sendToServer replaces ${name}`, async () => {
    const requests = simulateServer({
      [`PUT ${SERVER}/x`]: ({ headers }) => [headers.Authorization === 'Bearer access-2' ? 204 : 401],
      'POST https://login.example.com/token': () => [
        200,
        { access_token: 'access-2', refresh_token: 'refresh-2', expires_in: 3600 },
      ],
    });
    const saved = [];

    await sendToServer(
      connection(expired ? { expiresAt: Date.now() - 1 } : {}),
      '/x',
      { method: 'PUT', json: {} },
      async (newConnection) => saved.push(newConnection),
    );

    const tokenRequest = requests.find(({ url }) => url.endsWith('/token'));
    assert.equal(tokenRequest.body.get('refresh_token'), 'refresh-1');
    assert.equal(saved.length, 1);
    assert.equal(saved[0].accessToken, 'access-2');
    assert.equal(saved[0].refreshToken, 'refresh-2');
  });
}

test('sendToServer asks for a new sign-in when the refresh token does not work', async () => {
  simulateServer({
    [`PUT ${SERVER}/x`]: () => [401],
    'POST https://login.example.com/token': () => [400, { error: 'invalid_grant' }],
  });

  await assert.rejects(
    sendToServer(connection(), '/x', { method: 'PUT', json: {} }, async () => {}),
    SignInNeededError,
  );
});

test('sendToServer reports the error text of the server', async () => {
  simulateServer({ [`PUT ${SERVER}/x`]: () => [400, 'This is not the right format.'] });

  await assert.rejects(
    sendToServer(connection(), '/x', { method: 'PUT', json: {} }, async () => {}),
    /not the right format/,
  );
});
