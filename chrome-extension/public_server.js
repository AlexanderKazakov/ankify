// The sign-in on a public Ankify server and the requests to it. No Chrome APIs here,
// so this file can be tested with Node.js (see tests/public_server.test.js).
//
// The sign-in follows OAuth 2.1 with PKCE, in the same way as the Claude apps do it.
//
// A connection: { serverUrl, resource, clientId, tokenEndpoint, accessToken,
// refreshToken, expiresAt }. `expiresAt` is in milliseconds. The caller stores it.

const CLIENT_NAME = 'Ankify Sync (Chrome extension)';
// A token that ends in less than a minute is replaced before the next request.
const EXPIRY_MARGIN_MS = 60_000;

/** The public server does not accept the stored sign-in anymore. */
export class SignInNeededError extends Error {}

/**
 * The address without a path, for example "https://mcp.example.com".
 * "https://" can be left out. Only localhost may use "http://".
 * @param {string} value
 */
export function normalizeServerUrl(value) {
  const trimmed = value.trim();
  let url;
  try {
    url = new URL(/^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`);
  } catch {
    throw new Error('This is not an address');
  }
  if (url.protocol !== 'https:' && url.hostname !== 'localhost') {
    throw new Error('The address must start with https://');
  }
  return url.origin;
}

/**
 * Signs in and returns a new connection.
 * @param {object} options
 * @param {string} options.serverUrl From normalizeServerUrl.
 * @param {string} options.redirectUrl Where the sign-in page sends the browser at the end.
 * @param {(url: string) => Promise<string>} options.openSignInPage Shows the page and
 *   returns the address that the browser was sent to at the end.
 */
export async function signIn({ serverUrl, redirectUrl, openSignInPage }) {
  const resourceMetadata = await getJson(`${serverUrl}/.well-known/oauth-protected-resource/mcp`);
  const signInServer = resourceMetadata.authorization_servers[0].replace(/\/$/, '');
  const metadata = await getJson(`${signInServer}/.well-known/oauth-authorization-server`);

  const registration = await getJson(metadata.registration_endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      client_name: CLIENT_NAME,
      redirect_uris: [redirectUrl],
      grant_types: ['authorization_code', 'refresh_token'],
      response_types: ['code'],
      token_endpoint_auth_method: 'none',
    }),
  });

  const codeVerifier = randomText();
  const state = randomText();
  const signInPage = new URL(metadata.authorization_endpoint);
  signInPage.search = new URLSearchParams({
    response_type: 'code',
    client_id: registration.client_id,
    redirect_uri: redirectUrl,
    state,
    code_challenge: await sha256Base64Url(codeVerifier),
    code_challenge_method: 'S256',
    resource: resourceMetadata.resource,
  }).toString();

  const answer = new URL(await openSignInPage(signInPage.href)).searchParams;
  if (answer.get('state') !== state) {
    throw new Error('The answer of the sign-in page does not belong to this sign-in');
  }
  if (!answer.get('code')) {
    throw new Error(answer.get('error_description') ?? answer.get('error') ?? 'The sign-in failed');
  }

  const connection = {
    serverUrl,
    resource: resourceMetadata.resource,
    clientId: registration.client_id,
    tokenEndpoint: metadata.token_endpoint,
  };
  return requestTokens(connection, {
    grant_type: 'authorization_code',
    code: answer.get('code'),
    redirect_uri: redirectUrl,
    code_verifier: codeVerifier,
  });
}

/**
 * Sends one request with the access token. Gets a new access token when it is needed.
 * Run only one request at a time: each refresh token works one time.
 * @param {object} connection
 * @param {string} path
 * @param {{method: string, json?: object}} request
 * @param {(connection: object) => Promise<void>} saveConnection Called with new tokens.
 */
export async function sendToServer(connection, path, { method, json }, saveConnection) {
  let current = connection;
  const refresh = async () => {
    current = await requestTokens(current, {
      grant_type: 'refresh_token',
      refresh_token: current.refreshToken,
    });
    await saveConnection(current);
  };
  const send = () =>
    fetch(`${current.serverUrl}${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${current.accessToken}`,
        ...(json === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      body: json === undefined ? undefined : JSON.stringify(json),
    });

  const isNew = current.expiresAt - Date.now() > EXPIRY_MARGIN_MS;
  if (!isNew) {
    await refresh();
  }
  let response = await send();
  if (response.status === 401 && isNew) {
    await refresh();
    response = await send();
  }
  if (response.status === 401) {
    throw new SignInNeededError('The server does not accept this account or the sign-in has ended.');
  }
  if (!response.ok) {
    throw new Error(`The server answered: ${(await response.text()) || `HTTP ${response.status}`}`);
  }
}

/**
 * Returns the connection with new tokens.
 * @param {object} connection
 * @param {Record<string, string>} parameters
 */
async function requestTokens(connection, parameters) {
  const response = await fetch(connection.tokenEndpoint, {
    method: 'POST',
    body: new URLSearchParams({
      ...parameters,
      client_id: connection.clientId,
      resource: connection.resource,
    }),
  });
  if (response.status === 400 || response.status === 401) {
    throw new SignInNeededError('The sign-in has ended.');
  }
  if (!response.ok) {
    throw new Error(`The sign-in server answered HTTP ${response.status}`);
  }
  const tokens = await response.json();
  return {
    ...connection,
    accessToken: tokens.access_token,
    // Some servers keep the refresh token and do not send it again.
    refreshToken: tokens.refresh_token ?? connection.refreshToken,
    expiresAt: Date.now() + (tokens.expires_in ?? 3600) * 1000,
  };
}

async function getJson(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    throw new Error(`${new URL(url).host} is not an Ankify server (HTTP ${response.status})`);
  }
  return response.json();
}

function randomText() {
  return base64Url(crypto.getRandomValues(new Uint8Array(32)));
}

/**
 * @param {string} text
 */
async function sha256Base64Url(text) {
  return base64Url(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))));
}

/**
 * @param {Uint8Array} bytes
 */
function base64Url(bytes) {
  return btoa(String.fromCharCode(...bytes))
    .replaceAll('+', '-')
    .replaceAll('/', '_')
    .replaceAll('=', '');
}
