# Agile Software Delivery cho dự án Git

[English guide](AGILE.md) · [Hướng dẫn cho trợ lý](agile-software-delivery/SKILL.md) · [Giấy phép MIT](agile-software-delivery/LICENSE)

Bộ công cụ này giúp nhóm phát triển giao việc, tách các thay đổi vào từng thư mục Git và xác nhận kết quả
sau khi gộp mã. Có thể dùng trực tiếp bằng dòng lệnh hoặc cùng trợ lý lập trình. Không cần máy chủ điều phối.

## Một công việc, một hồ sơ

Bạn có thể giao mục tiêu, điều kiện phải giữ và bằng chứng muốn xem. Trợ lý tự đọc mã, chọn cách
triển khai, kiểm tra giả định quan trọng nhất và xử lý lỗi trong phạm vi được phép. Ví dụ khi đổi
định dạng dữ liệu, có thể giao việc như sau.

> Đọc được cả định dạng sự kiện cũ và mới. Giữ tương thích với bên gửi hiện tại.
> Kiểm tra cả hai định dạng và trường hợp dữ liệu sai. Chuẩn bị nội dung để tôi duyệt, chưa gộp mã.

| Mức kiểm tra | Khi dùng | Bằng chứng cần có |
| --- | --- | --- |
| `LIGHT` (gọn) | Sửa lỗi nhỏ, dễ hoàn tác | Một kiểm tra tập trung chứng minh lỗi đã hết |
| `STANDARD` (thông thường) | Tính năng hoặc tích hợp | Kết quả chính, trường hợp lỗi và khả năng tương thích |
| `STRICT` (chặt chẽ) | Đổi dữ liệu, giao diện công khai, bảo mật hoặc phát hành | Kiểm thử, rủi ro, cách triển khai và khôi phục |

Ví dụ trên cần mức chặt chẽ dù có thể chỉ sửa một tệp. Dùng `--mode strict` khi đổi giao diện công khai.
Công cụ tự nâng mức nếu phạm vi đăng ký hoặc thay đổi thực tế chạm đường dẫn nhạy cảm. Với mức
`STRICT`, ghi `risks` (rủi ro), `rollout` (triển khai), `rollback` (khôi phục) và tên phép kiểm tra
đã đạt kèm `PASS` trong `validation`. Khi thay đổi kiến trúc, ghi quyết định lâu dài vào tài liệu kiến trúc.
Xem [quy tắc kiểm chứng](agile-software-delivery/references/decisions.md).

## Chọn quy trình

| Tiêu chí | Project Agent Workflow | Agile Software Delivery |
| --- | --- | --- |
| Phù hợp khi | Cần lưu hồ sơ dài hạn, quyết định kiến trúc và bằng chứng đánh giá | Cần nhiều người hoặc trợ lý sửa mã đồng thời trong cùng một bản sao Git |
| Điểm mạnh | Kiểm tra theo mức rủi ro, phát hiện thông tin nhạy cảm, theo dõi lịch sử | Kiểm tra rủi ro và thông tin nhạy cảm, giữ phạm vi tệp, kiểm tra gộp mã |
| Giới hạn | Nhiều hồ sơ phải duy trì, không cấp riêng thư mục Git cho từng người | Khóa chỉ có hiệu lực trong một bản sao Git. Cần thống nhất người phụ trách giữa các máy |
| Nơi lưu | Hồ sơ trong `.agents/` được đưa vào Git | Việc đang làm ở `docs/agile/tasks/`. Kiến trúc ở `docs/agile/architecture/`. Khi hoàn tất, tra lịch sử Git và yêu cầu gộp mã |
| Cách cài | `./install.sh` ở thư mục gốc | `agile-software-delivery/scripts/init.py` |

Chỉ cần cài Agile để dùng quy trình kết hợp. Gói gốc vẫn phù hợp với nhóm cần lưu hồ sơ lâu dài,
kiểm tra liên kết hai chiều và thời hạn xác minh. Hai bộ cài độc lập và giữ nguyên hồ sơ cũ.
Quy trình không phụ thuộc tên mô hình và không bắt buộc phân việc cho nhiều trợ lý.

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
  --base origin/main --target origin/main --mode standard --scope src/client.py --scope tests/test_client.py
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

- Nếu cùng công việc cần sửa thêm tệp, hãy đăng ký tệp đó trước khi sửa. Ví dụ, trong thư mục được giao,
  chạy `python3 "$helper" extend --id api-timeout --owner dev-a --scope docs/agile/architecture/overview.md`.
  Lệnh giữ nguyên nhánh và ghi chú, kiểm tra xung đột và tính lại mức rủi ro. Công việc đang chờ đánh giá
  sẽ quay lại trạng thái đang làm. Cập nhật kết quả kiểm thử trước khi đề nghị đánh giá lại.
- Hai công việc cùng đích không được giữ phạm vi chồng lấn. Ngoại lệ là một tệp đã được Git theo dõi
  mà cả hai khai báo bằng `--scope` và `--shared-path`. Phải kiểm thử kết quả gộp, kể cả khi Git không báo xung đột.
- Hai đích khác nhau có thể sửa cùng đường dẫn. Nhánh cục bộ và nhánh được theo dõi trên máy chủ được
  coi là cùng đích. Mỗi người viết vẫn cần nhánh và thư mục riêng.
- Khi mất thư mục, xem `sync --dry-run --no-fetch` trước. `release-stale` chỉ trả khóa sau khi đã xác minh
  người phụ trách dừng làm việc. Tác vụ được trả khóa không được coi là đã hoàn thành.
- Khi nâng cấp, so sánh từng tệp trong `skill-manifest.txt` với bản dự án và giữ các tùy chỉnh cần thiết.
  Dùng cùng một phiên bản công cụ cho các thư mục làm việc dùng chung sổ đăng ký.
  Không sao chép chính sách, hồ sơ, kiến trúc hay dữ liệu điều phối từ dự án khác.
