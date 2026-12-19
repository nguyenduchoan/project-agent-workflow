#!/usr/bin/env python3
"""Helper for the agile-agent-workflow skill.

Keeps task bookkeeping for AI coding agents honest: one task record, branch, Git worktree,
owner and file scope per task, evidence-based closing and a lean Markdown policy.
Python standard library and Git only. Linux and macOS; on Windows use WSL (native is experimental).
"""

import argparse
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
import time

try:
    import fcntl
except ImportError:  # pragma: no cover - native Windows
    fcntl = None
    import msvcrt

__version__ = "2.0.0"

SKILL_NAME = "agile-agent-workflow"
LEGACY_SKILL_NAME = "agile-software-delivery"
# New repositories keep the policy beside the shared skill copy in `.agents/`; `.codex/` is the 0.x layout.
POLICY_PATHS = (".agents/workflow-policy.json", ".codex/workflow-policy.json")
# Vendored copies of this skill: Markdown inside them is package content, not project documentation.
VENDORED_DIRS = tuple(root + "/skills/" + name for root in (".agents", ".codex", ".claude")
                      for name in (SKILL_NAME, LEGACY_SKILL_NAME))
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
KIND = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}\Z")
OPEN = ("backlog", "ready", "in_progress", "blocked", "review")
TERMINAL = ("done", "cancelled", "released")
LANGUAGES = ("en", "vi")
DEFAULT_KINDS = ("feature", "fix", "hotfix", "chore", "spike")
# Ignored files that pruning may delete together with a closed worktree (rebuildable output only).
DEFAULT_DISPOSABLE = ("node_modules", "dist", "dist-ssr", "build", "target", "out", "coverage", "__pycache__",
                      ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".nox", ".venv", "venv", ".gradle",
                      ".vite", ".next", ".nuxt", ".svelte-kit", ".turbo", ".parcel-cache", ".angular",
                      ".dart_tool", ".cache", ".nyc_output")
# Home directories, WSL drive mounts, `~/` and Windows drive paths. Inside URLs (`https://host/home/...`) the
# directory follows a host name, and a drive letter follows the scheme, so neither counts as a local path.
PERSONAL_PATH = re.compile(r"(?<![\w.-])(?:/home/|/Users/|/mnt/[a-z]/)|(?<![\w/])~/|(?<!\w)[A-Za-z]:[\\/](?!/)")
PLACEHOLDER = "TODO(agile)"
CHECKED = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)]) \[[xX]\][ \t]+\S", re.M)
UNCHECKED = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)]) \[ \]", re.M)
FENCE = re.compile(r"^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[^\n]*$", re.M | re.S)
REQUIRED_FIELDS = ("id", "title", "owner", "branch", "target", "status", "scope", "depends_on",
                   "validation", "architecture")
MAX_EVENTS = 50

# Standalone installs have no dependency on the registry package. The parity test checks these defaults.
MODES = ("LIGHT", "STANDARD", "STRICT")
STRICT_FIELDS = ("risks", "rollout", "rollback")
STRICT_PATHS = ("**/migrations/**", "**/db/migration/**", "**/security/**", "**/auth/**",
                "**/*Security*", "**/*Auth*")
STANDARD_PATHS = ("**/pom.xml", "**/build.gradle", "**/build.gradle.kts", "**/package.json", "**/Cargo.toml",
                  "**/go.mod", "**/Dockerfile", "**/docker-compose*.yml", "**/docker-compose*.yaml",
                  ".github/workflows/**", "**/*.tf", "**/config/**", "**/controllers/**", "**/controller/**",
                  "**/consumers/**", "**/consumer/**", "**/providers/**", "**/provider/**", "**/*Lock*")
