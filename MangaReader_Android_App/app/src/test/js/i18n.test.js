const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { EN, translateAs } = require('../../main/assets/i18n.js');

const assets = path.join(__dirname, '../../main/assets');
const english = (text) => translateAs('en', text);

test('Vietnamese is left as it is', () => {
  assert.equal(translateAs('vi', 'Chưa có truyện nào.'), 'Chưa có truyện nào.');
});

test('known texts are translated and unknown ones pass through', () => {
  assert.equal(english('Thư viện'), 'Library');
  assert.equal(english('Đã xuất ra file nào đó'), 'Đã xuất ra file nào đó');
  assert.equal(english(''), '');
});

test('messages with inserted values are matched as templates', () => {
  assert.equal(english('Đã mở Truyện A với 12 trang.'), 'Opened Truyện A with 12 pages.');
  assert.equal(english('Đã tải bản.json: khớp 3/10 trang.'), 'Loaded bản.json: matched 3/10 pages.');
  assert.equal(english('5 phút trước'), '5 min ago');
  assert.equal(english('Trang 3 / 20 (15%)'), 'Page 3 / 20 (15%)');
});

test('a value that is itself a known text is translated inside the template', () => {
  assert.equal(english('Cỡ chữ (dịch 1)'), 'Font size (translation 1)');
  assert.equal(english('Đã tăng cỡ chữ bản dịch 2 của toàn bộ khối.'), 'The translation 2 font size of every block was increased.');
});

test('a value used twice in a template is filled in both places', () => {
  assert.equal(
    english('Có bản v0.4.0 (đang dùng 0.3.0). Bấm "Cài v0.4.0" để tải và cài đặt.'),
    'Version v0.4.0 is available (you have 0.3.0). Tap "Install v0.4.0" to download and install it.',
  );
});

test('the meta line of a library row is translated part by part', () => {
  assert.equal(english('12 MB · Chưa đọc'), '12 MB · Unread');
});

test('every template keeps the same values as its Vietnamese source', () => {
  const fields = (text) => (text.match(/\{\d+\}/g) || []).sort().join(',');
  for (const [source, shown] of Object.entries(EN)) assert.equal(fields(shown), fields(source), source);
});

test('the texts of index.html and the status messages of app.js are all translated', () => {
  const vietnamese = /[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]/i;
  const html = fs.readFileSync(path.join(assets, 'index.html'), 'utf8');
  const missing = [];
  for (const match of html.matchAll(/>([^<>]+)</g)) {
    const text = match[1].trim();
    if (text && vietnamese.test(text) && !(text in EN)) missing.push(text);
  }
  for (const match of html.matchAll(/(?:title|placeholder|aria-label)="([^"]+)"/g)) {
    if (vietnamese.test(match[1]) && !(match[1] in EN)) missing.push(match[1]);
  }
  const js = fs.readFileSync(path.join(assets, 'app.js'), 'utf8');
  for (const match of js.matchAll(/setStatus\(\s*(['"])((?:(?!\1).)*)\1\s*\)/g)) {
    if (vietnamese.test(match[2]) && !(match[2] in EN)) missing.push(match[2]);
  }
  // 'Ngôn ngữ: Tiếng Việt' is written by i18n.js itself
  assert.deepEqual(missing.filter((text) => text !== 'Ngôn ngữ: Tiếng Việt'), []);
});
