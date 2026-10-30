# Ankify Sync for Google Translate

A Chrome extension that copies the phrases you saved in Google Translate (the
"Saved" list, marked with a star) to a JSON file on your disk. The Ankify MCP
server reads that file through the `get_new_Google_Translate_saved_phrases` tool.

This is an unofficial integration. Google offers no API for the Saved list. The
extension reads the same page you see at https://translate.google.com/saved and
can stop working when Google changes that page.

## How it works

1. Every 15 minutes, and once when Chrome starts, the extension fetches
   `https://translate.google.com/saved` with the Google login of the current
   Chrome profile. No cookie leaves Chrome.
2. It finds the saved list inside the page data. The list is found by the shape
   of its rows, not by any name Google assigns, because those names change.
3. If the list changed since the last run, it writes the whole list to
   `~/Downloads/ankify/saved-<install id>.json`. The install id is a random id
   created on the first run. The previous file is replaced. Chrome shows its
   download bubble for the write, then the entry is removed from the download
   list. A run without changes writes nothing, so nothing is shown.
4. The Ankify MCP server reads every `saved-*.json` in that folder.

The extension needs no setup beyond installing it. It never writes to Google.

## Install

1. Open `chrome://extensions` in Chrome.
2. Turn on "Developer mode" (top right).
3. Click "Load unpacked" and select this `chrome-extension` folder.
4. Make sure this Chrome profile is signed in to Google. Open
   https://translate.google.com/saved once to check.

The first run happens right after the install. Click the extension icon to sync
at any time. A click always rewrites the file, also when nothing changed.

Hover over the extension icon to see the last result: the number of saved
phrases, the account, and the time of the last run. A red `!` badge means the
last run failed. The hover text shows the reason. Typical reasons: the Chrome
profile is signed out of Google, or Google changed the page.

### Several Google accounts

Install the extension in every Chrome profile whose Google account you use for
saving phrases. Each profile writes its own file into the same folder. The MCP
server merges them, and a phrase saved in two accounts becomes one card.

Two accounts signed in to the same Chrome profile are not supported. The
extension reads the default account of the profile.

### Chrome settings that matter

- The file goes to the Chrome download location. The default is `~/Downloads`.
  If you changed it, the file goes below that folder instead, and the MCP server
  will not find it.
- Chrome's "Ask where to save each file before downloading" setting must be off.
  Otherwise Chrome opens a file dialog on every write.
- Chrome shows a short warning about developer-mode extensions at startup. That
  is expected for an unpacked extension.

## Files

- `manifest.json` - permissions: `alarms`, `downloads`, `storage`, and access to
  `https://translate.google.com/*`.
- `background.js` - the service worker: timer, fetch, change detection, file writing.
- `saved_page_parser.js` - pure functions that turn the page HTML into the
  snapshot. No Chrome APIs, so it is testable with Node.js.
- `tests/saved_page_parser.test.js` - tests for the parser.

Run the tests with:

```bash
node --test chrome-extension/tests/saved_page_parser.test.js
```

## Snapshot file format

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

If you remove and reinstall the extension, it gets a new install id and writes a
new file. The old file stays in `~/Downloads/ankify` with its last content and
the MCP server keeps reading it. Delete it by hand. The same applies to a Chrome
profile you stopped using.
