---
name: agile-software-delivery
description: Quản lý thay đổi phần mềm qua task, branch, worktree và owner riêng; kiểm soát phạm vi, bàn giao, kiểm chứng và vòng đời tài liệu gọn.
---

# Agile Software Delivery

Skill dùng lại cho nhiều repo. Khi áp dụng, giữ hướng dẫn riêng của repo trong `AGENTS.md`; không sao chép task hoặc registry từ một repo khác. PM/BA/Backend/Frontend/QC là các góc nhìn theo nhu cầu, không phải yêu cầu tạo nhiều file hoặc tự spawn agent.

## Mang sang máy hoặc repo khác

Gói ZIP chỉ chứa thư mục skill này, không có bộ cài. Python 3.9 trở lên và Git là đủ; helper dùng thư viện chuẩn trên Linux/macOS. Windows dùng qua WSL; helper không hỗ trợ Windows native. Không cần pip hoặc PyYAML để dùng helper hay chạy tests.

- Với repo đã có workflow: giải nén/copy thư mục vào `.codex/skills/agile-software-delivery/`, đối chiếu trước khi thay bản tùy chỉnh. Giữ policy, kiến trúc và các hồ sơ task của repo đích.
- Với repo chưa có workflow: khi được yêu cầu áp dụng, đọc trạng thái Git và hướng dẫn hiện có, rồi thiết lập những file dưới đây bằng thao tác chỉnh file thông thường. Không có script tự cài, tự commit hoặc tự push.
- Không copy Git common dir, registry, worktree, log hoặc tài liệu riêng của repo nguồn sang repo khác. Các máy/clone độc lập phải thống nhất owner; khóa local không thay thế điều phối giữa máy.

Repo cần `.codex/workflow-policy.json`; mẫu tối thiểu:

```json
{
  "version": 1,
  "permanent_markdown": [
    "AGENTS.md",
    ".codex/skills/agile-software-delivery/SKILL.md"
  ],
  "architecture_directory": "docs/agile/architecture",
  "task_directory": "docs/agile/tasks",
  "legacy_markdown": []
}
```

Chỉ điền `legacy_markdown` bằng các đường dẫn Markdown đã tồn tại và đã kiểm tra ở repo đích; không mang danh sách từ repo nguồn sang. Thêm tham chiếu tới skill trong `AGENTS.md` mà không ghi đè hướng dẫn cũ. Dùng một `docs/agile/architecture/overview.md` phản ánh kiến trúc thực tế; chỉ tạo hồ sơ trong `docs/agile/tasks/` khi có task. Ignore `.local/worktrees/`, `.local/agent-runs/` và `docs/agile/changes/`. Không tạo backlog/current/branch-register hay ADR trống.

Helper cần policy và overview trước khi chạy. Branch nền phải đã commit các file workflow trước khi dùng `start`. Các ví dụ dùng `main`, ID và file minh họa; luôn thay bằng branch/scope thật của repo đích. CI trong repo nguồn không nằm trong ZIP này; có thể gọi `check --ref HEAD` từ CI sẵn có của repo đích.

## Nguồn sự thật

| Nội dung | Vị trí |
| --- | --- |
| Kiến trúc, quyết định còn hiệu lực | `docs/agile/architecture/overview.md` |
| Yêu cầu, trạng thái, tiêu chí, kiểm chứng của task đang mở | `docs/agile/tasks/<task-id>.md` |
| Chính sách tài liệu version | `.codex/workflow-policy.json` |
| Owner và worktree đang được giữ trong cùng clone | `agent-workflow/registry.json` trong Git common dir |
| Prompt, log, báo cáo trung gian | `.local/agent-runs/<task-id>/<owner>/` hoặc `docs/agile/changes/` (ignored) |

Registry dùng khóa hệ điều hành và ghi thay thế nguyên tử, dùng chung giữa linked worktree. Không copy vào repo. Metadata task được version giúp tiếp tục ở máy khác; registry chỉ khóa trong cùng clone, không phải khóa phân tán. Trên clone khác phải thống nhất owner qua công cụ cộng tác đang dùng trước khi nhận task. Không tự gửi thông báo nếu chưa được yêu cầu.

