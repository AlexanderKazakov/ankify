// Run with: node --test chrome-extension/tests/saved_page_parser.test.js
import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  buildSnapshot,
  extractAccountEmail,
  extractSavedRows,
  findInitDataBlocks,
  isSavedRow,
  microsecondsToIso,
} from '../saved_page_parser.js';

// Shapes copied from the real page on 2026-10-06: language list blocks,
// a settings block, the language pair block, and the saved list.
const OTHER_BLOCKS = `
<script nonce="x">AF_initDataCallback({key: 'ds:3', hash: '1', data:[[["af",200],["am",200],["en",200]]], sideChannel: {}});</script>
<script nonce="x">AF_initDataCallback({key: 'ds:8', hash: '2', data:[null,[["af",["af-ZA",0]],["en",["en-US",1]]]], sideChannel: {}});</script>
<script nonce="x">AF_initDataCallback({key: 'ds:0', hash: '3', data:[null,null,null,null,1,4,null,null,1,null,null,null,null,null,null,[],1], sideChannel: {}});</script>
<script nonce="x">AF_initDataCallback({key: 'ds:7', hash: '4', data:[["auto","ab","ace"],["en","ru"]], sideChannel: {}});</script>
<script nonce="x">AF_initDataCallback({key: 'ds:4', hash: '5', data:["en","ru"], sideChannel: {}});</script>
<script nonce="x">AF_initDataCallback({key: 'ds:2', hash: '6', data:[[["auto","Detect language"],["ab","Abkhaz"]],null], sideChannel: {}});</script>
<script nonce="x">AF_initDataCallback({key: 'ds:5', hash: '8', data:[["en","ru","es"],["ru","en","es"]], sideChannel: {}});</script>
<script nonce="x">AF_initDataCallback({key: 'ds:6', hash: '7', data:[["en","ru"],["ru","en"]], sideChannel: {}});</script>
`;

const SAVED_BLOCK = `
<script nonce="x">AF_initDataCallback({key: 'ds:1', hash: '9', data:[[["CF_RkBFXOqg","en","ru","Don't let it bother you!","Не берите это в голову!",1791117486795874,null,[1]],["aw2EPE0DLA0","en","ru","excess","избыток",1791117421219284,null,[1]],["I2iAF2mVuzQ","ru","en","кошка","cat",1791240601882368,null,[1]]]], sideChannel: {}});</script>
`;

// The empty saved list as the real page sent it on 2026-12-03.
const EMPTY_SAVED_BLOCK = `
<script nonce="x">AF_initDataCallback({key: 'ds:1', hash: '9', data:[], sideChannel: {}});</script>
`;

const GLOBAL_DATA = `
<script nonce="x">window.WIZ_global_data = {"SNlM0e":"token","oPEP7c":"person@example.com","W3Yyqf":"1"};</script>
`;

const PAGE = `<!doctype html><html><head>${GLOBAL_DATA}</head><body>${OTHER_BLOCKS}${SAVED_BLOCK}</body></html>`;

test('findInitDataBlocks parses every block', () => {
  const blocks = findInitDataBlocks(PAGE);
  assert.equal(blocks.length, 9);
  assert.deepEqual(
    blocks.map((block) => block.key).sort(),
    ['ds:0', 'ds:1', 'ds:2', 'ds:3', 'ds:4', 'ds:5', 'ds:6', 'ds:7', 'ds:8'],
  );
});

test('findInitDataBlocks tolerates a missing hash', () => {
  const html = `AF_initDataCallback({key: 'ds:9', data:[[]], sideChannel: {}});`;
  assert.deepEqual(findInitDataBlocks(html), [{ key: 'ds:9', data: [[]] }]);
});

test('isSavedRow accepts the real row shape and rejects the others', () => {
  assert.equal(isSavedRow(['id', 'en', 'ru', 'excess', 'избыток', 1791117421219284, null, [1]]), true);
  assert.equal(isSavedRow(['id', 'zh-CN', 'pt-PT', 'a', 'b', 1, null, [1]]), true);
  assert.equal(isSavedRow(['af', 200]), false);
  assert.equal(isSavedRow(['auto', 'Detect language']), false);
  assert.equal(isSavedRow(['id', 'English', 'ru', 'a', 'b', 1]), false);
  assert.equal(isSavedRow(['id', 'en', 'ru', 'a', 'b', 'not a number']), false);
  assert.equal(isSavedRow('en'), false);
});

test('extractSavedRows finds the saved list by shape, not by key', () => {
  const renamed = PAGE.replaceAll("key: 'ds:1'", "key: 'ds:42'");
  const rows = extractSavedRows(renamed);
  assert.equal(rows.length, 3);
  assert.equal(rows[0][3], "Don't let it bother you!");
  assert.equal(rows[2][1], 'ru');
});

