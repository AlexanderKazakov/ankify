# Ankify Sync

A Chrome extension that collects input for the Ankify MCP server. It writes the
input to JSON files on your disk for the local server, or sends it to a public
Ankify server. It collects two things:

- **Your own texts.** Paste or type any text into the extension popup, or select
  text on a web page and choose "Add to Ankify" in the right-click menu. A word,
  a phrase, a sentence or a paragraph, in any language, without translation.
- **Google Translate saved phrases.** The phrases you saved in Google Translate
  (the "Saved" list, marked with a star).

The Ankify MCP server reads both through the `get_new_input_from_Chrome_extension`
tool.

The Google Translate part is an unofficial integration. Google offers no API for
the Saved list. The extension reads the same page you see at
https://translate.google.com/saved and can stop working when Google changes that
page.

## The popup

Click the extension icon to open the popup.

- The text box at the top has focus. Paste or type, then press Enter. Shift+Enter
  adds a line break inside the text. One Enter is one entry.
- Below the box is the list of your texts, newest first. Click a text to edit it
  in place: Enter saves, Esc cancels. The × on the right deletes a text. An Undo
  link stays for five seconds.
- A text that is already in the list is not added twice. The existing row is
  scrolled into view and highlighted instead.
- The footer shows the Google Translate status: the number of saved phrases and
  the time of the last sync. "Sync now" reads the Saved list again and rewrites
  its file. Opening the popup also runs a sync.

To add text without opening the popup, select it on any web page, right-click
and choose "Add to Ankify". The icon shows "+1" for a moment, or "+0" when the
text was already in the list. The right-click menu is meant for a word, a phrase
or a sentence. For a text with several paragraphs, paste it into the popup.

## Public server

By default the extension writes files for the local server. To use a public Ankify
server instead, click "Use a public server" in the popup, enter its address and sign
in. Chrome asks you to allow the access to this address.

While the extension is connected, it sends its input to the public server and writes no
files. Each upload replaces the earlier one from the same browser. A text that you delete
in the popup also disappears from the server.

"Disconnect" deletes everything that this browser sent to the server. Then the extension
writes files for the local server again. The public server does not know what the local
server returned before, and the other way round. So after a change the AI client can get
old items as new ones.

The server keeps the input of at most 10 browsers per account. The next one replaces the
browser that sent nothing for the longest time.

## How the files are written

Everything goes to the folder `ankify` in the Chrome download folder, normally
`~/Downloads/ankify`. Chrome creates it. `<install id>` is a random id created
on the first run.

**`text-input-<install id>.json`** holds every text you added in this Chrome
profile and did not delete. The popup stores the texts in the extension's own
storage at once. The background worker writes the file 1.5 seconds after the
last change, so several quick changes lead to one write. On Chrome start and
every 15 minutes the worker checks that the file matches the storage.

**`google-translate-<install id>.json`** holds the whole Saved list of one Google
account. Every 15 minutes, once when Chrome starts, and when the popup opens, the
extension fetches `https://translate.google.com/saved` with the Google login of
the current Chrome profile. No cookie leaves Chrome. The saved list is found by
the shape of its rows, not by any name Google assigns, because those names
change. If the list changed since the last run, the file is replaced. "Sync now"
in the popup always replaces it.

Each write shows Chrome's download bubble for a moment, then the entry is
removed from the download list.

For the local server the extension needs no setup beyond installing it. It never writes
to Google.

## Install

1. Open `chrome://extensions` in Chrome.
2. Turn on "Developer mode" (top right).
3. Click "Load unpacked" and select this `chrome-extension` folder.
4. For Google Translate, make sure this Chrome profile is signed in to Google.
   Open https://translate.google.com/saved once to check.

The first Google Translate sync happens right after the install. Click the
extension icon to open the popup and add texts. A red `!` badge on the icon
means the last Google Translate sync failed. The footer of the popup shows the
reason. Typical reasons: the Chrome profile is signed out of Google, or Google
changed the page.

### Several Chrome profiles

Each Chrome profile has its own copy of the extension with its own install id,
so each profile writes its own two files into the same folder. The MCP server
merges them. A phrase saved in two Google accounts, or a text added in two
profiles, becomes one card.

The popup shows only the texts added in its own profile.

Two Google accounts signed in to the same Chrome profile are not supported. The
extension reads the default account of the profile.

### Chrome settings that matter

- The files go to the Chrome download location. The default is the Downloads folder
  of your system. If you changed it in Chrome, the MCP server reads the new location
  from the Chrome settings.
- Chrome's "Ask where to save each file before downloading" setting must be off.
  Otherwise Chrome opens a file dialog on every write.
- Chrome shows a short warning about developer-mode extensions at startup. That
  is expected for an unpacked extension.

## Files

- `manifest.json` - permissions: `alarms`, `contextMenus`, `downloads`, `identity`,
  `storage`, and access to `https://translate.google.com/*`. The access to the address
  of a public server is optional. Chrome asks for it when you connect.
- `background.js` - the service worker: timer, Google Translate fetch, change
  detection, right-click menu, file writing, connection with a public server.
- `popup.html`, `popup.css`, `popup.js` - the popup.
- `public_server_panel.js` - the part of the popup for the public server.
- `public_server.js` - the sign-in on a public server and the requests to it. It
  follows OAuth 2.1 with PKCE. No Chrome APIs.
- `text_input_store.js` - pure functions for the text list and its file format.
  No Chrome APIs, so it is testable with Node.js.
- `saved_page_parser.js` - pure functions that turn the Saved page HTML into the
  snapshot. No Chrome APIs.
- `tests/` - tests for the modules without Chrome APIs, and for `background.js` with
  simulated Chrome functions.

Run the tests with:

```bash
node --test chrome-extension/tests/*.test.js
```

## File formats

`text-input-<install id>.json`:

```json
{
 "schema": 1,
 "written_at": "2026-10-31T10:00:00.000Z",
 "text_count": 1,
 "texts": [
  {
   "text": "sich etwas zu Herzen nehmen",
   "added_at": "2026-10-31T09:58:12.000Z",
   "edited_at": null
  }
 ]
}
```

`google-translate-<install id>.json`:

```json
{
 "schema": 1,
 "account": "person@example.com",
 "fetched_at": "2026-10-06T10:00:00.000Z",
 "row_count": 1,
 "rows": [
  {
   "id": "CF_RkBFXOqg",
   "source_language": "en",
   "target_language": "ru",
   "source_text": "Don't let it bother you!",
   "target_text": "Не берите это в голову!",
   "saved_at": "2026-10-04T12:38:06.795Z"
  }
 ]
}
```

`account` is best effort and may be `null`. Language codes are the codes Google
uses. The MCP server maps them to language names.

## Removing old files

If you remove and reinstall the extension, it gets a new install id and writes
new files. The old files stay in `~/Downloads/ankify` with their last content
and the MCP server keeps reading them. Delete them by hand. The same applies to
a Chrome profile you stopped using. Deleting a file does not make its items new
again: the server remembers what it returned from each file.

Versions before 0.2.0 wrote the Google Translate file as
`saved-<install id>.json`. The server no longer reads that name. Delete the old
file by hand.