## Bắt đầu và phân việc

1. Chạy `sync` để đóng các task đã được merge trên web, rồi đọc `git status --short`, `git branch --show-current`, `git worktree list`, task và kiến trúc liên quan. Giữ nguyên thay đổi có sẵn.
2. Chọn ID dễ phân biệt, ví dụ `task-001-timeout`. Scope là file/thư mục tương đối cụ thể, không dùng glob. Ghi outcome, phạm vi không làm, tiêu chí và kiểm chứng trong cùng hồ sơ.
3. Task độc lập dùng branch/worktree mới. `--base` là nền code đã chọn; `--target` là branch nhận tích hợp. Helper lưu target thành ref cố định để tránh nhầm `HEAD`. Khi MR được merge trên web, dùng remote-tracking ref (`origin/<branch>`) làm target để `sync` chỉ cần fetch. Branch task là `<kind>/<id>`; chọn `--kind` (`feature`, `hotfix`, `fix`, `chore`, `spike`) theo quy ước đặt tên nhánh trong `AGENTS.md` của repo.

```bash
python3 .codex/skills/agile-software-delivery/scripts/workflow.py status
python3 .codex/skills/agile-software-delivery/scripts/workflow.py start \
  --id task-001-timeout --owner agent-runtime --kind fix \
  --title "Sửa thời hạn xử lý tác vụ" \
  --base main --target main \
  --scope src/runtime.py --scope tests/test_runtime.py
```

Helper tạo `.local/worktrees/<task-id>` tính từ worktree chính, không chuyển branch nơi đang làm việc. Nhánh nền phải chứa bộ workflow này (commit local là đủ). Chuyển vào worktree được trả về trước khi sửa. Có thể truyền `--repo <worktree>` trước tên lệnh.

Branch/worktree có sẵn dùng `adopt` với các tham số trên trừ `--kind`; `--base` phải là commit nền thực sự để kiểm tra toàn bộ diff. Helper giữ branch và từ chối metadata/owner mâu thuẫn. Không sửa metadata để tự chiếm quyền. Registry mất hoặc worktree bị xóa không có nghĩa ownership tự hết; xác minh trước khi khôi phục.

`--depends-on <id>` có thể lặp; chỉ bắt đầu sau khi dependency đã đóng và base chứa commit của nó. Task chưa đủ điều kiện có thể có hồ sơ `backlog`/`ready` mà chưa cấp worktree. Không coi thiếu file task là bằng chứng đã nghiệm thu.

## Nhiều agent

- Một writer cho mỗi task/worktree; không dùng chung index. Agent chỉ đọc có thể review mà không tạo branch.
- Subtask ghi riêng cần ID, branch, worktree, scope và owner riêng. Mặc định helper chặn scope giao nhau, kể cả file nằm trong thư mục task khác giữ.
- Coordinator chỉ giao việc tách rời; xử lý phụ thuộc và tài liệu chung tuần tự. Nếu cần sửa overview, khai báo file đó trong scope và chờ owner hiện tại hoàn tất/handoff.
- Brief bàn giao nằm trong task: việc còn lại, giới hạn, lệnh kiểm chứng và commit nền. Không tạo handoff.md. Dừng writer cũ trước khi chạy:

```bash
python3 .codex/skills/agile-software-delivery/scripts/workflow.py handoff \
  --id task-001-timeout --from-owner agent-runtime --to-owner agent-runtime-qc
python3 .codex/skills/agile-software-delivery/scripts/workflow.py check \
  --id task-001-timeout --owner agent-runtime-qc
```

Ownership là cơ chế phối hợp, không phải sandbox cho mọi lệnh shell. Mỗi agent chạy check trước khi sửa, stage/commit và bàn giao; helper không hủy tiến trình writer cũ. Khi gặp lock, thử lại sau khi thao tác đang chạy kết thúc.

### Chia sẻ một file

