// Run with: node --test chrome-extension/tests/text_input_store.test.js
import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  TEXT_INPUT_SCHEMA_VERSION,
  addText,
  buildTextInputFile,
  deleteText,
  editText,
  findText,
  formatRelativeTime,
  normalizeText,
  restoreText,
  sanitizeRows,
} from '../text_input_store.js';

const NOW = new Date('2026-10-31T10:00:00.000Z');

const CAT = { text: 'кошка', added_at: '2026-10-30T09:00:00.000Z', edited_at: null };
const BOTHER = { text: "Don't let it bother you!", added_at: '2026-10-29T09:00:00.000Z', edited_at: null };
const ROWS = [CAT, BOTHER];

test('normalizeText trims the ends and keeps line breaks inside', () => {
  assert.equal(normalizeText('  a\nb  \n'), 'a\nb');
  assert.equal(normalizeText(null), '');
  assert.equal(normalizeText(undefined), '');
});

test('sanitizeRows keeps valid rows only and fills edited_at', () => {
  assert.deepEqual(sanitizeRows(undefined), []);
  assert.deepEqual(sanitizeRows('nonsense'), []);
  assert.deepEqual(
    sanitizeRows([
      CAT,
      { text: '  ', added_at: '2026-10-30T09:00:00.000Z' },
      { text: 'no time' },
      { text: 'ok', added_at: '2026-10-30T09:00:00.000Z', edited_at: 5 },
      null,
    ]),
    [CAT, { text: 'ok', added_at: '2026-10-30T09:00:00.000Z', edited_at: null }],
  );
});

test('addText puts the trimmed text on top with the time', () => {
  const result = addText(ROWS, '  sich etwas zu Herzen nehmen \n', NOW);

  assert.equal(result.added, true);
  assert.equal(result.index, 0);
  assert.deepEqual(result.rows[0], {
    text: 'sich etwas zu Herzen nehmen',
    added_at: '2026-10-31T10:00:00.000Z',
    edited_at: null,
  });
  assert.deepEqual(result.rows.slice(1), ROWS);
  assert.deepEqual(ROWS, [CAT, BOTHER], 'the input is not changed');
});

test('addText ignores an empty text', () => {
  const result = addText(ROWS, ' \n\t ', NOW);

  assert.deepEqual(result, { rows: ROWS, index: -1, added: false });
});

test('addText does not add a text that is already in the list and points at it', () => {
  const result = addText(ROWS, "  Don't let it bother you!  ", NOW);

  assert.deepEqual(result, { rows: ROWS, index: 1, added: false });
});

test('findText compares the trimmed text', () => {
  assert.equal(findText(ROWS, ' кошка '), 0);
  assert.equal(findText(ROWS, 'dog'), -1);
});

test('editText replaces the text and records the edit time', () => {
  const rows = editText(ROWS, 1, " Don't let it bother you. ", NOW);

  assert.deepEqual(rows[1], {
    text: "Don't let it bother you.",
    added_at: BOTHER.added_at,
    edited_at: '2026-10-31T10:00:00.000Z',
  });
  assert.equal(rows[0], CAT);
  assert.equal(ROWS[1], BOTHER, 'the input is not changed');
});

test('editText leaves the rows as they are for an empty text, the same text or a wrong index', () => {
  assert.equal(editText(ROWS, 1, '   ', NOW), ROWS);
  assert.equal(editText(ROWS, 1, BOTHER.text, NOW), ROWS);
  assert.equal(editText(ROWS, 7, 'x', NOW), ROWS);
});

test('deleteText and restoreText are inverse operations', () => {
  const without = deleteText(ROWS, 0);
  assert.deepEqual(without, [BOTHER]);

  assert.deepEqual(restoreText(without, 0, CAT), ROWS);
  assert.deepEqual(restoreText(without, 9, CAT), [BOTHER, CAT], 'a position past the end appends');
});

test('buildTextInputFile produces the file format the MCP server reads', () => {
  const file = buildTextInputFile(
    [{ ...CAT, edited_at: '2026-10-30T10:00:00.000Z' }, BOTHER],
    NOW,
  );

  assert.deepEqual(file, {
    schema: TEXT_INPUT_SCHEMA_VERSION,
    written_at: '2026-10-31T10:00:00.000Z',
    text_count: 2,
    texts: [
      { text: 'кошка', added_at: '2026-10-30T09:00:00.000Z', edited_at: '2026-10-30T10:00:00.000Z' },
      { text: "Don't let it bother you!", added_at: '2026-10-29T09:00:00.000Z', edited_at: null },
    ],
  });
  assert.equal(TEXT_INPUT_SCHEMA_VERSION, 1);
});

test('formatRelativeTime uses short units and then a date', () => {
  const at = (iso) => formatRelativeTime(iso, NOW, 'en-US');

  assert.equal(at('2026-10-31T09:59:30.000Z'), 'now');
  assert.equal(at('2026-10-31T09:55:00.000Z'), '5 min');
  assert.equal(at('2026-10-31T07:00:00.000Z'), '3 h');
  assert.equal(at('2026-10-29T10:00:00.000Z'), '2 d');
  assert.equal(at('2026-10-12T10:00:00.000Z'), 'Oct 12');
  assert.equal(at('2025-10-12T10:00:00.000Z'), 'Oct 12, 2025');
  assert.equal(at('2026-11-01T10:00:00.000Z'), 'now', 'a time in the future counts as now');
  assert.equal(at('garbage'), '');
});
