// Pure functions that turn the HTML of https://translate.google.com/saved
// into a snapshot of the saved phrases. No Chrome APIs here, so this file
// can be tested with Node.js (see tests/saved_page_parser.test.js).

export const SNAPSHOT_SCHEMA_VERSION = 1;

// Google embeds the page data as a series of
// AF_initDataCallback({key: 'ds:N', hash: '...', data: <JSON>, sideChannel: {}});
// calls. The keys ('ds:1' and so on) are assigned by the build and can change,
// so the saved list is found by the shape of its rows, not by its key.
const INIT_DATA_BLOCK =
  /AF_initDataCallback\(\{key: '(ds:\d+)'(?:, hash: '[^']*')?, data:([\s\S]*?), sideChannel: \{[^}]*\}\}\);/g;

// Google language codes: "en", "ru", "zh-CN", "pt-PT", "mni-Mtei".
const LANGUAGE_CODE = /^[a-z]{2,3}(-[A-Za-z]{2,4})?$/;

// The signed-in account email as the page's global data carries it.
// This key is also build-assigned, so it is only the first attempt.
const ACCOUNT_EMAIL_ENTRY = /"oPEP7c":"([^"]+)"/;

const EMAIL_LIKE = /[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}/g;

// Strings like "icon@2x.png" match the email pattern. These endings are files, not emails.
const FILE_ENDINGS = /\.(?:js|css|png|jpg|jpeg|gif|svg|webp|woff|woff2|ttf|json|html|ico)$/i;

/**
 * Returns every AF_initDataCallback block whose data parses as JSON.
 * @param {string} html
 * @returns {{key: string, data: unknown}[]}
 */
export function findInitDataBlocks(html) {
  const blocks = [];
  for (const match of html.matchAll(INIT_DATA_BLOCK)) {
    try {
      blocks.push({ key: match[1], data: JSON.parse(match[2]) });
    } catch {
      // Not JSON. Not the block we look for.
    }
  }
  return blocks;
}

/**
 * A saved row as Google sends it:
 * [id, source language code, target language code, source text, target text,
 *  saved-at time in microseconds, null, [flags]]
 * @param {unknown} row
 */
export function isSavedRow(row) {
  return (
    Array.isArray(row) &&
    row.length >= 6 &&
    typeof row[0] === 'string' &&
    typeof row[1] === 'string' &&
    LANGUAGE_CODE.test(row[1]) &&
    typeof row[2] === 'string' &&
    LANGUAGE_CODE.test(row[2]) &&
    typeof row[3] === 'string' &&
    typeof row[4] === 'string' &&
    typeof row[5] === 'number'
  );
}

/**
 * Returns the rows when the data of a block has the form of the saved list.
 * Returns null for every other block.
 * A saved list with phrases is [[row, row, ...]].
 * Google sends an empty saved list as [] (seen on the real page on 2026-12-03).
 * [[]] also counts as an empty saved list.
 * @param {unknown} data
 * @returns {unknown[][] | null}
 */
function savedListRows(data) {
  if (!Array.isArray(data)) {
    return null;
  }
  if (data.length === 0) {
    return [];
  }
  if (Array.isArray(data[0]) && data[0].every(isSavedRow)) {
    return data[0];
  }
  return null;
}

/**
 * Finds the saved list in the page and returns its raw rows.
 * Throws when the page has no such list or when several blocks could be it.
 * @param {string} html
 * @returns {unknown[][]}
 */
export function extractSavedRows(html) {
  const blocks = findInitDataBlocks(html);
  if (blocks.length === 0) {
    throw new Error(
      'The page has no data blocks. Google did not return the Saved page. Are you signed in to Google in this Chrome profile?',
    );
  }

  const candidates = blocks
    .map((block) => ({ key: block.key, rows: savedListRows(block.data) }))
    .filter((candidate) => candidate.rows !== null);
  const nonEmpty = candidates.filter((candidate) => candidate.rows.length > 0);

  if (nonEmpty.length === 1) {
    return nonEmpty[0].rows;
  }
  if (nonEmpty.length > 1) {
    const keys = nonEmpty.map((candidate) => candidate.key).join(', ');
    throw new Error(`Several data blocks look like the saved list: ${keys}`);
  }
  // Every candidate is an empty list.
  if (candidates.length === 1) {
    return [];
  }
  if (candidates.length === 0) {
    throw new Error(
      'No data block looks like the saved list. The page layout may have changed.',
    );
  }
  const historicalKey = candidates.find((candidate) => candidate.key === 'ds:1');
  if (historicalKey) {
    return [];
  }
  const keys = candidates.map((candidate) => candidate.key).join(', ');
  throw new Error(`Several empty data blocks could be the saved list: ${keys}`);
}

/**
 * Converts a microsecond timestamp to an ISO 8601 string.
 * @param {number} microseconds
 */
export function microsecondsToIso(microseconds) {
  return new Date(Math.floor(microseconds / 1000)).toISOString();
}

/**
 * Converts a raw Google row into the snapshot row format.
 * @param {unknown[]} row
 */
export function toSnapshotRow(row) {
  return {
    id: row[0],
    source_language: row[1],
    target_language: row[2],
    source_text: row[3],
    target_text: row[4],
    saved_at: microsecondsToIso(row[5]),
  };
}

/**
 * Best-effort account email. Returns null when it cannot be found with confidence.
 * @param {string} html
 * @returns {string | null}
 */
export function extractAccountEmail(html) {
  const entry = html.match(ACCOUNT_EMAIL_ENTRY);
  if (entry) {
    return entry[1];
  }
  const emails = new Set();
  for (const match of html.matchAll(EMAIL_LIKE)) {
    if (!FILE_ENDINGS.test(match[0])) {
      emails.add(match[0]);
    }
  }
  if (emails.size === 1) {
    return [...emails][0];
  }
  return null;
}

/**
 * Builds the snapshot object that is written to ~/Downloads/ankify/google-translate-<id>.json.
 * @param {string} html
 * @param {Date} now
 */
export function buildSnapshot(html, now = new Date()) {
  const rows = extractSavedRows(html).map(toSnapshotRow);
  const account = extractAccountEmail(html);
  // A signed-out page also has an empty list. Without a signed-in account an
  // empty list is not trusted, so the previous snapshot file stays untouched.
  if (rows.length === 0 && account === null) {
    throw new Error(
      'The page shows no saved phrases and no signed-in account. Sign in to Google in this Chrome profile.',
    );
  }
  return {
    schema: SNAPSHOT_SCHEMA_VERSION,
    account,
    fetched_at: now.toISOString(),
    row_count: rows.length,
    rows,
  };
}
