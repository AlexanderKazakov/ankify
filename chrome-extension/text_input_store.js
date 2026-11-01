// Pure functions for the texts the app user adds in the popup or through the
// right-click menu. No Chrome APIs here, so this file can be tested with
// Node.js (see tests/text_input_store.test.js).
//
// A row: { text: string, added_at: ISO 8601 string, edited_at: ISO 8601 string | null }
// The rows are kept newest first. A text appears at most once.

export const TEXT_INPUT_SCHEMA_VERSION = 1;

/**
 * Removes white space at both ends. Line breaks inside the text are kept.
 * @param {unknown} text
 */
export function normalizeText(text) {
  return String(text ?? '').trim();
}

/**
 * Drops everything that is not a valid row. Protects the popup from a damaged
 * storage value.
 * @param {unknown} value
 * @returns {{text: string, added_at: string, edited_at: string | null}[]}
 */
export function sanitizeRows(value) {
  if (!Array.isArray(value)) {
    return [];
  }
  const rows = [];
  for (const row of value) {
    if (
      row &&
      typeof row === 'object' &&
      typeof row.text === 'string' &&
      row.text.trim() !== '' &&
      typeof row.added_at === 'string'
    ) {
      rows.push({
        text: row.text,
        added_at: row.added_at,
        edited_at: typeof row.edited_at === 'string' ? row.edited_at : null,
      });
    }
  }
  return rows;
}

/**
 * Position of the row with this text, or -1.
 * @param {ReturnType<typeof sanitizeRows>} rows
 * @param {string} text
 */
export function findText(rows, text) {
  const wanted = normalizeText(text);
  return rows.findIndex((row) => row.text === wanted);
}

/**
 * Adds a text at the top.
 * Returns `added: false` with `index: -1` for an empty text, and `added: false`
 * with the position of the existing row for a text that is already in the list.
 * @param {ReturnType<typeof sanitizeRows>} rows
 * @param {string} text
 * @param {Date} now
 */
export function addText(rows, text, now = new Date()) {
  const normalized = normalizeText(text);
  if (normalized === '') {
    return { rows, index: -1, added: false };
  }
  const existing = findText(rows, normalized);
  if (existing !== -1) {
    return { rows, index: existing, added: false };
  }
  const row = { text: normalized, added_at: now.toISOString(), edited_at: null };
  return { rows: [row, ...rows], index: 0, added: true };
}

/**
 * Replaces the text of the row at `index` and records the edit time.
 * An empty text, an unchanged text or a wrong index leaves the rows as they are.
 * @param {ReturnType<typeof sanitizeRows>} rows
 * @param {number} index
 * @param {string} text
 * @param {Date} now
 */
export function editText(rows, index, text, now = new Date()) {
  const normalized = normalizeText(text);
  const row = rows[index];
  if (!row || normalized === '' || normalized === row.text) {
    return rows;
  }
  const edited = { ...row, text: normalized, edited_at: now.toISOString() };
  return rows.map((other, position) => (position === index ? edited : other));
}

/**
 * @param {ReturnType<typeof sanitizeRows>} rows
 * @param {number} index
 */
export function deleteText(rows, index) {
  return rows.filter((_, position) => position !== index);
}

/**
 * Puts a deleted row back at its old position.
 * @param {ReturnType<typeof sanitizeRows>} rows
 * @param {number} index
 * @param {ReturnType<typeof sanitizeRows>[number]} row
 */
export function restoreText(rows, index, row) {
  const copy = [...rows];
  copy.splice(Math.min(Math.max(index, 0), copy.length), 0, row);
  return copy;
}

/**
 * Builds the object written to ~/Downloads/ankify/text-input-<install id>.json.
 * @param {ReturnType<typeof sanitizeRows>} rows
 * @param {Date} now
 */
export function buildTextInputFile(rows, now = new Date()) {
  return {
    schema: TEXT_INPUT_SCHEMA_VERSION,
    written_at: now.toISOString(),
    text_count: rows.length,
    texts: rows.map((row) => ({
      text: row.text,
      added_at: row.added_at,
      edited_at: row.edited_at,
    })),
  };
}

/**
 * Short relative time for the list: "now", "5 min", "3 h", "2 d", then a date.
 * @param {string} iso
 * @param {Date} now
 * @param {string | undefined} locale Only set in tests. The popup uses the browser locale.
 */
export function formatRelativeTime(iso, now = new Date(), locale = undefined) {
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) {
    return '';
  }
  const seconds = Math.max(0, Math.round((now.getTime() - then.getTime()) / 1000));
  if (seconds < 60) {
    return 'now';
  }
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) {
    return `${minutes} min`;
  }
  const hours = Math.round(minutes / 60);
  if (hours < 24) {
    return `${hours} h`;
  }
  const days = Math.round(hours / 24);
  if (days < 7) {
    return `${days} d`;
  }
  const sameYear = then.getFullYear() === now.getFullYear();
  return then.toLocaleDateString(
    locale,
    sameYear ? { month: 'short', day: 'numeric' } : { month: 'short', day: 'numeric', year: 'numeric' },
  );
}