Hai task độc lập có thể cùng sửa một file nếu cả hai khai báo đường dẫn đó trong `--scope` và `--shared-path` khi chạy `start` hoặc `adopt`. Cờ `--shared-path` lặp được và chỉ miễn khóa cho từng cặp scope trùng đúng file. File phải là file thường đã có trong commit nền của từng task. Bỏ mọi scope thư mục bao trùm file đó khỏi khai báo. Các cặp scope giao nhau còn lại vẫn bị chặn. Dùng cùng bản helper ở mọi worktree trong clone.

```bash
python3 .codex/skills/agile-software-delivery/scripts/workflow.py start \
  --id task-001-timeout --owner agent-runtime --title "Sửa thời hạn xử lý" \
  --base main --target main --scope src/runtime.py --shared-path src/runtime.py
python3 .codex/skills/agile-software-delivery/scripts/workflow.py start \
  --id task-002-metrics --owner agent-metrics --title "Bổ sung số liệu xử lý" \
  --base main --target main --scope src/runtime.py --shared-path src/runtime.py
```

Giao việc tuần tự nếu task phụ thuộc vào kết quả của task kia, cùng đổi một đoạn logic hoặc cần đổi tên, xóa hay đổi loại file. Mỗi task chạy `check --id … --owner …` trong worktree của mình. Khi sẵn sàng tích hợp, thực hiện kiểm tra kết quả gộp ở mục **Đóng task**.

## Hồ sơ và kiểm chứng

Frontmatter dùng JSON cho mỗi giá trị trên một dòng: chuỗi trong dấu nháy kép, danh sách trong ngoặc vuông. Giữ các trường `id/title/owner/branch/target/status/scope/depends_on/validation/architecture`. Trường tùy chọn `shared_paths` lưu danh sách file đã khai báo chia sẻ. Hồ sơ và registry cũ thiếu trường này được đọc như danh sách rỗng. Với task `backlog` hoặc `ready`, khai báo trên CLI phải khớp hồ sơ. Trạng thái mở: `backlog → ready → in_progress → review`; `blocked` có lý do và bước tháo gỡ trong phần thân.

Scope trong registry được giữ từ lúc nhận task. Nếu phạm vi mở rộng, coordinator tách task hoặc điều phối lại; không tự sửa metadata scope để tránh kiểm tra. Metadata phải khớp registry khi đóng.

- Tiêu chí ở dạng `- [ ]`; chỉ đánh `- [x]` khi có bằng chứng.
- `validation`: lệnh và kết quả thật, phân biệt PASS/SKIP/NOT RUN. Chọn kiểm tra theo rủi ro; không sinh test chỉ dò câu chữ.
- `architecture`: `updated: <quyết định/contract được cập nhật>` hoặc `unchanged: <lý do>`.
- Kiểm chứng trong phạm vi được giao, không tự mở rộng sang phần cứng hoặc production.

```bash
python3 .codex/skills/agile-software-delivery/scripts/workflow.py check --id <task-id> --owner <owner>
python3 .codex/skills/agile-software-delivery/scripts/workflow.py check --staged
python3 .codex/skills/agile-software-delivery/scripts/workflow.py check --ref HEAD
```

Lần lượt kiểm tra working tree, snapshot đã stage, commit sẽ đưa lên remote. Khi nối helper vào CI, dùng cùng policy trên commit để chặn Markdown mới sai chỗ, task done còn lưu, trùng owner/branch giữa hồ sơ mở và đường dẫn cá nhân trong tài liệu mới. CI chưa đồng nghĩa remote đã bật branch protection. Không dùng ignore để che file đã tracked; phải xóa trong commit dọn dẹp.

## Đóng task