test('extractSavedRows returns an empty list for an empty saved list', () => {
  const page = `<html>${OTHER_BLOCKS}${EMPTY_SAVED_BLOCK}</html>`;
  assert.deepEqual(extractSavedRows(page), []);
});

test('extractSavedRows also accepts [[]] as an empty saved list', () => {
  const page = `<html>${OTHER_BLOCKS}${EMPTY_SAVED_BLOCK.replace('data:[]', 'data:[[]]')}</html>`;
  assert.deepEqual(extractSavedRows(page), []);
});

test('extractSavedRows uses ds:1 only to break a tie between empty candidates', () => {
  const extraEmpty = `AF_initDataCallback({key: 'ds:9', hash: '0', data:[[]], sideChannel: {}});`;
  const page = `<html>${OTHER_BLOCKS}${EMPTY_SAVED_BLOCK}${extraEmpty}</html>`;
  assert.deepEqual(extractSavedRows(page), []);

  const withoutDs1 = page.replaceAll("key: 'ds:1'", "key: 'ds:11'");
  assert.throws(() => extractSavedRows(withoutDs1), /Several empty data blocks/);
});

test('extractSavedRows fails clearly when the list is missing or ambiguous', () => {
  assert.throws(() => extractSavedRows('<html>no data</html>'), /no data blocks/);
  assert.throws(() => extractSavedRows(`<html>${OTHER_BLOCKS}</html>`), /No data block looks like the saved list/);

  const duplicated = `<html>${SAVED_BLOCK}${SAVED_BLOCK.replaceAll("key: 'ds:1'", "key: 'ds:12'")}</html>`;
  assert.throws(() => extractSavedRows(duplicated), /Several data blocks look like the saved list: ds:1, ds:12/);
});

test('microsecondsToIso converts the Google timestamp', () => {
  assert.equal(microsecondsToIso(1791117486795874), '2026-10-04T12:38:06.795Z');
});

test('extractAccountEmail prefers the global data entry', () => {
  assert.equal(extractAccountEmail(PAGE), 'person@example.com');
});

test('extractAccountEmail falls back to the only email-like string', () => {
  const html = `<html><img src="icon@2x.png"><div aria-label="Account: other@example.org"></div></html>`;
  assert.equal(extractAccountEmail(html), 'other@example.org');
});

test('extractAccountEmail returns null when unsure', () => {
  assert.equal(extractAccountEmail('<html>nothing</html>'), null);
  assert.equal(extractAccountEmail('<html>a@example.com b@example.com</html>'), null);
});

test('buildSnapshot produces the file format the MCP server reads', () => {
  const now = new Date('2026-10-06T10:00:00.000Z');
  const snapshot = buildSnapshot(PAGE, now);
  assert.deepEqual(snapshot, {
    schema: 1,
    account: 'person@example.com',
    fetched_at: '2026-10-06T10:00:00.000Z',
    row_count: 3,
    rows: [
      {
        id: 'CF_RkBFXOqg',
        source_language: 'en',
        target_language: 'ru',
        source_text: "Don't let it bother you!",
        target_text: 'Не берите это в голову!',
        saved_at: '2026-10-04T12:38:06.795Z',
      },
      {
        id: 'aw2EPE0DLA0',
        source_language: 'en',
        target_language: 'ru',
        source_text: 'excess',
        target_text: 'избыток',
        saved_at: '2026-10-04T12:37:01.219Z',
      },
      {
        id: 'I2iAF2mVuzQ',
        source_language: 'ru',
        target_language: 'en',
        source_text: 'кошка',
        target_text: 'cat',
        saved_at: '2026-10-05T22:50:01.882Z',
      },
    ],
  });
});

test('buildSnapshot accepts an empty list only from a signed-in page', () => {
  const signedIn = `<html>${GLOBAL_DATA}${OTHER_BLOCKS}${EMPTY_SAVED_BLOCK}</html>`;
  const snapshot = buildSnapshot(signedIn, new Date('2026-10-06T10:00:00.000Z'));
  assert.equal(snapshot.row_count, 0);
  assert.deepEqual(snapshot.rows, []);
  assert.equal(snapshot.account, 'person@example.com');

  const signedOut = `<html>${OTHER_BLOCKS}${EMPTY_SAVED_BLOCK}</html>`;
  assert.throws(() => buildSnapshot(signedOut), /no signed-in account/);
});

test('buildSnapshot keeps rows when only the account is unknown', () => {
  const page = `<html>${OTHER_BLOCKS}${SAVED_BLOCK}</html>`;
  const snapshot = buildSnapshot(page);
  assert.equal(snapshot.row_count, 3);
  assert.equal(snapshot.account, null);
});
