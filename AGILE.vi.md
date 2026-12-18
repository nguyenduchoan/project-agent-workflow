# Agile Software Delivery cho dự án Git

[English guide](AGILE.md) · [Hướng dẫn cho trợ lý](agile-software-delivery/SKILL.md) · [Giấy phép MIT](agile-software-delivery/LICENSE)

Bộ công cụ này giúp nhóm phát triển giao việc, tách các thay đổi vào từng thư mục Git và xác nhận kết quả
sau khi gộp mã. Có thể dùng trực tiếp bằng dòng lệnh hoặc cùng trợ lý lập trình. Không cần máy chủ điều phối.

## Chọn quy trình

| Tiêu chí | Project Agent Workflow | Agile Software Delivery |
| --- | --- | --- |
| Phù hợp khi | Cần lưu hồ sơ dài hạn, quyết định kiến trúc và bằng chứng đánh giá | Cần nhiều người hoặc trợ lý sửa mã đồng thời trong cùng một bản sao Git |
| Điểm mạnh | Kiểm tra theo mức rủi ro, phát hiện thông tin nhạy cảm, theo dõi lịch sử | Tách nhánh và thư mục làm việc, giữ phạm vi tệp, kiểm tra gộp mã |
| Giới hạn | Nhiều hồ sơ phải duy trì, không cấp riêng thư mục Git cho từng người | Khóa chỉ có hiệu lực trong một bản sao Git. Cần thống nhất người phụ trách giữa các máy |
| Nơi lưu | Hồ sơ trong `.agents/` được đưa vào Git | Việc đang làm ở `docs/agile/tasks/`. Kiến trúc ở `docs/agile/architecture/`. Khi hoàn tất, tra lịch sử Git và yêu cầu gộp mã |
| Cách cài | `./install.sh` ở thư mục gốc | `agile-software-delivery/scripts/init.py` |

Chọn một quy trình chính cho dự án. Hai gói có bộ cài và định dạng hồ sơ riêng. Cài Agile không chuyển đổi
hồ sơ của gói còn lại. Với các nhóm cần cả hai, hãy xác định trách nhiệm của từng quy trình trước khi cài.

## Cài vào một dự án

Dùng Python 3.10 trở lên và Git hỗ trợ `git worktree list --porcelain -z` trên Linux hoặc macOS.
Kiểm tra mã của phiên bản định dùng trước khi chạy. Từ thư mục kho phân phối, thay `../du-an` bằng đường dẫn
đến dự án Git đã có. Lệnh đầu chỉ xem trước. Lệnh thứ hai ghi các tệp đã kiểm tra.

```sh
python3 agile-software-delivery/scripts/init.py --repo ../du-an --lang vi --dry-run
python3 agile-software-delivery/scripts/init.py --repo ../du-an --lang vi
```

- Mặc định cài vào `.agents/skills/agile-software-delivery/`. Thêm `--claude` để cài thêm bản cho Claude Code.
  Nếu đã có chính sách phiên bản 1 trong `.codex/`, bộ cài giữ vị trí đó.
- Dùng `--kinds feature,hotfix` nếu dự án chỉ cho phép hai tiền tố nhánh này. Mục đầu là mặc định.
  Chính sách tài liệu mặc định cảnh báo. Dùng `--markdown enforce` khi muốn chặn tài liệu sai quy định.
- Bộ cài tạo chính sách, khung tổng quan kiến trúc nếu thiếu và thêm mục loại trừ dữ liệu tạm vào
  `.gitignore`. Tệp bị xung đột sẽ được báo để đối chiếu. Bộ cài giữ nguyên hướng dẫn dự án và cấu hình cá nhân.
- Kiểm tra `git status --short`, điền kiến trúc theo mã thực tế, rồi đưa riêng các thay đổi thiết lập vào
  nhánh nền theo quy trình của nhóm. Bộ cài không tự lưu hay đẩy mã.

## Bắt đầu một công việc

Ví dụ dưới đây dùng nhánh chính trên máy chủ `origin/main`. Với dự án chỉ có trên máy, dùng `main`
cho cả `--base` (điểm bắt đầu) và `--target` (nhánh nhận thay đổi), đồng thời dùng `sync --no-fetch`
để bỏ qua bước tải dữ liệu từ máy chủ. Chạy từ gốc dự án đã cài.

```sh
helper=.agents/skills/agile-software-delivery/scripts/workflow.py
python3 "$helper" sync
python3 "$helper" status --format text
python3 "$helper" start --id api-timeout --owner dev-a --title "Giới hạn thời gian chờ" \
  --base origin/main --target origin/main --scope src/client.py --scope tests/test_client.py
```

1. Mở thư mục trả về trong trường `path`. Mỗi công việc có một `worktree` (thư mục làm việc Git riêng).
   Điền mục tiêu và tiêu chí có thể kiểm tra vào hồ sơ ở trường `document`.
2. Chạy `python3 "$helper" check --id api-timeout --owner dev-a` ở thư mục đó. Chỉ thay đổi các đường dẫn
   đã đăng ký. Chạy kiểm thử của chính dự án, ghi lệnh và kết quả vào `validation`, ghi ảnh hưởng kiến trúc
   vào `architecture`, đánh dấu tiêu chí đã đạt và chuyển `status` sang `"review"` (chờ đánh giá).
3. Chạy `python3 "$helper" prepare-close --id api-timeout --owner dev-a`. Công cụ kiểm tra bằng chứng,
   tạo nội dung đề xuất gộp mã và xóa hồ sơ đang mở. Kiểm tra thay đổi trước khi lưu, gồm cả phần xóa nếu
   hồ sơ từng được Git theo dõi. Nhóm tự quyết định khi nào đẩy và gộp mã.
4. Sau khi gộp trên máy chủ, chạy `python3 "$helper" sync`. Mặc định công cụ chỉ xác nhận khi lịch sử Git
   chứng minh nhánh đích đã chứa thay đổi. Với cách gộp nhiều bản lưu thành một, hãy đối chiếu
   [hướng dẫn tích hợp](agile-software-delivery/references/integration.md).

## Làm việc song song và khôi phục

- Hai công việc cùng đích không được giữ phạm vi chồng lấn. Ngoại lệ là một tệp đã được Git theo dõi
  mà cả hai khai báo bằng `--scope` và `--shared-path`. Phải kiểm thử kết quả gộp, kể cả khi Git không báo xung đột.
- Hai đích khác nhau có thể sửa cùng đường dẫn. Nhánh cục bộ và nhánh được theo dõi trên máy chủ được
  coi là cùng đích. Mỗi người viết vẫn cần nhánh và thư mục riêng.
- Khi mất thư mục, xem `sync --dry-run --no-fetch` trước. `release-stale` chỉ trả khóa sau khi đã xác minh
  người phụ trách dừng làm việc. Tác vụ được trả khóa không được coi là đã hoàn thành.
- Khi nâng cấp, so sánh từng tệp trong `skill-manifest.txt` với bản dự án và giữ các tùy chỉnh cần thiết.
  Dùng cùng một phiên bản công cụ cho các thư mục làm việc dùng chung sổ đăng ký.
  Không sao chép chính sách, hồ sơ, kiến trúc hay dữ liệu điều phối từ dự án khác.