Với các task cùng sửa một file, tích hợp từng task. Sau khi A đã vào branch đích, lấy SHA (mã định danh commit) mới nhất của target và SHA cuối của B. Dùng CI (kiểm chứng tự động) của repo hoặc tạo worktree dùng một lần bằng `git worktree add --detach <trial-dir> <target-oid>`. Trong worktree thử, chạy `git merge --no-ff --no-commit <task-oid>` với SHA của B. Nếu merge sạch, chạy test liên quan trên kết quả gộp và ghi cả hai SHA cùng kết quả. Nếu một trong hai SHA đổi, thử lại trước khi tích hợp B. Khi dùng worktree thử, chạy `git merge --abort` để hủy merge đang thử rồi dùng `git worktree remove <trial-dir>` sau khi thu bằng chứng.

Nếu có conflict (xung đột) hoặc test hành vi thất bại, giữ B mở và giao kết quả cho owner xử lý. Giữ nguyên `base_oid` và scope đã đăng ký. Khi merge target vào branch task, `check` sẽ tính cả thay đổi từ target vì phép so sánh vẫn dựa trên commit nền ban đầu.

1. Đạt tiêu chí, kiểm chứng và chuyển sang `review`. Phần chưa xong giữ thành task mở, không gộp vào kiến trúc rồi coi là hoàn tất.
2. Cập nhật overview bằng contract/giới hạn/quyết định còn hiệu lực; không đổi thì ghi `unchanged: lý do`. Sửa liên kết tới hồ sơ sắp xóa.
3. `prepare-close` kiểm tra scope, metadata, tiêu chí, validation và kiến trúc rồi xóa đúng hồ sơ task. Registry giữ `closing`, chưa giải phóng task.

```bash
python3 .codex/skills/agile-software-delivery/scripts/workflow.py prepare-close --id <task-id> --owner <owner>
# Stage đúng file, commit, push và tạo MR/PR; chỉ tích hợp theo phạm vi được giao.
# Merge tại local, sau khi commit đã nằm trên branch đích:
python3 .codex/skills/agile-software-delivery/scripts/workflow.py close --id <task-id> --owner <owner>
# MR/PR merge trên web: fetch rồi đóng mọi task closing đã vào target (chạy lại an toàn).
python3 .codex/skills/agile-software-delivery/scripts/workflow.py sync [--prune] [--dry-run] [--no-fetch]
```

4. `close` chỉ done khi worktree sạch, HEAD là tổ tiên của target và task vắng trên cả hai ref. Nếu target là remote-tracking ref, fetch trước để dùng bằng chứng mới. Helper không tự push hay merge.
5. Merge trên web không chạy được `close` tại local, nên chạy `sync` ở đầu mỗi phiên làm việc, trước `start`/`adopt` và khi được báo MR đã merge. `sync` fetch trước khi khóa registry, fast-forward branch đích local nếu checkout của nó sạch, rồi áp đúng kiểm tra của `close` cho từng task `closing`. Task chưa đóng được giữ nguyên kèm lý do: chưa push, chờ merge, squash/rebase trên web, target không còn. Có thể chạy từ checkout chưa có policy; mỗi task dùng policy trong worktree của nó.
6. Dọn sau close: `sync --prune` hoặc tự chạy `git worktree remove` rồi `git branch -d`. `--prune` chỉ xóa worktree khi file bị ignore còn lại là build/cache (`node_modules`, `dist`, `target`, ...) và giữ worktree có bằng chứng local. Không force. Lịch sử ở Git/PR, không giữ done/archive/review-rN.

Merge commit hoặc fast-forward giữ ancestry helper kiểm được; với MR của task, chọn merge method "Merge commit" và không bật squash/rebase trên web. Với squash/cherry-pick/rebase, coordinator phải đối chiếu patch, commit đích và validation rồi xử lý ownership rõ ràng; helper giữ task khi chưa chứng minh được ancestry.

## Bảo trì

Giữ file này làm hướng dẫn skill duy nhất; chỉ thêm reference khi có nhu cầu riêng thực sự. Không tái tạo template trống từ scaffold global. `docs/agile/changes/` dành cho bằng chứng local, có thể không hiện trong clone mới cho đến khi cần.

Khi sửa helper, chạy `python3 -B .codex/skills/agile-software-delivery/scripts/test_workflow.py`. Tests dùng repo Git tạm, không chạy dịch vụ hoặc đụng dữ liệu runtime.
