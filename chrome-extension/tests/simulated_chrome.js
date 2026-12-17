// A small simulation of the Chrome functions that background.js uses.

function event() {
  const listeners = [];
  return {
    addListener: (listener) => listeners.push(listener),
    removeListener: (listener) => listeners.splice(listeners.indexOf(listener), 1),
    emit: (...values) => listeners.forEach((listener) => listener(...values)),
  };
}

/**
 * @param {(request: {url: string}) => Promise<string>} openSignInPage
 */
export function createSimulatedChrome(openSignInPage) {
  const stored = {};
  const onChanged = event();
  const files = {};
  const onMessage = event();

  const chrome = {
    storage: {
      onChanged,
      local: {
        get: async (keys) =>
          structuredClone(Object.fromEntries(keys.filter((key) => key in stored).map((key) => [key, stored[key]]))),
        set: async (values) => {
          Object.assign(stored, structuredClone(values));
          const changes = Object.entries(values).map(([key, newValue]) => [key, { newValue }]);
          onChanged.emit(Object.fromEntries(changes), 'local');
        },
        remove: async (keys) => {
          for (const key of keys) {
            delete stored[key];
          }
          onChanged.emit(Object.fromEntries(keys.map((key) => [key, {}])), 'local');
        },
      },
    },
    runtime: { onInstalled: event(), onStartup: event(), onMessage },
    alarms: { onAlarm: event(), get: async () => ({}), create: async () => {} },
    contextMenus: { onClicked: event(), removeAll: async () => {}, create: () => {} },
    permissions: { onAdded: event() },
    action: { setBadgeBackgroundColor: async () => {}, setBadgeText: async () => {} },
    identity: {
      getRedirectURL: () => 'https://extension-id.chromiumapp.org/',
      launchWebAuthFlow: openSignInPage,
    },
    downloads: {
      onChanged: event(),
      download: async ({ url, filename }) => {
        const base64 = url.slice(url.indexOf(',') + 1);
        files[filename] = JSON.parse(Buffer.from(base64, 'base64').toString('utf8'));
        return 1;
      },
      search: async () => [{ state: 'complete' }],
      erase: async () => {},
    },
  };

  return {
    chrome,
    stored,
    /** The files in the download folder: name -> content. */
    files,
    /** Sends a message like the popup does and waits for the answer. */
    sendMessage: (message) => new Promise((resolve) => onMessage.emit(message, {}, resolve)),
  };
}
