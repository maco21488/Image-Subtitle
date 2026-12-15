// Interface language of the web UI: Vietnamese is the source text, English the translation.
// The page keeps being written in Vietnamese by index.html and app.js; this file translates what shows up in the DOM
// (static text, status messages, native messages), so no call site needs to know about the language.
(function () {
  'use strict';

  const STORAGE_KEY = 'mangaReader.language';
  const LANGUAGES = { vi: 'Tiếng Việt', en: 'English' };

  // Texts with {0}, {1}... are templates: the numbers stand for the values the app inserted.
  const EN = {
    // index.html
    'Thư viện': 'Library',
    'Mở dự án': 'Open project',
    'Mở file nén': 'Open archive',
    'Tải JSON': 'Load JSON',
    'Ảnh': 'Image',
    'Văn bản': 'Text',
    'Dịch 1': 'Translation 1',
    'Dịch 2': 'Translation 2',
    'Chỉnh sửa': 'Edit',
    'Tìm/Thay': 'Find/Replace',
    'Lưu': 'Save',
    'Vừa chiều ngang': 'Fit width',
    'Nhập font của bạn': 'Import your fonts',
    'Giảm cỡ chữ': 'Decrease font size',
    'Tăng cỡ chữ': 'Increase font size',
    'Cuộn dọc liên tục': 'Continuous vertical scroll',
    'Từng trang, đọc từ trái sang phải': 'One page at a time, left to right',
    'Từng trang, đọc từ phải sang trái': 'One page at a time, right to left',
    '🔓 Xoay tự do': '🔓 Free rotation',
    '🔒 Đã khoá xoay': '🔒 Rotation locked',
    '‹ Trang trước': '‹ Previous page',
    'Trang trước ›': 'Previous page ›',
    'Trang sau ›': 'Next page ›',
    '‹ Trang sau': '‹ Next page',
    'Sẵn sàng': 'Ready',
    'Quay lại Home': 'Back to Home',
    '+ Thư mục': '+ Folder',
    'Quét lại các thư mục đã thêm': 'Rescan the folders you added',
    '⟳ Quét lại': '⟳ Rescan',
    'Mở thư mục ảnh': 'Open image folder',
    'Nhập font': 'Import fonts',
    'Tìm bản mới trên GitHub': 'Look for a new version on GitHub',
    'Kiểm tra cập nhật': 'Check for updates',
    'Quay lại truyện': 'Back to the comic',
    'Xem tất cả ›': 'See all ›',
    'Tìm theo tên truyện...': 'Search by title...',
    'Chọn truyện': 'Choose a comic',
    'File nén': 'Archive',
    'Đọc thư mục': 'Read folder',
    'Huỷ': 'Cancel',
    'Mở': 'Open',
    'Sửa khối văn bản': 'Edit text block',
    'Đóng': 'Close',
    'Cỡ chữ': 'Font size',
    'Màu chữ': 'Text color',
    'Viền': 'Outline',
    'Luôn hiện': 'Always show',
    'Chỉ ngoài mask': 'Outside the mask only',
    'Chỉ trong mask': 'Inside the mask only',
    'Độ dày viền': 'Outline width',
    'Giảm độ dày viền': 'Decrease outline width',
    'Tăng độ dày viền': 'Increase outline width',
    'Đậm': 'Bold',
    'Nghiêng': 'Italic',
    'Gạch chân': 'Underline',
    'Chữ dọc': 'Vertical text',
    'Căn ngang': 'Horizontal align',
    'Trái': 'Left',
    'Giữa': 'Center',
    'Phải': 'Right',
    'Đều hai bên': 'Justify',
    'Căn dọc': 'Vertical align',
    'Trên': 'Top',
    'Dưới': 'Bottom',
    'Xoá khối': 'Delete block',
    'Lưu thay đổi': 'Save changes',
    'Tìm & thay thế': 'Find & replace',
    'Tìm': 'Find',
    'Thay bằng': 'Replace with',
    'Chưa thực hiện.': 'Nothing done yet.',
    'Áp dụng': 'Apply',
    // app.js
    'Chưa mở': 'Not opened',
    'Thư mục đã chọn': 'Selected folder',
    'Chưa có dữ liệu': 'No data',
    'Chưa đọc': 'Unread',
    'vừa xong': 'just now',
    '{0} phút trước': '{0} min ago',
    '{0} giờ trước': '{0} h ago',
    '{0} ngày trước': '{0} d ago',
    'Trang {0} / {1} ({2}%)': 'Page {0} / {1} ({2}%)',
    'Xoá?': 'Delete?',
    'Đang sửa': 'Editing',
    'gốc': 'original',
    'dịch 1': 'translation 1',
    'dịch 2': 'translation 2',
    'văn bản gốc': 'original text',
    'bản dịch 1': 'translation 1',
    'bản dịch 2': 'translation 2',
    'tăng': 'increased',
    'giảm': 'decreased',
    'Cỡ chữ ({0})': 'Font size ({0})',
    'Đã {0} cỡ chữ {1} của toàn bộ khối.': 'The {1} font size of every block was {0}.',
    'Đã nạp font từ file "{0}".': 'Loaded the font from "{0}".',
    'Không tìm thấy ảnh trong truyện.': 'No images found in the comic.',
    'Đã mở {0} với {1} trang.': 'Opened {0} with {1} pages.',
    'Đã mở {0} ({1} trang), không có JSON. Bấm "Tải JSON" để chọn bản dịch.': 'Opened {0} ({1} pages) without JSON. Tap "Load JSON" to choose a translation.',
    'Không thể đọc dữ liệu truyện hoặc JSON.': 'Could not read the comic or its JSON.',
    'Đang dùng bản mới nhất ({0}).': 'You are using the latest version ({0}).',
    'Bản {0} chưa có file APK.': 'Version {0} has no APK file yet.',
    'Cài {0}': 'Install {0}',
    'Có bản {0} (đang dùng {1}). Bấm "Cài {0}" để tải và cài đặt.': 'Version {0} is available (you have {1}). Tap "Install {0}" to download and install it.',
    'Đang tải bản cập nhật... {0}%': 'Downloading the update... {0}%',
    'Đã tải xong. Làm theo hướng dẫn của Android để cài đặt.': 'Download finished. Follow the Android prompts to install.',
    'Chỉ cập nhật được trong ứng dụng Android.': 'Updating only works in the Android app.',
    'Đang tải bản cập nhật...': 'Downloading the update...',
    'Đang kiểm tra cập nhật...': 'Checking for updates...',
    '{0} không khớp với trang nào trong truyện.': '{0} does not match any page of the comic.',
    'Đã tải {0}: khớp {1}/{2} trang.': 'Loaded {0}: matched {1}/{2} pages.',
    'File JSON không hợp lệ.': 'Invalid JSON file.',
    'Đã nạp lớp inpaint cho {0} trang.': 'Loaded the inpaint layer for {0} pages.',
    'File .mgt không có lớp inpaint khớp với các trang đang mở.': 'The .mgt file has no inpaint layer matching the open pages.',
    'Không đọc được lớp inpaint.': 'Could not read the inpaint layer.',
    'Chưa có file nào được chọn': 'No file selected',
    'Không tìm thấy file .mgt hoặc JSON trong thư mục.': 'No .mgt or JSON file found in the folder.',
    'Không đọc được {0}.': 'Could not read {0}.',
    'Lỗi khi đọc file dự án.': 'Error while reading the project file.',
    'Đã lưu khối {0} trên trang {1}.': 'Saved block {0} on page {1}.',
    'Đã xoá khối trên trang {0}.': 'Deleted the block on page {0}.',
    'Nhập từ khóa cần tìm.': 'Enter the text to find.',
    'Đã thay {0} khối.': 'Replaced {0} blocks.',
    'Thay thế xong: {0} khối.': 'Replace done: {0} blocks.',
    'Chưa có dự án để lưu.': 'There is no project to save.',
    'Lưu thất bại: không ghi được {0}.': 'Save failed: could not write {0}.',
    'Đã lưu {0} trong thư mục dự án.': 'Saved {0} in the project folder.',
    'Đã lưu vào {0} (giữ nguyên lớp inpaint).': 'Saved to {0} (inpaint layers kept).',
    'Đã xuất {0}.': 'Exported {0}.',
    'Chưa có dự án để chỉnh cỡ chữ.': 'There is no project to resize text in.',
    'Chuyển sang chế độ văn bản hoặc bản dịch để chỉnh cỡ chữ.': 'Switch to text or translation mode to change the font size.',
    'Chưa có trang nào để canh vừa.': 'There are no pages to fit.',
    'Đã canh vừa chiều ngang.': 'Fitted to the width.',
    'Chỉ nhập được font trong ứng dụng Android.': 'Fonts can only be imported in the Android app.',
    'Chọn thư mục chứa file nén để mở truyện.': 'Choose the folder that holds the archives to open a comic.',
    'Đang mở {0}...': 'Opening {0}...',
    'Mở truyện trước khi tải JSON.': 'Open a comic before loading JSON.',
    'Không tìm thấy cầu nối AndroidBridge.': 'AndroidBridge was not found.',
    'Chế độ chỉnh sửa: nhấn giữ một khối văn bản để sửa.': 'Edit mode: press and hold a text block to edit it.',
    'Chế độ đọc: nhấn giữ không mở hộp thoại sửa.': 'Reading mode: pressing and holding does not open the editor.',
    'Đã khoá xoay màn hình.': 'Screen rotation locked.',
    'Đã mở khoá xoay màn hình.': 'Screen rotation unlocked.',
    'Không tìm thấy cầu nối AndroidBridge, không thể khoá xoay.': 'AndroidBridge was not found, so rotation cannot be locked.',
    'Chưa đọc truyện nào.': 'No comic read yet.',
    'Thư viện trống. Bấm "+ Thư mục" để thêm cả thư mục truyện, hoặc "Mở file nén".': 'The library is empty. Tap "+ Folder" to add a whole folder of comics, or "Open archive".',
    'Không có truyện nào khớp.': 'No comic matches.',
    'Chưa có truyện nào.': 'No comics yet.',
    'Chỉ mở được file nén trong ứng dụng Android.': 'Archives can only be opened in the Android app.',
    'Chỉ thêm được thư mục trong ứng dụng Android.': 'Folders can only be added in the Android app.',
    'Chỉ quét được trong ứng dụng Android.': 'Scanning only works in the Android app.',
    'Sẵn sàng. Mở thư mục manga để bắt đầu.': 'Ready. Open a manga folder to start.',
    // MainActivity.kt and AppUpdate.kt (shown through setStatus)
    'Không còn truy cập được {0}. Hãy mở lại bằng "Mở file nén".': 'Access to {0} was lost. Open it again with "Open archive".',
    'Chưa có thư mục nào trong thư viện. Bấm "+ Thư mục" để thêm.': 'There is no folder in the library yet. Tap "+ Folder" to add one.',
    'Không kiểm tra được cập nhật.': 'Could not check for updates.',
    'Hãy cho phép MangaReader cài ứng dụng, quay lại rồi bấm Cập nhật lần nữa.': 'Allow MangaReader to install apps, come back and tap Update again.',
    'Cập nhật thất bại.': 'The update failed.',
    'Chỉ hỗ trợ CBZ, CBR, ZIP và RAR.': 'Only CBZ, CBR, ZIP and RAR are supported.',
    'Không đọc được file JSON.': 'Could not read the JSON file.',
    'Đã nhập {0} font. Dự án chỉ lưu tên font, không chứa file font.': 'Imported {0} fonts. The project only stores font names, not the font files.',
    'Không nhập được: {0}. Chỉ nhận file TTF, OTF, WOFF.': 'Could not import: {0}. Only TTF, OTF and WOFF files are accepted.',
    'Đã nhập {0} font; bỏ qua {1}.': 'Imported {0} fonts; skipped {1}.',
    'Không đọc được file .mgt.': 'Could not read the .mgt file.',
    'Đang quét thư viện, vui lòng đợi...': 'Scanning the library, please wait...',
    'Đang quét thư mục...': 'Scanning the folder...',
    'Đã quét xong: tìm thấy {0} truyện, thêm mới {1}.': 'Scan finished: found {0} comics, {1} new.',
    'Không quét hết được thư mục: {0}': 'Could not scan the whole folder: {0}',
    'Không đọc được file nén': 'Could not read the archive',
    'Không thể mở truyện: {0}': 'Could not open the comic: {0}',
    'Chưa có bản phát hành nào trên GitHub.': 'There is no release on GitHub yet.',
    'GitHub trả về lỗi {0}.': 'GitHub returned error {0}.',
    'Không kết nối được tới GitHub. Hãy kiểm tra mạng.': 'Could not reach GitHub. Check your network.',
    'Địa chỉ tải về không đáng tin cậy.': 'The download address is not trusted.',
    'Tải bản cập nhật thất bại ({0}).': 'Downloading the update failed ({0}).',
    'File tải về bị thiếu dữ liệu. Hãy thử lại.': 'The downloaded file is incomplete. Try again.',
    'Không lưu được file cập nhật.': 'Could not save the update file.',
    'Tải bản cập nhật thất bại. Hãy kiểm tra mạng rồi thử lại.': 'Downloading the update failed. Check your network and try again.',
  };

  let language = 'vi';
  try { language = localStorage.getItem(STORAGE_KEY) === 'en' ? 'en' : 'vi'; } catch (error) { /* storage unavailable: Vietnamese */ }

  const exact = new Map(Object.entries(EN));
  const templates = [];
  const escapeRegExp = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  exact.forEach((shown, source) => {
    if (!/\{\d+\}/.test(source)) return;
    let pattern = '';
    let last = 0;
    const order = [];
    source.replace(/\{(\d+)\}/g, (match, index, offset) => {
      pattern += escapeRegExp(source.slice(last, offset)) + '([\\s\\S]+?)';
      order.push(Number(index));
      last = offset + match.length;
      return match;
    });
    pattern += escapeRegExp(source.slice(last));
    templates.push({ regex: new RegExp('^' + pattern + '$'), order, shown });
  });

  function translate(text, depth = 0) {
    if (language === 'vi' || !text) return text;
    const direct = exact.get(text);
    if (direct !== undefined) return direct;
    if (depth > 1) return text;
    for (const template of templates) {
      const match = template.regex.exec(text);
      if (!match) continue;
      const values = {};
      template.order.forEach((index, position) => {
        if (!(index in values)) values[index] = translate(match[position + 1], depth + 1);
      });
      return template.shown.replace(/\{(\d+)\}/g, (placeholder, index) => (index in values ? values[index] : placeholder));
    }
    return text;
  }

  // The meta line of a library row joins several texts with " · ".
  function translateLine(text) {
    const whole = translate(text);
    if (whole !== text || !text.includes(' · ')) return whole;
    return text.split(' · ').map((part) => translate(part)).join(' · ');
  }

  const ATTRIBUTES = ['title', 'placeholder', 'aria-label'];
  const SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'CANVAS']);

  function translateTextNode(node) {
    const value = node.nodeValue;
    if (!value || !value.trim()) return;
    const core = value.trim();
    const shown = translateLine(core);
    if (shown !== core) node.nodeValue = value.replace(core, () => shown);
  }

  function translateAttributes(element) {
    ATTRIBUTES.forEach((name) => {
      const value = element.getAttribute && element.getAttribute(name);
      if (!value) return;
      const shown = translate(value);
      if (shown !== value) element.setAttribute(name, shown);
    });
  }

  function translateTree(root) {
    if (root.nodeType === Node.TEXT_NODE) { translateTextNode(root); return; }
    if (root.nodeType !== Node.ELEMENT_NODE || SKIP.has(root.tagName)) return;
    translateAttributes(root);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode: (node) => (node.nodeType === Node.ELEMENT_NODE && SKIP.has(node.tagName) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    let node = walker.nextNode();
    while (node) {
      if (node.nodeType === Node.TEXT_NODE) translateTextNode(node); else translateAttributes(node);
      node = walker.nextNode();
    }
  }

  function setLanguage(code) {
    try { localStorage.setItem(STORAGE_KEY, code === 'en' ? 'en' : 'vi'); } catch (error) { /* ignored */ }
    location.reload();
  }

  function start() {
    document.documentElement.lang = language;
    // Lets the native side (toasts) use the same language.
    if (window.AndroidBridge && window.AndroidBridge.setLanguage) window.AndroidBridge.setLanguage(language);
    const button = document.getElementById('libraryLanguageBtn');
    if (button) {
      button.textContent = language === 'en' ? 'Language: English' : 'Ngôn ngữ: Tiếng Việt';
      button.addEventListener('click', () => setLanguage(language === 'en' ? 'vi' : 'en'));
    }
    if (language === 'vi') return;
    translateTree(document.body);
    new MutationObserver((records) => {
      records.forEach((record) => {
        if (record.type === 'characterData') translateTextNode(record.target);
        else if (record.type === 'attributes') translateAttributes(record.target);
        else record.addedNodes.forEach((node) => translateTree(node));
      });
    }).observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRIBUTES });
  }

  if (typeof module !== 'undefined' && module.exports) {
    // For the node tests: translate as if the page was set to `code`.
    module.exports = {
      EN,
      translateAs(code, text) {
        const saved = language;
        language = code;
        try { return translateLine(text); } finally { language = saved; }
      },
    };
  }
  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    window.I18N = { language, languages: LANGUAGES, t: translate, setLanguage };
    window.t = translate;
    start();
  }
}());
