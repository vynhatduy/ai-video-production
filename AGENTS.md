# AGENTS.md — AI Video Production

Áp dụng cho mọi agent (Claude Code, Antigravity và agent khác). Đọc thêm `CLAUDE.md` trước khi sửa tệp.
Báo cáo bằng tiếng Việt.

## Luật bắt buộc khi nhiều agent cùng làm (08/12/2026)

Cùng nội dung có ở `CLAUDE.md` mục 7; sửa một nơi thì sửa cả hai.

- **Mỗi agent làm trong một worktree riêng.** Không làm chung thư mục chính khi agent khác đang làm ở đó. Tạo bằng `git worktree add <thư mục> -b <nhánh>`.
- **Cấm:** `git checkout --`, `git reset --hard`, `git clean -f`, `rebase`, force push. Ghi chú cũ trong `TASK.md` bảo «khôi phục bằng `git checkout`» đã hết hiệu lực.
- **Test và lượt chạy mẫu chỉ dùng bản giả hoặc `dry_run`**, không gọi API trả phí. Báo cáo của lượt chạy giả phải ghi rõ **«CHẠY GIẢ – số liệu không thật»**.
- **Test đỏ trước. Không nới test.** Sửa test cũ thì ghi rõ điều kiện kiểm nào bị bỏ, thêm hoặc đổi.
- **Test không được ghi vào tệp có sẵn trong repo.** Ghi vào thư mục tạm.
- **Chạy test:** kiểm máy rảnh trước (không có `pytest`/`unittest` nào khác đang chạy), không chạy song song, không chạy chồng với dự án khác trên cùng máy.
- **Chỉ commit hoặc push khi các test liên quan đã chạy XONG và xanh** (kể cả bước đỏ của TDD: không commit, không push khi còn đỏ).
