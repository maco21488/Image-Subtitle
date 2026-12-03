# Hướng dẫn push project lên Git

Repo hiện tại: `https://github.com/maco21488/Image-Subtitle`, nhánh `master`, remote tên `origin`.

## 0. Việc cần làm ngay: remote đang chứa token

Lệnh `git remote -v` cho thấy URL của `origin` có **Personal Access Token nằm trực tiếp trong URL** (dạng `https://user:ghp_...@github.com/...`). Token này lưu dạng văn bản thường trong `.git/config` và hiện ra mỗi khi chạy `git remote -v`, nên coi như đã lộ. Hãy xử lý:

1. Thu hồi token cũ: GitHub, Settings, Developer settings, Personal access tokens, chọn token đó, Delete (hoặc Revoke).
2. Đặt lại URL không có token:

   ```powershell
   git remote set-url origin https://github.com/maco21488/Image-Subtitle.git
   ```

3. Đăng nhập một lần bằng Git Credential Manager (đi kèm Git for Windows). Lần `git push` kế tiếp sẽ mở cửa sổ đăng nhập GitHub trên trình duyệt. Hoặc dùng GitHub CLI: `gh auth login`.

Không bao giờ dán token vào URL, file mã nguồn hoặc tin nhắn.

## 1. Quy trình push thường ngày

Chạy tại thư mục gốc project.

```powershell
git status                      # xem file đã sửa và file mới
git add <file hoặc thư mục>     # chọn những gì sẽ commit
git commit -m "Mô tả ngắn thay đổi"
git pull --rebase origin master # lấy thay đổi mới từ GitHub (nếu có) trước khi push
git push origin master
```

Gợi ý:

- Dùng `git add <đường dẫn>` cho từng nhóm file thay vì `git add .`, để không kéo nhầm file tạm. Muốn xem trước: `git diff --stat` (file đã tracked) và `git status --short`.
- File **mới** phải được `git add` thì mới lên repo. Hiện có nhiều module mới chưa tracked (ví dụ `manga_editor/reader_ribbon.py`, `reader_edit_panel.py`, `theme.py`, `icons.py`, `text_fx.py`, `media_import.py` và thư mục `portable/`). Thiếu chúng thì bản clone về sẽ không chạy được.
- Nên chia commit theo chủ đề (ví dụ: "Reader: edit pane", "Editor: underline theo warp", "Build scripts") để dễ xem lại và hoàn tác.
- Commit message ngắn gọn, câu đầu nói rõ thay đổi gì.

### Ví dụ commit lần này

```powershell
git add MangaReader.py manga_editor tests portable
git add build_release.ps1 build_portable_release.ps1 build_reader_release.ps1
git add MangaReader.spec MangaEditor.spec .gitignore
git add BUILD_RELEASE_GUIDE.md GIT_PUSH_GUIDE.md
git status                      # kiểm tra lại danh sách trước khi commit
git commit -m "Reader edit mode, edit pane, build scripts and guides"
git push origin master
```

`git add manga_editor` đã gồm cả file mới trong thư mục đó. Các file `.ico` (`Black maco3.ico`, `Deadmaco2.ico`) cần thiết để build exe, nên cũng nên add. `New Text Document.txt` là file nháp, không cần add.

## 2. Những gì không được push (đã có trong `.gitignore`)

- `build/`, `dist/`, `release/`, `*.zip`, `*.log`, `__pycache__/`, `myenv/`
- Ảnh (`*.png`, `*.jpg`, ...), PDF, video; muốn đưa ảnh minh hoạ vào README thì dùng `git add -f <file>`
- `_context_memory.json`, `.env`, `.env.*`
- Thư mục tham khảo: `comic-text-detector/`, `ComiQ/`, `manga-image-translator/`, `Sample/`, `web_reader/`

Hai file `MangaEditor.spec` và `MangaReader.spec` vốn bị `*.spec` chặn, nay đã được cho phép (`!MangaEditor.spec`, `!MangaReader.spec`) vì chúng là công thức build.

Lưu ý: `comic-text-detector/` bị bỏ qua nhưng `build_portable_release.ps1` copy một phần mã của nó vào bản portable. Ai clone repo muốn build portable cần tự có thư mục này.

## 3. Nhánh và Pull Request (tuỳ chọn)

```powershell
git switch -c ten-nhanh-moi          # tạo và chuyển sang nhánh mới
git push -u origin ten-nhanh-moi     # push nhánh lên GitHub
```

Sau đó mở Pull Request trên GitHub để gộp vào `master`.

## 4. Gắn tag phiên bản và tạo Release

```powershell
git tag v0.2.0
git push origin v0.2.0
```

Rồi tạo Release trên GitHub và đính kèm hai file zip trong `release/`; xem phần 5 của [BUILD_RELEASE_GUIDE.md](BUILD_RELEASE_GUIDE.md). Có `gh` thì có thể làm bằng lệnh:

```powershell
gh release create v0.2.0 release/MangaEditor-portable-v0.2.0.zip release/MangaReader-win64-v0.2.0.zip --title "v0.2.0" --notes-file RELEASE_NOTES_TEMPLATE.md
```

## 5. Lỗi thường gặp

| Tình huống | Cách xử lý |
|---|---|
| `! [rejected] master -> master (fetch first)` | GitHub có commit mới hơn máy bạn. Chạy `git pull --rebase origin master`, giải quyết xung đột nếu có, rồi `git push`. |
| Xung đột khi rebase | Sửa file bị đánh dấu `<<<<<<<`, rồi `git add <file>` và `git rebase --continue`. Muốn huỷ: `git rebase --abort`. |
| `remote: File ... exceeds 100 MB` | Có file quá lớn (thường là zip, model). Bỏ khỏi commit: `git rm --cached <file>`, thêm vào `.gitignore`, `git commit --amend`. Nếu đã commit nhiều lần thì cần dọn lịch sử (hỏi lại trước khi làm). |
| Cảnh báo `LF will be replaced by CRLF` | Bình thường trên Windows. Có thể đặt `git config core.autocrlf true`. |
| Lỡ `git add` nhầm file | `git restore --staged <file>` để bỏ khỏi danh sách commit (file không bị mất). |
| Muốn sửa message commit vừa tạo (chưa push) | `git commit --amend -m "Message mới"`. |
| Đã push token hoặc mật khẩu lên GitHub | Thu hồi token ngay (mục 0). Chỉ xoá khỏi commit là chưa đủ vì lịch sử vẫn còn. |

## 6. Không nên làm

- Không dùng `git push --force` lên `master`, vì nó ghi đè lịch sử trên GitHub.
- Không dùng `git reset --hard` khi còn thay đổi chưa commit, vì sẽ mất chúng.
- Không commit file chứa khoá API hoặc token (Gemini, OpenAI, GitHub, ...). Các khoá này lưu ngoài repo, trong cấu hình ứng dụng.