BUILTIN_SECRET_PATTERNS = (
    ("private-key", r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    (
        "bearer-credential",
        r"(?i)\bauthorization\s*[:=]\s*bearer\s+[A-Za-z0-9._~+/=-]{16,}",
    ),
    (
        "jwt-credential",
        r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{16,}\b",
    ),
    (
        "credential-in-url",
        r"(?i)\b(?:https?|postgres(?:ql)?|redis)://[^/\s:@]+:[^/\s@]+@",
    ),
    ("aws-access-key", r"\bAKIA[0-9A-Z]{16}\b"),
    (
        "github-token",
        r"\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b",
    ),
)
CREDENTIALS = [(name, re.compile(pattern)) for name, pattern in BUILTIN_SECRET_PATTERNS]

MESSAGES = {
    "bad_mode": ("Use LIGHT, STANDARD or STRICT for mode.", "Mức kiểm tra phải là LIGHT, STANDARD hoặc STRICT."),
    "mode_info": ("Effective mode: {mode}", "Mức kiểm tra áp dụng: {mode}"),
    "mode_reason": ("Risk-sensitive paths: {paths}", "Đường dẫn cần kiểm tra kỹ: {paths}"),
    "strict_evidence": ("STRICT requires evidence in the task header: {fields}.",
                        "Mức STRICT cần bổ sung bằng chứng trong phần đầu hồ sơ: {fields}."),
    "strict_result": ("STRICT needs a named check with a PASS result. Resolve failures before closing.",
                      "Mức STRICT cần tên phép kiểm tra kèm kết quả PASS. Xử lý lỗi trước khi đóng."),
    "late_risk": ("The change now needs {mode} evidence. Keep the reservation and review the new diff.",
                  "Thay đổi hiện cần bằng chứng mức {mode}. Giữ khóa và kiểm tra phần mã mới."),
    "secret": ("Possible credential ({kind}) in {path}. Remove it before continuing.",
               "Có dấu hiệu chứa thông tin xác thực ({kind}) trong {path}. Hãy xóa trước khi tiếp tục."),
    "pr_risks": ("Risk and mitigation", "Rủi ro và cách giảm thiểu"),
    "pr_rollout": ("Rollout and verification", "Triển khai và xác minh"),
    "pr_rollback": ("Rollback", "Khôi phục"),
    "git_failed": ("Git command failed: {command}", "Lệnh Git không thành công: {command}"),
    "bad_id": ("IDs and owners use letters, digits, '.', '_' or '-', start with a letter or digit and have at "
               "most 64 characters: {value}",
               "ID/owner chỉ dùng chữ, số, '.', '_' hoặc '-', bắt đầu bằng chữ/số, tối đa 64 ký tự: {value}"),
    "bad_scope": ("A scope is a concrete relative file or directory without globs, '..', '.git' or '.local': "
                  "{value}",
                  "Scope phải là file/thư mục tương đối cụ thể, không glob, '..', '.git' hoặc '.local': {value}"),
    "frontmatter_required": ("A task record needs front matter between '---' lines, one JSON value per line.",
                             "Hồ sơ task cần frontmatter giữa hai dòng '---', mỗi dòng một giá trị JSON."),
    "frontmatter_line": ("Invalid or duplicate front matter line: {line}",
                         "Dòng frontmatter không hợp lệ hoặc trùng trường: {line}"),
    "frontmatter_json": ("Front matter value of '{key}' is not valid JSON.",
                         "Giá trị frontmatter '{key}' không phải JSON hợp lệ."),
    "metadata_missing": ("Task record lacks required fields: {fields}", "Hồ sơ task thiếu trường bắt buộc: {fields}"),
    "metadata_string": ("Task field '{key}' must be a string.", "Trường '{key}' của task phải là chuỗi."),
    "metadata_list": ("Task field '{key}' must be a list of strings.",
                      "Trường '{key}' của task phải là danh sách chuỗi."),
    "status_open_only": ("Only open tasks are stored ({statuses}); summarize finished work and delete the record.",
                         "Chỉ lưu task đang mở ({statuses}); task xong phải được tổng hợp rồi xóa hồ sơ."),
    "title_branch_target": ("A task record needs a title, branch and target.",
                            "Hồ sơ task cần title, branch và target."),
    "owner_required": ("A task in progress needs an owner.", "Task đang thực hiện cần owner."),
    "scope_required": ("A task needs at least one scope path.", "Task cần ít nhất một scope."),
    "policy_missing": ("No workflow policy ({paths}). Bootstrap the repository first with scripts/init.py.",
                       "Không có policy workflow ({paths}). Bootstrap repo trước bằng scripts/init.py."),
    "policy_missing_snapshot": ("The checked snapshot has no workflow policy ({paths}).",
                                "Snapshot đang kiểm tra không có policy workflow ({paths})."),
    "policy_json": ("Policy {path} is not valid JSON: {error}", "Policy {path} không phải JSON hợp lệ: {error}"),
    "policy_invalid": ("Policy {path}: {problem}", "Policy {path}: {problem}"),
    "registry_invalid": ("The registry is invalid and was left untouched for inspection: {path}",
                         "Registry không hợp lệ; giữ nguyên để kiểm tra: {path}"),
    "lock_busy": ("Another agent is updating the registry (waited {seconds}s); retry when it finishes.",
                  "Một agent khác đang cập nhật registry (đã chờ {seconds} giây); thử lại sau."),
    "task_unknown": ("Task {id} is not registered in this clone.", "Task {id} chưa được đăng ký trong clone này."),
    "owner_mismatch": ("Owner does not match; hand the task off after the previous writer stops.",
                       "Owner không khớp; phải handoff sau khi agent cũ dừng ghi."),
    "task_terminal": ("Task {id} is already {status}; use a new ID for new work.",
                      "Task {id} đã ở trạng thái {status}; dùng ID mới cho phần việc mới."),
    "wrong_worktree": ("This is not the task's worktree; run from {path} or pass --repo.",
                       "Không phải worktree của task; chạy tại {path} hoặc truyền --repo."),
    "wrong_branch": ("The worktree is not on the task branch {branch}.",
                     "Worktree không ở branch của task {branch}."),
    "metadata_differs": ("The task record differs from the registry in '{key}'; check the assignment instead of "
                         "overwriting it.",
                         "Metadata khác registry ở '{key}'; kiểm tra phân công, không tự ghi đè."),
    "title_required": ("A task needs a non-empty title.", "Task cần tiêu đề có nội dung."),
    "target_named": ("The target must be a named local or remote-tracking branch; pass --target when the base is "
                     "a commit.",
                     "Target phải là branch có tên (local hoặc remote-tracking); base là commit thì cần --target."),
    "dependency_open": ("Dependency {id} is not closed as integrated yet.",
                        "Dependency {id} chưa được đóng sau khi tích hợp."),
    "dependency_base": ("The base does not contain dependency {id}.", "Base chưa chứa dependency {id}."),
    "adopt_base": ("The base is not an ancestor of the adopted branch; pass the real base commit.",
                   "Base không phải tổ tiên của branch đang nhận; chọn đúng commit nền."),
    "adopt_fork": ("--base must be where the branch left the target or older (see `git merge-base HEAD {target}`), "
                   "so every commit of the branch is checked against the scope.",
                   "--base phải là điểm branch tách khỏi target hoặc cũ hơn (xem `git merge-base HEAD {target}`) "
                   "để mọi commit của branch đều được kiểm scope."),
    "base_policy": ("The base has no workflow policy; commit the workflow to the base branch first.",
                    "Base chưa chứa policy workflow; commit bộ workflow vào branch nền trước."),
    "detached": ("Cannot adopt a detached HEAD.", "Không nhận task trên detached HEAD."),
    "self_target": ("The task branch cannot be its own integration target.",
                    "Branch task không được tự làm target tích hợp."),
    "kind_invalid": ("Branch kind '{kind}' is not allowed by the policy; use one of: {kinds}.",
                     "Loại branch '{kind}' không được policy cho phép; dùng một trong: {kinds}."),
    "branch_invalid": ("'{branch}' is not a valid Git branch name.", "'{branch}' không phải tên branch Git hợp lệ."),
    "id_used": ("ID {id} already exists; IDs are never reused (case-insensitive).",
                "ID {id} đã tồn tại; ID không được dùng lại (không phân biệt hoa thường)."),
    "owner_busy": ("Owner {owner} is writing task {id}; use another agent or finish/hand off first.",
                   "Owner {owner} đang ghi task {id}; dùng agent khác hoặc hoàn tất/handoff trước."),
    "branch_taken": ("Branch {branch} belongs to task {id}.", "Branch {branch} đã thuộc task {id}."),
    "shared_exact": ("--shared-path requires an exact --scope entry: {path}",
                     "--shared-path cần trùng chính xác với một mục --scope: {path}"),
    "shared_directory": ("Remove the enclosing directory scope for the shared file: {path}",
                         "Bỏ phạm vi thư mục bao trùm tệp chia sẻ: {path}"),
    "shared_file": ("--shared-path must name a tracked regular file in the base commit: {path}",
                    "--shared-path phải là tệp thường đã có trong bản Git nền: {path}"),
    "shared_invalid": ("shared_paths must contain sorted, unique, normalized paths.",
                       "shared_paths phải chứa đường dẫn chuẩn hóa, có thứ tự và không trùng lặp."),
    "unsafe_path": ("Unsafe managed path: {path}", "Đường dẫn quản lý không an toàn: {path}"),
    "worktree_mismatch": ("Worktree moved, locked or reused. Check git worktree list --porcelain.",
                          "Thư mục làm việc đã di chuyển, bị khóa hoặc dùng lại. Kiểm tra git worktree list --porcelain."),
    "worktree_present": ("The worktree still exists. Hand off or finish the task there.",
                         "Thư mục làm việc vẫn còn. Hãy bàn giao hoặc hoàn tất công việc tại đó."),
    "missing_proof": ("Cannot prove integration from the retained branch. Ownership is kept.",
                      "Chưa đủ bằng chứng tích hợp từ nhánh còn lại. Giữ nguyên quyền phụ trách."),
    "invalid_base": ("Invalid base commit ID.", "Mã bản Git nền không hợp lệ."),
    "scope_taken": ("Scope held by task {id}: {paths}", "Scope đang được task {id} giữ: {paths}"),
    "worktree_taken": ("The worktree already belongs to another task.", "Worktree đã thuộc task khác."),
    "path_exists": ("The worktree path already exists: {path}", "Đường dẫn worktree đã tồn tại: {path}"),
    "symlink_path": ("Refusing to create a worktree through a symlink.", "Không tạo worktree qua symlink."),
    "ignore_needed": ("Add {pattern} to .gitignore first.", "Cần ignore {pattern} trong .gitignore trước."),
    "branch_exists": ("Branch {branch} already exists; use adopt inside its worktree.",
                      "Branch {branch} đã tồn tại; dùng adopt trong worktree của nó."),
    "branch_remote": ("Branch {branch} already exists on remote {remote}; another clone may own this task. "
                      "Coordinate first, then adopt it.",
                      "Branch {branch} đã có trên remote {remote}; clone khác có thể đang giữ task. "
                      "Thống nhất owner rồi dùng adopt."),
    "base_task_busy": ("The task on the base already has a writer or is in progress; use the assigned worktree.",
                       "Task trên base đã có writer hoặc đang làm; dùng worktree đã phân công."),
    "base_task_differs": ("The task on the base differs in '{key}'.", "Task trên base có metadata khác: {key}."),
    "adopt_differs": ("The existing task record differs in '{key}'; do not take ownership by editing it.",
                      "Task đã có metadata khác: {key}; không tự chiếm quyền."),
    "outside_scope": ("Changes outside the task scope: {paths}", "Thay đổi ngoài scope: {paths}"),
    "overview_missing": ("Missing architecture overview: {path}", "Thiếu kiến trúc tổng quan: {path}"),
    "required_missing": ("Missing required Markdown file: {path}", "Thiếu file Markdown bắt buộc: {path}"),
    "markdown_outside": ("Markdown outside the policy: {path}", "Markdown ngoài chính sách: {path}"),
    "personal_path": ("Markdown contains a personal or absolute local path: {path}",
                      "Markdown chứa đường dẫn cá nhân/tuyệt đối: {path}"),
    "forbidden_content": ("Markdown matches forbidden pattern {pattern}: {path}",
                          "Markdown khớp mẫu bị cấm {pattern}: {path}"),
    "task_filename": ("File name does not match the task ID: {path}", "Tên file không khớp task ID: {path}"),
    "shared_branch": ("Two task records use the same branch: {path}", "Hai task dùng chung branch: {path}"),
    "owner_many": ("One owner is writing several tasks: {path}", "Một owner đang ghi nhiều task: {path}"),
    "task_invalid": ("{path}: {error}", "{path}: {error}"),
    "blob_missing": ("Cannot read {path} from the snapshot.", "Không đọc được {path} từ snapshot."),
    "already_closing": ("Task {id} is already closing; commit, integrate, then run close or sync.",
                        "Task {id} đang đóng; commit, tích hợp rồi chạy close hoặc sync."),
    "document_missing": ("Task record not found: {path}", "Không thấy hồ sơ task: {path}"),
    "needs_review": ("Only a task in status 'review' can be prepared for closing.",
                     "Chỉ chuẩn bị đóng task đã chuyển sang review."),
    "criteria_incomplete": ("Acceptance criteria are missing or not all checked.",
                            "Acceptance criteria còn thiếu hoặc chưa đạt."),
    "placeholders_left": ("The task record still contains {marker} placeholders.",
                          "Hồ sơ task còn placeholder {marker}."),
    "validation_missing": ("Validation commands and results are missing.", "Thiếu lệnh và kết quả kiểm chứng."),
    "architecture_format": ("'architecture' must be 'updated: <what>' or 'unchanged: <why>'.",
                            "Architecture cần 'updated: <nội dung>' hoặc 'unchanged: <lý do>'."),
    "architecture_no_change": ("'architecture' says updated but nothing changed under {path}.",
                               "Architecture ghi updated nhưng {path} chưa có thay đổi."),
    "prepare_first": ("Run prepare-close first.", "Phải prepare-close trước."),
    "worktree_dirty": ("The worktree has uncommitted changes; commit them before closing.",
                       "Worktree còn thay đổi chưa commit; chưa được đóng."),
    "not_integrated": ("HEAD is not in the target yet; ownership is kept. For squash/rebase merges use "
                       "--merged-as <commit>.",
                       "Commit chưa nằm trong branch đích; vẫn giữ ownership. Merge kiểu squash/rebase thì dùng "
                       "--merged-as <commit>."),
    "document_on_ref": ("The task record still exists on {ref}.", "Hồ sơ task vẫn còn trên {ref}."),
    "merged_as_off_target": ("Commit {commit} is not on target {target}.",
                             "Commit {commit} không nằm trên target {target}."),
    "merged_as_mismatch": ("The task's files at {commit} differ from the task HEAD; verify the patch manually and "
                           "add --manual to record a manual integration.",
                           "File của task tại {commit} khác HEAD của task; đối chiếu patch thủ công rồi thêm "
                           "--manual để ghi nhận tích hợp thủ công."),
    "manual_needs_commit": ("--manual requires --merged-as <commit>.", "--manual cần đi cùng --merged-as <commit>."),
    "reason_required": ("--reason must not be empty.", "--reason không được để trống."),
    "handoff_closing": ("The task is closing; finish integration before changing owner.",
                        "Task đang đóng; hoàn tất tích hợp trước khi đổi owner."),
    "id_owner_pair": ("--id and --owner must be given together.", "--id và --owner phải đi cùng nhau."),
    "check_ok": ("OK: Markdown policy.", "OK: chính sách Markdown."),
    "check_ok_task": ("OK: Markdown policy, ownership and scope.", "OK: chính sách Markdown, ownership và scope."),
    "error": ("Error: ", "Lỗi: "),
    "warning": ("Warning: ", "Cảnh báo: "),
    "fetch_timeout": ("Fetch timed out after 120s. Sync stopped.", "Tải dữ liệu quá 120 giây. Đã dừng đồng bộ."),
    "fetch_failed": ("Fetch failed. Sync stopped: {error}", "Đã dừng đồng bộ do lỗi tải dữ liệu: {error}"),
    "sync_skipped": ("{id}: skipped, {error}", "{id}: bỏ qua, {error}"),
    "sync_missing_worktree": ("{id}: the worktree is missing; ownership is kept, verify before recovering.",
                              "{id}: thiếu worktree; ownership vẫn được giữ, xác minh trước khi khôi phục."),
    "sync_target_gone": ("target {target} no longer exists; verify where it was integrated and resolve manually.",
                         "target {target} không còn tồn tại; xác minh nơi đã tích hợp rồi xử lý thủ công."),
    "sync_merged_open": ("{id}: commits reached the target but the task was not prepare-closed; its record may "
                         "still be on the target.",
                         "{id}: commit đã vào target nhưng task chưa prepare-close; hồ sơ task có thể còn trên "
                         "target."),
    "sync_close_failed": ("{id}: kept, close failed: {error}", "{id}: giữ task, chưa close được: {error}"),
    "ff_diverged": ("{branch} diverged from {upstream}; not fast-forwarded, sync it manually.",
                    "{branch} lệch với {upstream}; không fast-forward, cần đồng bộ thủ công."),
    "ff_dirty": ("{branch} is checked out in a worktree with changes; fast-forward skipped.",
                 "{branch} đang checkout tại worktree có thay đổi; bỏ qua fast-forward."),
    "ff_failed": ("fast-forward of {branch} failed: {error}", "fast-forward {branch} lỗi: {error}"),
    "pending_squash": ("the task's files already match the target but the history differs (squash/rebase?); "
                       "enable integration.detect_squash or run close --merged-as <commit>.",
                       "file của task đã khớp target nhưng khác lịch sử (squash/rebase?); bật "
                       "integration.detect_squash hoặc chạy close --merged-as <commit>."),
    "pending_branch": ("branch {branch} is not pushed (or has no upstream); push it and open a PR/MR into "
                       "{target}.",
                       "chưa push branch {branch} (hoặc chưa đặt upstream); push rồi tạo PR/MR vào {target}."),
    "pending_deleted": ("{upstream} was deleted but the target does not contain the local HEAD; check the PR/MR "
                        "(squash/rebase?) and resolve manually.",
                        "{upstream} đã bị xóa nhưng target chưa chứa HEAD local; kiểm tra PR/MR (squash/rebase?) "
                        "rồi xử lý thủ công."),
    "pending_unpushed": ("{count} local commit(s) not pushed to {upstream}.",
                         "local còn {count} commit chưa push lên {upstream}."),
    "pending_merge": ("waiting for the PR/MR from {upstream} to be merged into {target}.",
                      "chờ merge PR/MR từ {upstream} vào {target}."),
    "prune_kept": ("{id}: worktree kept because it holds local files or changes: {files}",
                   "{id}: giữ worktree vì còn file hoặc thay đổi local: {files}"),
    "prune_off_branch": ("{id}: worktree kept because it is not on branch {branch} (detached or switched); "
                         "check it before removing.",
                         "{id}: giữ worktree vì không ở branch {branch} (detached hoặc đã đổi branch); kiểm tra "
                         "trước khi xóa."),
    "prune_failed": ("{id}: worktree remove failed: {error}", "{id}: worktree remove lỗi: {error}"),
    "prune_branch_kept": ("{id}: branch {branch} kept (git branch -d refused); delete it yourself after checking.",
                          "{id}: giữ branch {branch} (git branch -d từ chối); tự xóa sau khi kiểm tra."),
    "review_exists": ("Review worktree {id} already exists.", "Review worktree {id} đã tồn tại."),
    "review_changed": ("The review checkout moved or contains a new commit. Preserve it before cleanup.",
                       "Thư mục đánh giá đã di chuyển hoặc có bản lưu mới. Hãy bảo toàn trước khi dọn."),
    "review_unknown": ("Review worktree {id} is not registered.", "Review worktree {id} chưa được đăng ký."),
    "review_dirty": ("The review worktree was kept because it holds local files or changes: {error}",
                     "Giữ review worktree vì còn file hoặc thay đổi local: {error}"),
    "pr_validation": ("Validation", "Kiểm chứng"),
    "pr_architecture": ("Architecture", "Kiến trúc"),
    "pr_footer": ("Task `{id}` · branch `{branch}` → `{target}`", "Task `{id}` · branch `{branch}` → `{target}`"),
}

TEMPLATES = {
    "en": ("\n# {title}\n\n## Outcome and scope\n\n"
           "TODO(agile): expected outcome, what is in scope and what is explicitly out of scope.\n\n"
           "## Acceptance criteria\n\n- [ ] TODO(agile): add verifiable criteria.\n\n"
           "## Decisions and limits\n\n"
           "Keep commands and outcomes in the validation header. Record only trade-offs and unfinished work here.\n"),
    "vi": ("\n# {title}\n\n## Kết quả và phạm vi\n\n"
           "TODO(agile): kết quả mong đợi, phạm vi làm và điều không làm.\n\n"
           "## Tiêu chí nghiệm thu\n\n- [ ] TODO(agile): ghi tiêu chí có thể kiểm chứng.\n\n"
           "## Quyết định và giới hạn\n\n"
           "Ghi lệnh và kết quả ở trường validation. Chỉ nêu đánh đổi và việc còn lại tại đây.\n"),
}

_language = ["en"]


def set_language(value):
    code = (value or "").replace("-", "_").split("_")[0].lower()
    if code in LANGUAGES:
        _language[0] = code


def t(message, /, **values):
    english, vietnamese = MESSAGES[message]
    text = vietnamese if _language[0] == "vi" else english
    return text.format(**values) if values else text


def require(condition, message):
    if not condition:
        raise ValueError(message)


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_text(path, errors="strict"):
    with open(path, encoding="utf-8", errors=errors) as stream:
        return stream.read()


def write_text(path, text, mode="w"):
    with open(path, mode, encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def split0(text):
    return [item for item in text.split("\0") if item]


def literal(paths):
    """Pathspecs for plain paths: scope entries are never globs or pathspec magic."""
    return [":(literal)" + path for path in paths]


def git(root, *args, check=True):
    result = subprocess.run(["git", "-C", str(root), *args], text=True,
                            encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    if check and result.returncode:
        raise ValueError(result.stderr.strip() or t("git_failed", command=" ".join(args[:2])))
    if not check:
        return result
    # NUL-delimited lists may start with whitespace belonging to a tracked file.
    return result.stdout if "-z" in args else result.stdout.strip()


def worktrees(root):
    """Return Git's exact paths, branches, lock and administrative flags."""
    raw = git(root, "worktree", "list", "--porcelain", "-z")
    return [{field.partition(" ")[0]: field.partition(" ")[2] for field in entry.split("\0")}
            for entry in raw.rstrip("\0").split("\0\0") if entry]


def managed_path(root, relative):
    """Reject linked paths for managed records before opening or replacing files."""
    path = Path(root)
    parts = PurePosixPath(relative).parts
    require(parts and not PurePosixPath(relative).is_absolute() and ".." not in parts,
            t("unsafe_path", path=relative))
    for part in parts:
        path = path / part
        require(not path.is_symlink(), t("unsafe_path", path=relative))
    if path.exists():
        require(path.is_file() and path.stat().st_nlink == 1, t("unsafe_path", path=relative))
    return path


def ancestor(root, older, newer):
    return git(root, "merge-base", "--is-ancestor", older, newer, check=False).returncode == 0


def exists_at(root, ref, path):
    return git(root, "cat-file", "-e", ref + ":" + path, check=False).returncode == 0


def identifier(value):
    require(ID.fullmatch(value or ""), t("bad_id", value=value))
    return value


def scope_path(value):
    value = (value or "").rstrip("/")
    path = PurePosixPath(value)
    require(value.strip() and not path.is_absolute() and ".." not in path.parts and path.parts
            and not re.match(r"^[A-Za-z]:/", value) and "\0" not in value and "\r" not in value
            and path.parts[0] not in {".git", ".local"} and not any(c in value for c in "*?[]\\\n"),
            t("bad_scope", value=value))
    return path.as_posix()


def under(path, scope):
    return path == scope or path.startswith(scope + "/")


def normalize_shared_paths(paths, scopes):
    require(isinstance(paths, list) and all(isinstance(path, str) for path in paths),
            t("metadata_list", key="shared_paths"))
    shared = sorted({scope_path(path) for path in paths})
    for path in shared:
        require(path in scopes, t("shared_exact", path=path))
        require(not any(parent != path and under(path, parent) for parent in scopes),
                t("shared_directory", path=path))
    return shared


def declared_shared_paths(record):
    paths = record.get("shared_paths", [])
    require(paths == normalize_shared_paths(paths, record["scope"]), t("shared_invalid"))
    return paths


def strip_fences(text):
    return FENCE.sub("", text)


def check_credentials(text, path):
    for kind, pattern in CREDENTIALS:
        if pattern.search(text):
            raise ValueError(t("secret", kind=kind, path=path))


def highest_mode(*modes):
    require(all(mode in MODES for mode in modes), t("bad_mode"))
    return max(modes, key=MODES.index)


def strict_evidence(metadata):
    missing = [key for key in STRICT_FIELDS if not metadata.get(key, "").strip()
               or PLACEHOLDER in metadata[key]]
    require(not missing, t("strict_evidence", fields=", ".join(missing)))
    result = metadata["validation"]
    named_pass = any(re.search(r"\bPASS\b", line) and re.search(r"\w", re.sub(r"\bPASS\b", "", line))
                     for line in result.splitlines())
    negative = re.search(r"\b(?:FAIL(?:ED)?|NOT\s+PASS(?:ED)?)\b", result, re.I)
    require(named_pass and not negative and PLACEHOLDER not in result, t("strict_result"))


def parse_task(text):
    check_credentials(text, "task")
    text = text.replace("\r\n", "\n").lstrip("﻿")
    parts = text.split("---\n", 2)
    require(len(parts) == 3 and not parts[0], t("frontmatter_required"))
    metadata = {}
    # Split on "\n" only: JSON may legally hold U+2028, U+2029 or U+0085, which splitlines() would cut.
    for line in parts[1].split("\n"):
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        key = key.strip()
        require(separator and key and key not in metadata, t("frontmatter_line", line=line[:80]))
        try:
            metadata[key] = json.loads(value.strip())
        except ValueError:
            raise ValueError(t("frontmatter_json", key=key)) from None
    missing = [field for field in REQUIRED_FIELDS if field not in metadata]
    require(not missing, t("metadata_missing", fields=", ".join(missing)))
    for key in REQUIRED_FIELDS:
        if key not in ("scope", "depends_on"):
            require(isinstance(metadata[key], str), t("metadata_string", key=key))
    for key in ("scope", "depends_on"):
        require(isinstance(metadata[key], list) and all(isinstance(x, str) for x in metadata[key]),
                t("metadata_list", key=key))
    highest_mode(metadata.get("mode", "STANDARD"))
    for key in STRICT_FIELDS:
        require(isinstance(metadata.get(key, ""), str), t("metadata_string", key=key))
    # Scan decoded JSON too, so escaped characters cannot hide a credential in exported text.
    check_credentials(json.dumps(metadata, ensure_ascii=False), "task")
    identifier(metadata["id"])
    require(metadata["status"] in OPEN, t("status_open_only", statuses="/".join(OPEN)))
    require(metadata["title"].strip() and metadata["branch"] and metadata["target"], t("title_branch_target"))
    if metadata["owner"]:
        identifier(metadata["owner"])
    require(metadata["owner"] or metadata["status"] in ("backlog", "ready"), t("owner_required"))
    require(metadata["scope"], t("scope_required"))
    for item in metadata["scope"]:
        scope_path(item)
    declared_shared_paths(metadata)
    for item in metadata["depends_on"]:
        identifier(item)
    return metadata, parts[2]


def task_text(metadata, body):
    lines = "".join(key + ": " + json.dumps(value, ensure_ascii=False) + "\n" for key, value in metadata.items())
    return "---\n" + lines + "---\n" + body


def add_event(record, event, **fields):
    events = record.setdefault("events", [])
    events.append(dict({"at": now(), "event": event}, **fields))
    del events[:-MAX_EVENTS]


def public(record):
    output = dict(record)
    output.pop("events", None)
    return output


def atomic_json(path, value):
    fd, temporary = tempfile.mkstemp(dir=str(path.parent), prefix="registry-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def lock_timeout():
    try:
        return max(0.0, float(os.environ.get("AGILE_LOCK_TIMEOUT", "30")))
    except ValueError:
        return 30.0


def try_lock(handle):
    try:
        if fcntl:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:  # pragma: no cover - native Windows
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except BlockingIOError:
        return False
    except OSError:
        if fcntl:
            raise
        return False  # pragma: no cover - msvcrt reports contention as OSError


def unlock(handle):
    if fcntl:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    else:  # pragma: no cover - native Windows
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


@contextmanager
def locked(path):
    timeout = lock_timeout()
    with open(path, "a+") as handle:
        deadline = time.monotonic() + timeout
        while not try_lock(handle):
            if time.monotonic() >= deadline:
                raise ValueError(t("lock_busy", seconds=int(timeout)))
            time.sleep(0.1)
        try:
            yield
        finally:
            unlock(handle)


def glob_regex(pattern):
    """Translate `**`, `*` and `?`; everything else, including brackets, is literal."""
    out, index = [], 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out.append("(?:[^/]+/)*")
            index += 3
        elif pattern.startswith("**", index):
            out.append(".*")
            index += 2
        elif pattern[index] == "*":
            out.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return re.compile("".join(out) + r"\Z")


class PathPattern:
    """A literal path (matches itself and everything below it) or a glob with `*`, `**` and `?`."""

    def __init__(self, text, globbing, fail):
        value = text.strip() if isinstance(text, str) else ""
        if not value or value.startswith("/") or "\\" in value or ".." in PurePosixPath(value).parts:
            fail("invalid path pattern " + repr(text))
        self.text = value
        if globbing and value.endswith("/"):
            value += "**"
        self.regex = glob_regex(value) if globbing and ("*" in value or "?" in value) else None
        self.literal = None if self.regex else value.rstrip("/")

    def match(self, path):
        return bool(self.regex.match(path)) if self.regex else under(path, self.literal)


def string_list(value, name, fail):
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        fail(name + " must be a list of strings")
    return list(value)


def relative_dir(value, name, fail):
    path = PurePosixPath(value) if isinstance(value, str) and value.strip() else None
    if (path is None or path.is_absolute() or ".." in path.parts or "\\" in value or not path.parts
            or path.parts[0] in {".git", ".local"}):
        fail(name + " must be a relative directory inside the repository")
    return path.as_posix()


class Policy:
    SECTIONS = {
        "markdown": {"mode", "required", "allowed", "legacy", "forbidden_patterns"},
        "risk": {"standard_paths", "strict_paths"},
        "branches": {"kinds", "default_kind"},
        "integration": {"detect_squash"},
        "prune": {"disposable"},
    }

    def __init__(self, data, path):
        self.path = path

        def fail(problem):
            raise ValueError(t("policy_invalid", path=path, problem=problem))

        if not isinstance(data, dict):
            fail("expected a JSON object")
        self.version = data.get("version", 1)
        if self.version not in (1, 2):
            fail("unsupported version " + repr(self.version))
        self.language = data.get("language", "en")
        if self.language not in LANGUAGES:
            fail("language must be one of " + ", ".join(LANGUAGES))
        self.architecture = relative_dir(data.get("architecture_directory"), "architecture_directory", fail)
        self.tasks = relative_dir(data.get("task_directory"), "task_directory", fail)
        sections = {}
        for name, keys in self.SECTIONS.items():
            section = data.get(name, {})
            if not isinstance(section, dict):
                fail(name + " must be an object")
            unknown = sorted(set(section) - keys)
            if unknown:
                fail("unknown keys in " + name + ": " + ", ".join(unknown))
            sections[name] = section
        risk = sections["risk"]
        self.risk = {}
        for level, defaults in (("STRICT", STRICT_PATHS), ("STANDARD", STANDARD_PATHS)):
            key = level.lower() + "_paths"
            extra = string_list(risk.get(key, []), "risk." + key, fail)
            if len(extra) > 100 or any(len(item) > 256 or "\0" in item or re.match(r"^[A-Za-z]:", item.strip())
                                       for item in extra):
                fail("risk." + key + " needs up to 100 relative patterns of at most 256 characters")
            self.risk[level] = [PathPattern(item, True, fail) for item in (*defaults, *extra)]
        markdown = sections["markdown"]
        self.mode = markdown.get("mode", "enforce")
        if self.mode not in ("enforce", "warn", "off"):
            fail("markdown.mode must be enforce, warn or off")
        # Version 1 lists exact paths; version 2 sections accept globs.
        permanent = string_list(data.get("permanent_markdown", []), "permanent_markdown", fail)
        legacy = string_list(data.get("legacy_markdown", []), "legacy_markdown", fail)
        required = string_list(markdown.get("required", []), "markdown.required", fail)
        self.required = [PathPattern(item, False, fail).literal for item in permanent + required]
        self.allowed = ([PathPattern(item, False, fail) for item in permanent + required]
                        + [PathPattern(item, True, fail)
                           for item in string_list(markdown.get("allowed", []), "markdown.allowed", fail)])
        self.legacy = ([PathPattern(item, False, fail) for item in legacy]
                       + [PathPattern(item, True, fail)
                          for item in string_list(markdown.get("legacy", []), "markdown.legacy", fail)])
        patterns = string_list(markdown.get("forbidden_patterns", []), "markdown.forbidden_patterns", fail)
        if len(patterns) > 50 or any(len(item) > 500 for item in patterns):
            fail("markdown.forbidden_patterns allows at most 50 patterns of 500 characters")
        self.forbidden = []
        for item in patterns:
            try:
                self.forbidden.append(re.compile(item))
            except re.error as exc:
                fail("invalid regular expression " + repr(item) + ": " + str(exc))
        branches = sections["branches"]
        self.kinds = string_list(branches.get("kinds", list(DEFAULT_KINDS)), "branches.kinds", fail)
        if not self.kinds or not all(KIND.fullmatch(kind) for kind in self.kinds):
            fail("branches.kinds must be a non-empty list of lowercase names")
        self.default_kind = branches.get("default_kind", self.kinds[0])
        if self.default_kind not in self.kinds:
            fail("branches.default_kind must be one of branches.kinds")
        self.detect_squash = sections["integration"].get("detect_squash", False)
        if not isinstance(self.detect_squash, bool):
            fail("integration.detect_squash must be true or false")
        extra = string_list(sections["prune"].get("disposable", []), "prune.disposable", fail)
        if any("/" in item or not item.strip() for item in extra):
            fail("prune.disposable lists directory names, not paths")
        self.disposable = set(DEFAULT_DISPOSABLE) | set(extra)
        template = data.get("task_template", "")
        if not isinstance(template, str):
            fail("task_template must be a string")
        self.template = PathPattern(template, False, fail).literal if template.strip() else ""

    def path_mode(self, name):
        for level, patterns in self.risk.items():
            if any(pattern.match(name) or pattern.match(name + "/") for pattern in patterns):
                return level
        return "LIGHT"

    def allows(self, name):
        return any(pattern.match(name) for pattern in self.allowed)

    def is_legacy(self, name):
        return any(pattern.match(name) for pattern in self.legacy)


def load_policy(text, path):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(t("policy_json", path=path, error=exc)) from None
    return Policy(data, path)


def policy_in(directory):
    for path in POLICY_PATHS:
        if (Path(directory) / path).is_file():
            return load_policy(read_text(managed_path(directory, path)), path)
    return None


def read_blobs(root, prefix, names):
    """Read many blobs from one snapshot through a single `git cat-file --batch` process."""
    if not names:
        return {}
    payload = "".join(prefix + name + "\n" for name in names).encode("utf-8")
    result = subprocess.run(["git", "-C", str(root), "cat-file", "--batch"], input=payload,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(result.returncode == 0, result.stderr.decode("utf-8", "replace").strip())
    output, position, blobs = result.stdout, 0, {}
    for name in names:
        end = output.index(b"\n", position)
        header = output[position:end].decode("utf-8", "replace")
        position = end + 1
        fields = header.split()
        require(len(fields) == 3 and fields[2].isdigit(), t("blob_missing", path=name))
        size = int(fields[2])
        blobs[name] = output[position:position + size].decode("utf-8", "replace")
        position += size + 1
    return blobs


class Workflow:
    def __init__(self, directory, policy_required=True):
        self.root = Path(git(directory, "rev-parse", "--show-toplevel"))
        common = git(self.root, "rev-parse", "--git-common-dir")
        self.common = (self.root / common).resolve()
        # Git lists the main worktree first; every linked worktree path is stored relative to it.
        self.anchor = Path(worktrees(self.root)[0]["worktree"])
        self.state = self.common / "agent-workflow"
        self.policy = policy_in(self.root)
        require(self.policy or not policy_required, t("policy_missing", paths=" | ".join(POLICY_PATHS)))

    # Registry -----------------------------------------------------------------------------------------------

    @contextmanager
    def registry(self):
        require(not self.state.is_symlink(), t("unsafe_path", path=self.state))
        self.state.mkdir(exist_ok=True)
        with locked(managed_path(self.state, "registry.lock")):
            path = managed_path(self.state, "registry.json")
            data = json.loads(read_text(path)) if path.exists() else {"version": 1, "tasks": {}}
            require(isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("tasks"), dict),
                    t("registry_invalid", path=path))
            before = json.dumps(data, sort_keys=True)
            yield data
            if json.dumps(data, sort_keys=True) != before:
                atomic_json(path, data)

    def peek_tasks(self):
        """Unlocked read for planning a fetch; the locked read decides everything else."""
        try:
            return json.loads(read_text(self.state / "registry.json")).get("tasks", {})
        except (OSError, ValueError, AttributeError):
            return {}

    def document(self, task_id, policy=None):
        return (policy or self.policy).tasks + "/" + task_id + ".md"

    def policy_at(self, ref):
        for path in POLICY_PATHS:
            result = git(self.root, "show", ref + ":" + path, check=False)
            if result.returncode == 0:
                return load_policy(result.stdout, path)
        return None

    def owned(self, data, task_id, owner):
        record = data["tasks"].get(task_id)
        require(record, t("task_unknown", id=task_id))
        require(record["owner"] == owner, t("owner_mismatch"))
        require(record["status"] not in TERMINAL, t("task_terminal", id=task_id, status=record["status"]))
        worktree = (self.anchor / record["worktree"]).resolve()
        require(worktree == self.root.resolve(), t("wrong_worktree", path=worktree))
        require(git(self.root, "branch", "--show-current") == record["branch"],
                t("wrong_branch", branch=record["branch"]))
        return record

    def metadata_matches(self, record, metadata):
        for key in ("id", "owner", "branch", "target", "scope", "depends_on"):
            require(metadata[key] == record[key], t("metadata_differs", key=key))

        require(declared_shared_paths(metadata) == declared_shared_paths(record),
                t("metadata_differs", key="shared_paths"))

    # Diffs ----------------------------------------------------------------------------------------------------

    def merge_base(self, first, second):
        result = git(self.root, "merge-base", first, second, check=False)
        return result.stdout.strip() if result.returncode == 0 else ""

    def effective_base(self, record, head="HEAD"):
        """The commit the task's own diff starts from, so merging or rebasing onto the target stays in scope.

        Before integration this is merge-base(HEAD, target). After a merge commit brought HEAD into the target,
        it is the merge-base with the target commit just before that merge. After a fast-forward the target's
        history is the task's own, so the last base seen before integration (`last_base`, saved by check,
        prepare-close and sync) is used. Anything else falls back to the recorded base.
        """
        base, target = record["base_oid"], record["target"]
        head = git(self.root, "rev-parse", head)
        candidate = ""
        if ancestor(self.root, head, target):
            chain = git(self.root, "rev-list", "--first-parent", target, "^" + base).split()
            low, high = 0, len(chain) - 1
            while low < high:  # Containing HEAD is monotonic along the first-parent chain.
                middle = (low + high + 1) // 2
                if ancestor(self.root, head, chain[middle]):
                    low = middle
                else:
                    high = middle - 1
            if chain and chain[low] != head:
                parent = git(self.root, "rev-parse", "--verify", "-q", chain[low] + "^1", check=False).stdout.strip()
                candidate = self.merge_base(head, parent) if parent else ""
            else:
                last = record.get("last_base", "")
                candidate = last if last and ancestor(self.root, last, head) else ""
        else:
            candidate = self.merge_base(head, target)
        if candidate and candidate != head and ancestor(self.root, base, candidate):
            return candidate
        return base

    def changed_paths(self, base):
        names = set(split0(git(self.root, "diff", "--no-renames", "--name-only", "-z", base)))
        names.update(split0(git(self.root, "ls-files", "--others", "--exclude-standard", "-z")))
        return names

    def task_paths(self, record, base, head):
        document = self.document(record["id"])
        return [name for name in split0(git(self.root, "diff", "--no-renames", "--name-only", "-z", base, head))
                if name != document]

    def remember_base(self, record, base, head="HEAD"):
        """Keep the latest pre-integration base: after a fast-forward it can no longer be derived."""
        if not ancestor(self.root, head, record["target"]):
            record["last_base"] = base

    def assessment(self, record, changed, policy):
        """The base policy and the current policy can independently raise the minimum."""
        original = self.policy_at(record["base_oid"])
        policies = [rule for rule in (original, policy) if rule]
        level = highest_mode(record.get("mode", "STANDARD"))
        triggered = []
        for path in sorted(set(record["scope"]) | set(changed)):
            floor = highest_mode(*(rule.path_mode(path) for rule in policies))
            if floor != "LIGHT":
                triggered.append(path)
                level = highest_mode(level, floor)
        return level, triggered

    def check_architecture(self, decision, changed, policy, ref=None):
        if not decision.startswith("updated:"):
            return
        for name in changed:
            if not under(name, policy.architecture) or not name.lower().endswith(".md"):
                continue
            if ref:
                entry = git(self.root, "--literal-pathspecs", "ls-tree", "-z", ref, "--", name)
                if entry.startswith(("100644 blob ", "100755 blob ")):
                    return
            elif managed_path(self.root, name).is_file():
                return
        raise ValueError(t("architecture_no_change", path=policy.architecture))

    def check_prepared(self, record, changed, policy, ref=None):
        if "prepared_mode" not in record:  # Existing reservations prepared by older helpers.
            return
        level, _ = self.assessment(record, changed, policy)
        require(highest_mode(level, record["prepared_mode"]) == record["prepared_mode"],
                t("late_risk", mode=level))
        self.check_architecture(record["architecture"], changed, policy, ref)

    def scope_check(self, record):
        # --no-renames: a rename also removes its old path, so both sides must belong to this task.
        base = self.effective_base(record)
        allowed = record["scope"] + [self.document(record["id"])]
        changed = self.changed_paths(base)
        outside = sorted(p for p in changed if not any(under(p, s) for s in allowed))
        shown = ", ".join(outside[:20]) + (" …" if len(outside) > 20 else "")
        require(not outside, t("outside_scope", paths=shown))
        self.remember_base(record, base)
        changed.discard(self.document(record["id"]))
        if record["status"] == "closing":
            self.check_prepared(record, changed, self.policy)
        return changed

    def content_matches(self, head, commit, paths):
        return bool(paths) and git(self.root, "diff", "--quiet", head, commit, "--", *literal(paths),
                                   check=False).returncode == 0

    def find_content_integration(self, record, head):
        """Find a target commit carrying exactly the task's file contents (squash, rebase or cherry-pick)."""
        base = self.effective_base(record, head)
        paths = self.task_paths(record, base, head)
        if not paths:
            return None
        document = self.document(record["id"])
        candidates = git(self.root, "rev-list", "--max-count=200", base + ".." + record["target"], "--",
                         *literal(paths))
        for commit in candidates.split():
            if self.content_matches(head, commit, paths) and not exists_at(self.root, commit, document):
                return commit
        return None

    # Markdown policy --------------------------------------------------------------------------------------------

    def documents(self, ref=None, staged=False):
        """Validate the Markdown policy of a snapshot; returns warnings, raises on enforced problems."""
        if ref:
            names = split0(git(self.root, "ls-tree", "-r", "--name-only", "-z", ref))
            prefix = ref + ":"
        elif staged:
            names = split0(git(self.root, "ls-files", "-z"))
            prefix = ":"
        else:
            names = [name for name in split0(git(self.root, "ls-files", "--cached", "--others",
                                                 "--exclude-standard", "-z")) if (self.root / name).is_file()]
            prefix = None
        present = set(names)

        def read(items):
            if prefix is None:  # Scanning only: undecodable bytes must not hide which file is checked.
                return {item: read_text(self.root / item, errors="replace") for item in items}
            return read_blobs(self.root, prefix, items)

        policy_path = next((path for path in POLICY_PATHS if path in present), None)
        require(policy_path, t("policy_missing_snapshot", paths=" | ".join(POLICY_PATHS)))
        policy = load_policy(read([policy_path])[policy_path], policy_path)
        overview = policy.architecture + "/overview.md"
        require(overview in present, t("overview_missing", path=overview))
        tasks, checked, problems, protected = [], [], [], set()
        if policy.mode != "off":
            problems.extend(t("required_missing", path=name) for name in policy.required if name not in present)
        for name in sorted(present):
            if not name.lower().endswith(".md") or any(under(name, folder) for folder in VENDORED_DIRS):
                continue
            task = under(name, policy.tasks)
            if task or under(name, policy.architecture):
                protected.add(name)
            if task:
                tasks.append(name)
            if policy.mode == "off":
                continue
            legacy = policy.is_legacy(name)
            if not (task or legacy or under(name, policy.architecture) or policy.allows(name)):
                problems.append(t("markdown_outside", path=name))
            elif not legacy and name not in tasks:
                checked.append(name)
        if prefix is None:
            for name in protected:
                managed_path(self.root, name)
        contents = read(sorted(protected | set(checked)))
        for name in sorted(protected):
            check_credentials(contents[name], name)
        branches, owners = {}, {}
        for name in tasks:
            try:
                metadata, _ = parse_task(contents[name])
            except ValueError as exc:
                raise ValueError(t("task_invalid", path=name, error=exc)) from None
            require(name == policy.tasks + "/" + metadata["id"] + ".md", t("task_filename", path=name))
            require(metadata["branch"] not in branches, t("shared_branch", path=name))
            branches[metadata["branch"]] = name
            if metadata["status"] in ("in_progress", "review"):
                require(metadata["owner"] not in owners, t("owner_many", path=name))
                owners[metadata["owner"]] = name
            if policy.mode != "off" and not policy.is_legacy(name):
                checked.append(name)
        for name in checked:
            content = contents[name]
            if PERSONAL_PATH.search(content):
                problems.append(t("personal_path", path=name))
            for pattern in policy.forbidden:
                if pattern.search(content):
                    problems.append(t("forbidden_content", path=name, pattern=pattern.pattern))
        if problems and policy.mode == "enforce":
            raise ValueError("\n".join(problems))
        return problems

    # Status ---------------------------------------------------------------------------------------------------

    def worktree_state(self, record, entries):
        """Only a missing path and matching Git evidence allow recovery."""
        path = Path(os.path.abspath(self.anchor / record["worktree"]))
        ref = "refs/heads/" + record["branch"]
        matches = [w for w in entries if w["worktree"] == str(path) or w.get("branch") == ref]
        exact = (len(matches) == 1 and matches[0]["worktree"] == str(path)
                 and matches[0].get("branch") == ref)
        require(path.resolve() == path, t("worktree_mismatch"))
        try:
            path.lstat()
        except FileNotFoundError:
            if not matches:
                return "missing"
            require(exact and "prunable" in matches[0] and "locked" not in matches[0],
                    t("worktree_mismatch"))
            return "prunable"
        require(exact and path.is_dir() and not path.is_symlink(), t("worktree_mismatch"))
        return "present"

    def release_stale(self, args, data):
        record = data["tasks"].get(args.id)
        require(record and record["id"] == args.id, t("task_unknown", id=args.id))
        require(record["owner"] == args.owner, t("owner_mismatch"))
        require(record["status"] in OPEN + ("closing",),
                t("task_terminal", id=args.id, status=record["status"]))
        require(args.reason.strip(), t("reason_required"))
        state = self.worktree_state(record, worktrees(self.root))
        require(state != "present", t("worktree_present"))
        released = dict(record, status="released", previous_status=record["status"],
                        release_reason=args.reason.strip(), released_at=now())
        if args.dry_run:
            return dict(public(released), dry_run=True)
        add_event(released, "release-stale", owner=args.owner, reason=args.reason.strip(), worktree_state=state)
        data["tasks"][args.id] = released
        return public(released)

    def status(self, data, show_all=False):
        result = {"version": __version__, "tasks": {}, "reviews": data.get("reviews", {}),
                  "unregistered_tasks": [], "problems": [], "hidden_terminal": 0}
        entries = worktrees(self.root)
        for task_id, record in sorted(data["tasks"].items()):
            if record["status"] in TERMINAL and not show_all:
                result["hidden_terminal"] += 1
                continue
            entry = json.loads(json.dumps(record if show_all else public(record)))
            if record["status"] not in TERMINAL:
                try:
                    state = self.worktree_state(record, entries)
                    if state != "present":
                        entry.update(problem=t("sync_missing_worktree", id=task_id),
                                     worktree_state=state, can_release=True)
                except (ValueError, OSError, RuntimeError) as exc:
                    entry.update(problem=str(exc), can_release=False)
            if record["status"] not in TERMINAL + ("closing",) and "problem" not in entry:
                worktree = self.anchor / record["worktree"]
                try:
                    policy = policy_in(worktree) or self.policy
                    path = worktree / self.document(task_id, policy) if policy else None
                    if path is None or not path.is_file():
                        entry.update(problem=t("document_missing", path=path), can_release=False)
                    else:
                        metadata, _ = parse_task(read_text(path))
                        self.metadata_matches(record, metadata)
                        entry["status"] = metadata["status"]
                except (ValueError, OSError, AttributeError) as exc:
                    entry["problem"] = str(exc)
            result["tasks"][task_id] = entry
        if self.policy:
            known = {key.casefold() for key in data["tasks"]}
            for path in sorted((self.root / self.policy.tasks).glob("*.md")):
                try:
                    metadata, _ = parse_task(read_text(path))
                except (ValueError, OSError) as exc:
                    result["problems"].append(path.name + ": " + str(exc))
                    continue
                if metadata["id"].casefold() not in known:
                    result["unregistered_tasks"].append(metadata)
        return result

    # Start and adopt ----------------------------------------------------------------------------------------------

    def require_shared_files(self, base_oid, paths):
        if not paths:
            return
        require(re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base_oid), t("invalid_base"))
        entries = git(self.root, "--literal-pathspecs", "ls-tree", "-z", "--full-tree", base_oid, "--", *paths)
        regular_files = set()
        for entry in entries.split("\0")[:-1]:
            header, path = entry.split("\t", 1)
            mode, kind, _ = header.split()
            if kind == "blob" and mode in {"100644", "100755"}:
                regular_files.add(path)
        for path in paths:
            require(path in regular_files,
                    t("shared_file", path=path))

    def held_shared_files(self, record):
        try:
            paths = declared_shared_paths(record)
            if paths:
                self.require_shared_files(record["base_oid"], paths)
            return set(paths)
        except (ValueError, KeyError, TypeError, OSError):
            # An invalid declaration grants no exception to the existing scope lock.
            return set()

    def target_keys(self, target):
        """Recognize a local target and its upstream even before tracking is configured."""
        if target.startswith("refs/remotes/"):
            return {target}
        require(target.startswith("refs/heads/"), t("target_named"))
        name = target.removeprefix("refs/heads/")
        upstream = git(self.root, "for-each-ref", "--format=%(refname)%00%(upstream)", target)
        keys = {target, "refs/remotes/origin/" + name}
        for line in upstream.splitlines():
            ref, _, tracking = line.partition("\0")
            if ref == target and tracking:
                keys.add(tracking)
        return keys

    def check_reservations(self, records, owner, branch, target, scopes, shared_paths):
        targets = self.target_keys(target)
        for other in records:
            if other["status"] in TERMINAL:
                continue
            if other["status"] != "closing":  # A closing task has no active writer any more.
                require(other["owner"] != owner, t("owner_busy", owner=owner, id=other["id"]))
            require(other["branch"] != branch, t("branch_taken", branch=branch, id=other["id"]))
            pairs = [(a, b) for a in scopes for b in other["scope"] if under(a, b) or under(b, a)]
            if not pairs or targets.isdisjoint(self.target_keys(other["target"])):
                continue
            consent = shared_paths & self.held_shared_files(other) if shared_paths else set()
            conflicts = [f"{a} ↔ {b}" for a, b in pairs if a != b or a not in consent]
            require(not conflicts, t("scope_taken", id=other["id"], paths=", ".join(conflicts)))

    def remote_branch(self, branch):
        for remote in git(self.root, "remote").splitlines():
            ref = "refs/remotes/" + remote + "/" + branch
            if git(self.root, "show-ref", "--verify", "-q", ref, check=False).returncode == 0:
                return remote
        return ""

    def task_body(self, policy, ref, args, mode):
        text = ""
        if policy.template:
            if ref:
                result = git(self.root, "show", ref + ":" + policy.template, check=False)
                text = result.stdout if result.returncode == 0 else ""
            elif (self.root / policy.template).is_file():
                text = read_text(managed_path(self.root, policy.template))
        if not text and mode == "LIGHT":
            return "\n# " + args.title.strip() + "\n\n- [ ] " + PLACEHOLDER + "\n"
        if not text and mode == "STRICT":
            prompt = ("Kiểm tra một trường hợp biên có thể bác bỏ cam kết quan trọng nhất. "
                      "Ghi kết quả thực tế và giới hạn của bằng chứng." if policy.language == "vi" else
                      "Test a boundary case that could disprove the most important claim. "
                      "Record the observed result and the limits of the evidence.")
            text = TEMPLATES[policy.language] + "\n" + PLACEHOLDER + ": " + prompt + "\n"
        text = text or TEMPLATES[policy.language]
        return text.replace("{title}", args.title.strip()).replace("{id}", args.id)

    def start(self, args, data):
        adopt = args.command == "adopt"
        identifier(args.id)
        identifier(args.owner)
        require(args.title.strip(), t("title_required"))
        scopes = sorted(set(scope_path(item) for item in args.scope))
        base_oid = git(self.root, "rev-parse", "--verify", args.base + "^{commit}")
        shared = normalize_shared_paths(args.shared_path, scopes)
        self.require_shared_files(base_oid, shared)
        target = git(self.root, "rev-parse", "--symbolic-full-name", args.target or args.base)
        require(target.startswith(("refs/heads/", "refs/remotes/")), t("target_named"))
        git(self.root, "rev-parse", "--verify", target + "^{commit}")
        for dependency in args.depends_on:
            identifier(dependency)
            previous = data["tasks"].get(dependency)
            require(previous and previous["status"] == "done", t("dependency_open", id=dependency))
            proof = previous["head"] if previous.get("integration", "ancestry") == "ancestry" \
                else previous["integrated_at"]
            require(ancestor(self.root, proof, base_oid), t("dependency_base", id=dependency))
        if adopt:
            policy = self.policy
            require(ancestor(self.root, base_oid, "HEAD"), t("adopt_base"))
            # A base newer than the fork point would hide the branch's earlier commits from the scope check.
            fork = self.merge_base("HEAD", target)
            require(fork and ancestor(self.root, base_oid, fork), t("adopt_fork", target=short(target)))
            branch = git(self.root, "branch", "--show-current")
            require(branch, t("detached"))
        else:
            # The new worktree is checked out from the base, so the base's policy governs it.
            policy = self.policy_at(base_oid)
            require(policy, t("base_policy"))
            kind = args.kind or policy.default_kind
            require(kind in policy.kinds, t("kind_invalid", kind=kind, kinds=", ".join(policy.kinds)))
            branch = kind + "/" + args.id
            require(git(self.root, "check-ref-format", "--branch", branch, check=False).returncode == 0,
                    t("branch_invalid", branch=branch))
        require(target != "refs/heads/" + branch, t("self_target"))
        require(args.id.casefold() not in {key.casefold() for key in data["tasks"]}, t("id_used", id=args.id))
        self.check_reservations(data["tasks"].values(), args.owner, branch, target, scopes, set(shared))
        destination = self.root if adopt else self.anchor / ".local" / "worktrees" / args.id
        relative = Path(os.path.relpath(str(destination), str(self.anchor))).as_posix()
        for record in data["tasks"].values():
            require(record["status"] in TERMINAL or record["worktree"] != relative, t("worktree_taken"))
        document = self.document(args.id, policy)
        metadata = {"id": args.id, "title": args.title.strip(), "owner": args.owner, "branch": branch,
                    "target": target, "status": "in_progress", "scope": scopes, "depends_on": args.depends_on,
                    "validation": "", "architecture": ""}
        if shared:
            metadata["shared_paths"] = shared
        path = managed_path(destination, document)
        inherited = None
        if adopt and path.exists():
            metadata, inherited = parse_task(read_text(path))
            require(declared_shared_paths(metadata) == shared, t("adopt_differs", key="shared_paths"))
            if metadata["status"] in ("backlog", "ready") and not metadata["owner"]:
                metadata.update(owner=args.owner, status="in_progress")
            for key, expected in (("id", args.id), ("owner", args.owner), ("branch", branch), ("target", target),
                                  ("scope", scopes), ("depends_on", args.depends_on)):
                require(metadata[key] == expected, t("adopt_differs", key=key))
        elif not adopt:
            require(not destination.exists() and not destination.is_symlink(), t("path_exists", path=relative))
            require(not (self.anchor / ".local").is_symlink() and not destination.parent.is_symlink(),
                    t("symlink_path"))
            require(git(self.anchor, "check-ignore", "-q", ".local/worktrees/" + args.id, check=False).returncode == 0,
                    t("ignore_needed", pattern=".local/worktrees/"))
            require(git(self.root, "show-ref", "--verify", "-q", "refs/heads/" + branch, check=False).returncode,
                    t("branch_exists", branch=branch))
            remote = self.remote_branch(branch)
            require(not remote, t("branch_remote", branch=branch, remote=remote))
            # A checkout with a linked parent could redirect the new record outside the repository.
            parents = [item.as_posix() for item in PurePosixPath(document).parents if item.parts]
            entries = git(self.root, "--literal-pathspecs", "ls-tree", "-z", base_oid, "--", *parents)
            for item in split0(entries):
                mode, name = item.split("\t", 1)
                if name in parents:
                    require(mode.startswith("040000 tree "), t("unsafe_path", path=name))
            # Claim a versioned backlog/ready task without discarding its acceptance criteria.
            existing = git(self.root, "show", base_oid + ":" + document, check=False)
            if existing.returncode == 0:
                previous, inherited = parse_task(existing.stdout)
                require(previous["status"] in ("backlog", "ready") and previous["owner"] in ("", args.owner),
                        t("base_task_busy"))
                for key in ("id", "branch", "target", "scope", "depends_on"):
                    require(previous[key] == metadata[key], t("base_task_differs", key=key))
                require(declared_shared_paths(previous) == shared, t("base_task_differs", key="shared_paths"))
                metadata = dict(previous, owner=args.owner, status="in_progress")
        declared = metadata.get("mode", args.mode or "STANDARD")
        requested = highest_mode(declared, args.mode or declared)
        inherited_paths = self.changed_paths(base_oid) if adopt else set()
        level, triggers = self.assessment(dict(metadata, mode=requested, base_oid=base_oid), inherited_paths, policy)
        metadata["mode"] = level
        if level == "STRICT":
            for key in STRICT_FIELDS:
                metadata.setdefault(key, "")
        body = inherited if inherited is not None else self.task_body(policy, None if adopt else base_oid, args, level)
        text = task_text(metadata, body)
        check_credentials(text, "task")
        if not adopt:
            git(self.root, "worktree", "add", "-b", branch, str(destination), base_oid)
            path = managed_path(destination, document)
        if inherited is not None:
            write_text(path, text)
        elif not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            write_text(path, text, mode="x")
        record = dict(metadata, worktree=relative, base=args.base, base_oid=base_oid, created_at=now())
        add_event(record, args.command, owner=args.owner)
        data["tasks"][args.id] = record
        return dict(public(record), path=str(destination), document=document, risk_paths=triggers)

    # Scope, ownership and closing ----------------------------------------------------------------------------------

    def extend(self, args, data):
        """Add paths under the registry lock. Keep all existing reservations and sharing decisions."""
        record = self.owned(data, args.id, args.owner)
        require(record["status"] != "closing", t("already_closing", id=args.id))
        path = managed_path(self.root, self.document(args.id))
        metadata, body = parse_task(read_text(path))
        self.metadata_matches(record, metadata)
        added = sorted({scope_path(item) for item in args.scope} - set(record["scope"]))
        scopes = sorted(record["scope"] + added)
        shared = normalize_shared_paths(declared_shared_paths(record), scopes)
        others = (other for key, other in data["tasks"].items() if key != args.id)
        self.check_reservations(others, args.owner, record["branch"], record["target"], scopes, set(shared))
        proposed = dict(record, scope=scopes)
        changed = self.scope_check(proposed)
        level, triggers = self.assessment(proposed, changed, self.policy)
        level = highest_mode(level, metadata.get("mode", level))
        if added:
            metadata.update(scope=scopes, mode=level)
            if metadata["status"] == "review":
                metadata["status"] = "in_progress"
            if level == "STRICT":
                for key in STRICT_FIELDS:
                    metadata.setdefault(key, "")
            text = task_text(metadata, body)
            check_credentials(text, "task")
            write_text(path, text)
            record.update(scope=scopes, mode=level, status=metadata["status"])
            add_event(record, "extend", owner=args.owner, added=added, mode=level)
        return dict(public(record), added=added, risk_paths=triggers, mode=level)

    def handoff(self, args, data):
        record = self.owned(data, args.id, args.from_owner)
        require(record["status"] != "closing", t("handoff_closing"))
        identifier(args.to_owner)
        for other in data["tasks"].values():
            if other["id"] != args.id and other["status"] not in TERMINAL + ("closing",):
                require(other["owner"] != args.to_owner, t("owner_busy", owner=args.to_owner, id=other["id"]))
        path = managed_path(self.root, self.document(args.id))
        metadata, body = parse_task(read_text(path))
        self.metadata_matches(record, metadata)
        metadata["owner"] = args.to_owner
        write_text(path, task_text(metadata, body))
        record["owner"] = args.to_owner
        add_event(record, "handoff", owner=args.from_owner, to=args.to_owner)
        return public(record)

    def pr_description(self, record, metadata, body, level):
        lines = body.strip().splitlines()
        if lines and lines[0].strip() == "# " + metadata["title"].strip():
            lines = lines[1:]
        section = "\n\n" + t("mode_info", mode=level)
        if level == "STRICT":
            for key in STRICT_FIELDS:
                section += "\n\n## " + t("pr_" + key) + "\n\n" + metadata[key].strip()
        target = record["target"].replace("refs/heads/", "").replace("refs/remotes/", "")
        return ("# " + metadata["title"].strip() + "\n\n" + "\n".join(lines).strip() + "\n\n## "
                + t("pr_validation") + "\n\n" + metadata["validation"].strip() + "\n\n## " + t("pr_architecture")
                + "\n\n" + metadata["architecture"].strip() + section + "\n\n---\n"
                + t("pr_footer", id=record["id"], branch=record["branch"], target=target) + "\n")

    def save_pr_description(self, task_id, text):
        """Keep the PR/MR text as ignored local evidence in the main checkout; return its path or None."""
        relative = ".local/agent-runs/" + task_id + "/pr-description.md"
        if git(self.anchor, "check-ignore", "-q", relative, check=False).returncode or \
                (self.anchor / ".local").is_symlink():
            return None
        try:
            path = managed_path(self.anchor, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            write_text(path, text, mode="x")
        except (ValueError, OSError):
            return None  # The caller returns the text instead; the record is still intact at this point.
        return str(path)

    def prepare_close(self, args, data):
        record = self.owned(data, args.id, args.owner)
        require(record["status"] != "closing", t("already_closing", id=args.id))
        changed = self.scope_check(record)
        warnings = self.documents()
        path = managed_path(self.root, self.document(args.id))
        require(path.is_file(), t("document_missing", path=self.document(args.id)))
        metadata, body = parse_task(read_text(path))
        self.metadata_matches(record, metadata)
        require(metadata["status"] == "review", t("needs_review"))
        visible = strip_fences(body)
        require(CHECKED.search(visible) and not UNCHECKED.search(visible), t("criteria_incomplete"))
        require(PLACEHOLDER not in visible, t("placeholders_left", marker=PLACEHOLDER))
        require(metadata["validation"].strip(), t("validation_missing"))
        require(re.fullmatch(r"(?:updated|unchanged): \S.*", metadata["architecture"], re.S),
                t("architecture_format"))
        self.check_architecture(metadata["architecture"], changed, self.policy)
        level, _ = self.assessment(record, changed, self.policy)
        level = highest_mode(level, metadata.get("mode", level))
        if level == "STRICT":
            strict_evidence(metadata)
            record.update({key: metadata[key] for key in STRICT_FIELDS})
        record["prepared_mode"] = level
        description = self.pr_description(record, metadata, body, level)
        check_credentials(description, "review")
        saved = self.save_pr_description(args.id, description)  # Before the record is deleted.
        record.update(status="closing", validation=metadata["validation"], architecture=metadata["architecture"],
                      prepared_at=now())
        add_event(record, "prepare-close", owner=args.owner)
        path.unlink()
        output = public(record)
        output.update({"pr_description": saved} if saved else {"pr_description_text": description})
        if warnings:
            output["warnings"] = warnings
        return output

    def close(self, args, data):
        record = self.owned(data, args.id, args.owner)
        require(record["status"] == "closing", t("prepare_first"))
        require(not args.manual or args.merged_as, t("manual_needs_commit"))
        # Explicit --untracked-files: a user's status.showUntrackedFiles=no must not hide uncommitted work.
        require(not git(self.root, "status", "--porcelain", "--untracked-files=all"), t("worktree_dirty"))
        head = git(self.root, "rev-parse", "HEAD")
        target = record["target"]
        refs = [head, target]
        if args.merged_as:
            commit = git(self.root, "rev-parse", "--verify", args.merged_as + "^{commit}")
            require(ancestor(self.root, commit, target), t("merged_as_off_target", commit=commit[:12], target=target))
            paths = self.task_paths(record, self.effective_base(record, head), head)
            method = "content" if self.content_matches(head, commit, paths) else "manual"
            require(method == "content" or args.manual, t("merged_as_mismatch", commit=commit[:12]))
            integrated = commit
            refs.append(commit)
        else:
            require(ancestor(self.root, head, target), t("not_integrated"))
            integrated, method = git(self.root, "rev-parse", target), "ancestry"
        self.scope_check(record)
        for ref in refs:
            require(not exists_at(self.root, ref, self.document(args.id)), t("document_on_ref", ref=ref))
        self.documents(ref=head)
        record.update(status="done", head=head, integrated_at=integrated, integration=method, closed_at=now())
        add_event(record, "close", owner=args.owner, integration=method)
        return public(record)

    def cancel(self, args, data, report):
        record = data["tasks"].get(args.id)
        require(record, t("task_unknown", id=args.id))
        require(record["owner"] == args.owner, t("owner_mismatch"))
        require(record["status"] not in TERMINAL, t("task_terminal", id=args.id, status=record["status"]))
        require(args.reason.strip(), t("reason_required"))
        record.update(status="cancelled", reason=args.reason.strip(), closed_at=now())
        add_event(record, "cancel", owner=args.owner, reason=args.reason.strip())
        worktree = self.anchor / record["worktree"]
        if args.prune and worktree.is_dir() and worktree.resolve() != self.anchor.resolve():
            try:
                self.worktree_state(record, worktrees(self.root))
            except (ValueError, RuntimeError, OSError):
                # Cancellation releases the reservation even if cleanup is unsafe.
                report["warnings"].append(t("prune_off_branch", id=record["id"], branch=record["branch"]))
            else:
                policy = policy_in(worktree) or self.policy
                self.prune(record, worktree, report, policy.disposable if policy else set(DEFAULT_DISPOSABLE))
        report["task"] = public(record)
        return report

    # Sync after web merges ----------------------------------------------------------------------------------------

    def sync_remotes(self, tasks):
        remotes = set(git(self.anchor, "remote").splitlines())
        wanted = set()
        for record in tasks.values():
            if not isinstance(record, dict) or record.get("status") in TERMINAL:
                continue
            target = record.get("target", "")
            if target.startswith("refs/remotes/"):
                rest = target[len("refs/remotes/"):]
                wanted.update(remote for remote in remotes if rest.startswith(remote + "/"))
            elif target.startswith("refs/heads/"):
                name = "branch." + target[len("refs/heads/"):] + ".remote"
                remote = git(self.anchor, "config", "--get", name, check=False).stdout.strip()
                if remote in remotes:
                    wanted.add(remote)
        return wanted

    def fetch(self, remotes):
        """Fetch before taking the registry lock so a slow remote never blocks other agents."""
        command = ["git", "-C", str(self.anchor), "fetch", "--prune", "--quiet"]
        if remotes:
            command += ["--multiple", *sorted(remotes)]
        try:
            result = subprocess.run(command, text=True, encoding="utf-8", errors="replace", capture_output=True,
                                    timeout=120, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        except subprocess.TimeoutExpired:
            return t("fetch_timeout")
        return t("fetch_failed", error=result.stderr.strip() or "?") if result.returncode else ""

    def sync(self, args, data, report):
        """Close tasks whose commits reached their target (for example a PR/MR merged on the web)."""
        synced = set()
        entries = worktrees(self.root)
        for task_id, record in sorted(data["tasks"].items()):
            try:
                if record["status"] in TERMINAL:
                    continue
                require(record["id"] == task_id and record["owner"] and record["target"],
                        t("registry_invalid", path=self.state))
                state = self.worktree_state(record, entries)
                if state == "present":
                    self.sync_task(args, data, report, task_id, record, synced)
                    continue
                if state == "missing" and record["status"] == "closing":
                    try:
                        self.close_missing(record, args.dry_run, report, synced)
                        continue
                    except (ValueError, OSError) as exc:
                        report["warnings"].append(t("sync_close_failed", id=task_id, error=exc))
                report["missing"].append(dict(id=task_id, owner=record["owner"], status=record["status"],
                                              target=record["target"], branch=record["branch"], worktree_state=state))
            except (ValueError, OSError, KeyError, TypeError, RuntimeError) as exc:
                report["warnings"].append(t("sync_skipped", id=task_id, error=exc))
        return report

    def close_missing(self, record, dry_run, report, synced):
        """A removed checkout has no index to verify. Require ancestry and immutable Git evidence."""
        ref = "refs/heads/" + record["branch"]
        head = git(self.root, "rev-parse", "--verify", ref + "^{commit}")
        base = record["base_oid"]
        require(head != base and ancestor(self.root, base, head), t("missing_proof"))
        target = record["target"]
        if target not in synced:
            self.fast_forward(target, report, dry_run)
            synced.add(target)
        integrated = git(self.root, "rev-parse", "--verify", target + "^{commit}")
        require(ancestor(self.root, head, integrated), t("not_integrated"))
        policy = self.policy_at(head)
        require(policy, t("base_policy"))
        self.documents(ref=head)
        document = self.document(record["id"], policy)
        for oid in (head, integrated):
            require(not exists_at(self.root, oid, document), t("document_on_ref", ref=oid))
        # Never infer a new base from the target after the checkout is gone.
        paths = split0(git(self.root, "diff", "--no-renames", "--name-only", "-z", base, head))
        outside = [name for name in paths if name != document
                   and not any(under(name, scope) for scope in record["scope"])]
        require(not outside, t("outside_scope", paths=", ".join(outside[:20])))
        self.check_prepared(record, set(paths) - {document}, policy, ref=head)
        require(self.worktree_state(record, worktrees(self.root)) == "missing"
                and git(self.root, "rev-parse", "--verify", ref) == head
                and git(self.root, "rev-parse", "--verify", target) == integrated, t("missing_proof"))
        entry = dict(id=record["id"], target=target, integration="ancestry")
        if dry_run:
            entry["dry_run"] = True
        else:
            record.update(status="done", head=head, integrated_at=integrated, integration="ancestry", closed_at=now())
            add_event(record, "close", owner=record["owner"], integration="ancestry", worktree_state="missing")
        report["closed"].append(entry)

    def sync_task(self, args, data, report, task_id, record, synced):
        worktree = self.anchor / record["worktree"]
        target = record["target"]
        require(git(self.anchor, "rev-parse", "--verify", "-q", target + "^{commit}", check=False).returncode == 0,
                t("sync_target_gone", target=target))
        if target not in synced:
            synced.add(target)
            self.fast_forward(target, report, args.dry_run)
        flow = Workflow(worktree)
        head = git(worktree, "rev-parse", "HEAD")
        merged = head != record["base_oid"] and ancestor(self.anchor, head, target)
        if record["status"] != "closing":
            if merged:
                report["warnings"].append(t("sync_merged_open", id=task_id))
            return
        commit = None if merged or not flow.policy.detect_squash else flow.find_content_integration(record, head)
        if not merged and not commit:
            if not args.dry_run:
                flow.remember_base(record, flow.effective_base(record, head), head)
            report["pending"].append({"id": task_id, "reason": self.pending_reason(flow, record, head)})
            return
        entry = {"id": task_id, "target": target, "integration": "ancestry" if merged else "content"}
        if args.dry_run:
            entry["dry_run"] = True
            data = {"tasks": {task_id: deepcopy(record)}}
        try:
            # Same checks as `close`: clean worktree, scope, integration proof, task record absent.
            flow.close(argparse.Namespace(command="close", id=task_id, owner=record["owner"],
                                          merged_as=None if merged else commit, manual=False), data)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            report["warnings"].append(t("sync_close_failed", id=task_id, error=exc))
            return
        report["closed"].append(entry)
        if args.prune and not args.dry_run:
            self.prune(record, worktree, report, flow.policy.disposable)

    def fast_forward(self, target, report, dry_run):
        """Move a local target branch to its upstream when PRs/MRs were merged remotely; fast-forward only."""
        if not target.startswith("refs/heads/"):
            return
        branch = target[len("refs/heads/"):]
        upstream = git(self.anchor, "rev-parse", "--symbolic-full-name", branch + "@{upstream}",
                       check=False).stdout.strip()
        remote = git(self.anchor, "rev-parse", "--verify", "-q", upstream + "^{commit}",
                     check=False).stdout.strip() if upstream else ""
        local = git(self.anchor, "rev-parse", target, check=False).stdout.strip()
        if not remote or not local or local == remote or ancestor(self.anchor, remote, local):
            return
        if not ancestor(self.anchor, local, remote):
            report["warnings"].append(t("ff_diverged", branch=branch, upstream=upstream))
            return
        checked_out = next((w["worktree"] for w in worktrees(self.anchor) if w.get("branch") == target), None)
        if checked_out and git(checked_out, "status", "--porcelain", "--untracked-files=all"):
            report["warnings"].append(t("ff_dirty", branch=branch))
            return
        if not dry_run:
            result = (git(checked_out, "merge", "--ff-only", "--quiet", upstream, check=False) if checked_out
                      else git(self.anchor, "fetch", "--quiet", ".", upstream + ":" + target, check=False))
            if result.returncode:
                report["warnings"].append(t("ff_failed", branch=branch, error=result.stderr.strip()))
                return
        report["fast_forwarded"].append({"branch": branch, "to": upstream, "dry_run": dry_run})

    def pending_reason(self, flow, record, head):
        target, branch = record["target"], record["branch"]
        paths = flow.task_paths(record, flow.effective_base(record, head), head)
        if flow.content_matches(head, target, paths):
            return t("pending_squash")
        upstream = git(self.anchor, "rev-parse", "--symbolic-full-name", branch + "@{upstream}",
                       check=False).stdout.strip()
        if not upstream:
            return t("pending_branch", branch=branch, target=target)
        remote = git(self.anchor, "rev-parse", "--verify", "-q", upstream + "^{commit}", check=False).stdout.strip()
        if not remote:
            return t("pending_deleted", upstream=upstream)
        unpushed = git(self.anchor, "rev-list", "--count", remote + ".." + head)
        if unpushed != "0":
            return t("pending_unpushed", count=unpushed, upstream=upstream)
        return t("pending_merge", upstream=upstream, target=target)

    def local_files(self, worktree, disposable):
        """Paths a removal would lose: changes, untracked files (whatever status.showUntrackedFiles says) and
        ignored files other than rebuildable caches."""
        found = [line[3:] for line in git(worktree, "status", "--porcelain", "--untracked-files=all").splitlines()]
        for line in git(worktree, "status", "--porcelain", "--ignored", "--untracked-files=normal").splitlines():
            name = line[3:].rstrip("/")
            if line.startswith("!! ") and not set(PurePosixPath(name).parts) & disposable:
                found.append(name)
        return found

    def remove_worktree(self, worktree):
        # Git's own cleanliness check in `worktree remove` honours status.showUntrackedFiles; pin it.
        return git(self.anchor, "-c", "status.showUntrackedFiles=all", "worktree", "remove", str(worktree),
                   check=False)

    def prune(self, record, worktree, report, disposable):
        """Remove a finished task's worktree and branch without force; keep anything that may hold work."""
        head = git(worktree, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
        if head != "refs/heads/" + record["branch"]:  # Detached or switched: commits could become unreachable.
            report["warnings"].append(t("prune_off_branch", id=record["id"], branch=record["branch"]))
            return
        kept = self.local_files(worktree, disposable)
        if kept:
            report["warnings"].append(t("prune_kept", id=record["id"], files=", ".join(kept[:5])))
            return
        removed = self.remove_worktree(worktree)
        if removed.returncode:
            report["warnings"].append(t("prune_failed", id=record["id"], error=removed.stderr.strip()))
            return
        deleted = git(self.anchor, "branch", "-d", record["branch"], check=False)
        report["pruned"].append({"id": record["id"], "worktree": record["worktree"],
                                 "branch": record["branch"] if deleted.returncode == 0 else None})
        if deleted.returncode:
            report["warnings"].append(t("prune_branch_kept", id=record["id"], branch=record["branch"]))

    # Read-only review worktrees ---------------------------------------------------------------------------------

    def review_open(self, args, data):
        identifier(args.id)
        if args.owner:
            identifier(args.owner)
        reviews = data.setdefault("reviews", {})
        require(args.id.casefold() not in {key.casefold() for key in reviews}, t("review_exists", id=args.id))
        oid = git(self.root, "rev-parse", "--verify", args.ref + "^{commit}")
        relative = ".local/reviews/" + args.id
        destination = self.anchor / relative
        require(not destination.exists() and not destination.is_symlink(), t("path_exists", path=relative))
        require(not (self.anchor / ".local").is_symlink() and not destination.parent.is_symlink(), t("symlink_path"))
        require(git(self.anchor, "check-ignore", "-q", relative, check=False).returncode == 0,
                t("ignore_needed", pattern=".local/reviews/"))
        git(self.anchor, "worktree", "add", "--detach", str(destination), oid)
        record = {"id": args.id, "ref": args.ref, "oid": oid, "worktree": relative, "created_at": now()}
        if args.owner:
            record["owner"] = args.owner
        reviews[args.id] = record
        return dict(record, path=str(destination))

    def review_close(self, args, data):
        reviews = data.get("reviews", {})
        record = reviews.get(args.id)
        require(record, t("review_unknown", id=args.id))
        worktree = self.anchor / record["worktree"]
        require(record["worktree"] == ".local/reviews/" + identifier(args.id)
                and worktree.resolve() == worktree, t("review_changed"))
        if worktree.is_dir():
            matches = [entry for entry in worktrees(self.root) if entry["worktree"] == str(worktree)]
            require(len(matches) == 1 and "detached" in matches[0] and matches[0].get("HEAD") == record["oid"],
                    t("review_changed"))
            policy = policy_in(worktree) or self.policy
            kept = self.local_files(worktree, policy.disposable if policy else set(DEFAULT_DISPOSABLE))
            require(not kept, t("review_dirty", error=", ".join(kept[:5])))
            removed = self.remove_worktree(worktree)
            require(removed.returncode == 0, t("review_dirty", error=removed.stderr.strip()))
        del reviews[args.id]
        return {"removed": record}


def short(ref):
    for prefix in ("refs/heads/", "refs/remotes/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def age(stamp):
    try:
        then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return "-"
    seconds = max(0, int((datetime.now(timezone.utc) - then).total_seconds()))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return str(seconds // size) + unit
    return str(seconds) + "s"


def render_text(result):
    rows = [("ID", "STATUS", "OWNER", "BRANCH", "TARGET", "AGE", "SCOPE")]
    for task_id, record in result["tasks"].items():
        scope = record.get("scope") or ["-"]
        extra = " (+" + str(len(scope) - 1) + ")" if len(scope) > 1 else ""
        status = record["status"] + (" !" if record.get("problem") else "")
        rows.append((task_id, status, record.get("owner") or "-", record.get("branch", "-"),
                     short(record.get("target", "-")), age(record.get("created_at")), scope[0] + extra))
    widths = [max(len(row[index]) for row in rows) for index in range(len(rows[0]) - 1)]
    lines = ["  ".join(cell.ljust(width) for cell, width in zip(row, widths)) + "  " + row[-1] for row in rows]
    for task_id, record in result["tasks"].items():
        if record.get("problem"):
            lines.append("! " + task_id + ": " + record["problem"])
    for review_id, review in result["reviews"].items():
        lines.append("review " + review_id + ": " + review.get("ref", "?") + " -> " + review.get("worktree", "?"))
    for metadata in result["unregistered_tasks"]:
        lines.append("unregistered " + metadata["id"] + " (" + metadata["status"] + "): " + metadata["title"])
    for problem in result["problems"]:
        lines.append("! " + problem)
    if result["hidden_terminal"]:
        lines.append("(" + str(result["hidden_terminal"]) + " done/cancelled/released hidden; use --all)")
    return "\n".join(lines)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="workflow.py", description="Task, ownership and lean-docs helper for the agile-agent-workflow skill.",
        epilog="Run from the root of the main checkout or of a task worktree, or pass --repo before the command.")
    parser.add_argument("--repo", default=".", help="a directory inside the repository or task worktree")
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.required = True
    status = commands.add_parser("status", help="show open tasks and review worktrees")
    status.add_argument("--all", action="store_true", help="include done/cancelled/released tasks and event history")
    status.add_argument("--format", choices=("json", "text"), default="json")
    for name, text in (("start", "register a task and create its branch and worktree"),
                       ("adopt", "register a task for the current branch and worktree")):
        command = commands.add_parser(name, help=text)
        for field in ("id", "owner", "title", "base"):
            command.add_argument("--" + field, required=True)
        command.add_argument("--mode", type=str.upper, choices=MODES,
                             help="minimum review level for this change (default: STANDARD)")
        command.add_argument("--scope", action="append", required=True, help="file or directory; repeatable")
        command.add_argument("--shared-path", action="append", default=[],
                             help="explicitly share an exact tracked file with consenting tasks; repeatable")
        command.add_argument("--depends-on", action="append", default=[], help="closed task ID; repeatable")
        command.add_argument("--target", help="integration branch (default: the base when it is a branch)")
        if name == "start":
            command.add_argument("--kind", help="branch kind allowed by the policy (default: its default_kind)")
    check = commands.add_parser("check", help="validate the Markdown policy, and ownership/scope with --id")
    source = check.add_mutually_exclusive_group()
    source.add_argument("--ref", help="check a commit instead of the working tree")
    source.add_argument("--staged", action="store_true", help="check the index")
    check.add_argument("--id")
    check.add_argument("--owner")
    extend = commands.add_parser("extend", help="reserve additional paths for an open task")
    extend.add_argument("--id", required=True)
    extend.add_argument("--owner", required=True)
    extend.add_argument("--scope", action="append", required=True, help="additional file or directory; repeatable")
    handoff = commands.add_parser("handoff", help="transfer a task to a new owner")
    handoff.add_argument("--id", required=True)
    handoff.add_argument("--from-owner", required=True)
    handoff.add_argument("--to-owner", required=True)
    prepare = commands.add_parser("prepare-close", help="verify evidence and remove the task record")
    prepare.add_argument("--id", required=True)
    prepare.add_argument("--owner", required=True)
    close = commands.add_parser("close", help="mark an integrated task done")
    close.add_argument("--id", required=True)
    close.add_argument("--owner", required=True)
    close.add_argument("--merged-as", help="target commit that carries a squash/rebase/cherry-pick of the task")
    close.add_argument("--manual", action="store_true",
                       help="with --merged-as: record a manually verified integration whose files differ")
    cancel = commands.add_parser("cancel", help="release an unfinished task without deleting its work")
    cancel.add_argument("--id", required=True)
    cancel.add_argument("--owner", required=True)
    cancel.add_argument("--reason", required=True)
    cancel.add_argument("--prune", action="store_true", help="also remove a clean worktree and merged branch")
    release = commands.add_parser("release-stale", help="release a verified missing worktree without closing")
    for field in ("id", "owner", "reason"):
        release.add_argument("--" + field, required=True)
    release.add_argument("--dry-run", action="store_true")
    sync = commands.add_parser("sync", help="fetch and close tasks merged on the web")
    sync.add_argument("--no-fetch", action="store_true")
    sync.add_argument("--prune", action="store_true", help="remove clean worktrees and merged branches")
    sync.add_argument("--dry-run", action="store_true")
    review_open = commands.add_parser("review-open", help="create a detached read-only review worktree")
    review_open.add_argument("--id", required=True)
    review_open.add_argument("--ref", required=True)
    review_open.add_argument("--owner")
    review_close = commands.add_parser("review-close", help="remove a clean review worktree")
    review_close.add_argument("--id", required=True)
    return parser


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:  # pragma: no cover
            pass
    set_language(os.environ.get("AGILE_LANG", ""))
    args = build_parser().parse_args(argv)
    try:
        needs_policy = args.command in ("adopt", "extend", "handoff", "prepare-close", "close") or \
            (args.command == "check" and bool(args.id))
        workflow = Workflow(args.repo, policy_required=needs_policy)
        if workflow.policy and not os.environ.get("AGILE_LANG"):
            set_language(workflow.policy.language)
        if args.command == "check":
            require(bool(args.id) == bool(args.owner), t("id_owner_pair"))
            warnings = workflow.documents(args.ref, args.staged)
            if args.id:
                with workflow.registry() as data:
                    record = workflow.owned(data, args.id, args.owner)
                    if record["status"] != "closing":
                        path = workflow.root / workflow.document(args.id)
                        require(path.is_file(), t("document_missing", path=workflow.document(args.id)))
                        metadata, _ = parse_task(read_text(path))
                        workflow.metadata_matches(record, metadata)
                    changed = workflow.scope_check(record)
                    level, triggers = workflow.assessment(record, changed, workflow.policy)
                    if record["status"] != "closing":
                        level = highest_mode(level, metadata.get("mode", level))
                    else:
                        level = record.get("prepared_mode", level)
                    print(t("mode_info", mode=level))
                    if triggers:
                        print(t("mode_reason", paths=", ".join(triggers[:10])))
            for warning in warnings:
                print(t("warning") + warning, file=sys.stderr)
            print(t("check_ok_task") if args.id else t("check_ok"))
            return 0
        if args.command == "sync":
            report = {"closed": [], "missing": [], "pending": [], "fast_forwarded": [], "pruned": [], "warnings": []}
            if not args.no_fetch:
                problem = workflow.fetch(workflow.sync_remotes(workflow.peek_tasks()))
                if problem:
                    report["warnings"].append(problem)
                    # A failed fetch cannot supply fresh integration evidence. Keep every claim.
                    emit(report)
                    return 1
            with workflow.registry() as data:
                workflow.sync(args, data, report)
            emit(report)
            return 0
        with workflow.registry() as data:
            if args.command == "status":
                result = workflow.status(data, args.all)
                print(render_text(result)) if args.format == "text" else emit(result)
                return 0
            if args.command in ("start", "adopt"):
                output = workflow.start(args, data)
            elif args.command == "extend":
                output = workflow.extend(args, data)
            elif args.command == "handoff":
                output = workflow.handoff(args, data)
            elif args.command == "prepare-close":
                output = workflow.prepare_close(args, data)
            elif args.command == "close":
                output = workflow.close(args, data)
            elif args.command == "release-stale":
                output = workflow.release_stale(args, data)
            elif args.command == "cancel":
                output = workflow.cancel(args, data, {"pruned": [], "warnings": []})
            elif args.command == "review-open":
                output = workflow.review_open(args, data)
            else:
                output = workflow.review_close(args, data)
        emit(output)
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(t("error") + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
