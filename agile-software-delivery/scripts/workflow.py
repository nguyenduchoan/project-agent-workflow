#!/usr/bin/env python3
"""Task/worktree ownership and Markdown policy. Python stdlib and Git on Linux/macOS; Windows through WSL."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile

POLICY = ".codex/workflow-policy.json"
ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")
OPEN = {"backlog", "ready", "in_progress", "blocked", "review"}
PERSONAL_PATH = re.compile(r"(?:/home/|/Users/|~/|[A-Za-z]:[\\/])")
# Ignored files that `sync --prune` may delete with a worktree (rebuildable build/cache output).
DISPOSABLE = {"node_modules", "dist", "dist-ssr", "target", "build", "__pycache__", ".gradle", ".vite"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(root, *args, check=True, verbatim=False):
    result = subprocess.run(["git", "-C", str(root), *args], text=not verbatim,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and result.returncode:
        raise ValueError(os.fsdecode(result.stderr).strip() or "Lệnh Git không thành công.")
    if not check:
        return result
    return os.fsdecode(result.stdout) if verbatim else result.stdout.strip()


def identifier(value):
    require(ID.fullmatch(value), "ID/owner chỉ dùng chữ thường, số, dấu chấm, gạch ngang/gạch dưới; tối đa 64 ký tự.")
    return value


def scope_path(value):
    value = value.rstrip("/")
    path = PurePosixPath(value)
    require(value and not path.is_absolute() and ".." not in path.parts
            and path.parts and path.parts[0] not in {".git", ".local"}
            and not any(c in value for c in "*?[]\\\n"),
            "Scope phải là file/thư mục tương đối cụ thể, không dùng glob hoặc '..'.")
    return path.as_posix()


def under(path, scope):
    return path == scope or path.startswith(scope + "/")


def normalize_shared_paths(paths, scopes):
    require(isinstance(paths, list) and all(isinstance(path, str) for path in paths),
            "Metadata shared_paths phải là danh sách đường dẫn.")
    normalized = sorted({scope_path(path) for path in paths})
    for path in normalized:
        require(not re.match(r"^[A-Za-z]:/", path) and "\0" not in path,
                "--shared-path phải là đường dẫn tương đối hợp lệ: " + path)
        require(path in scopes, "--shared-path phải khớp chính xác một mục --scope: " + path)
        require(not any(scope != path and under(path, scope) for scope in scopes),
                "Thu hẹp --scope thư mục đang bao trùm --shared-path: " + path)
    return normalized


def declared_shared_paths(metadata):
    paths = metadata.get("shared_paths", [])
    require(paths == normalize_shared_paths(paths, metadata["scope"]),
            "Metadata shared_paths phải dùng đường dẫn chuẩn hóa, sắp xếp và bỏ trùng.")
    return paths


def ancestor(root, older, newer):
    return git(root, "merge-base", "--is-ancestor", older, newer, check=False).returncode == 0


def parse_task(text):
    parts = text.split("---\n", 2)
    require(len(parts) == 3 and not parts[0], "Task cần frontmatter với mỗi giá trị là JSON trên một dòng.")
    metadata = {}
    for line in parts[1].splitlines():
        key, sep, value = line.partition(":")
        require(sep and key not in metadata, "Frontmatter không hợp lệ hoặc trùng trường.")
        metadata[key] = json.loads(value.strip())
    required = {"id", "title", "owner", "branch", "target", "status", "scope",
                "depends_on", "validation", "architecture"}
    require(required <= metadata.keys(), "Task thiếu metadata bắt buộc.")
    for key in required - {"scope", "depends_on"}:
        require(isinstance(metadata[key], str), "Metadata chuỗi không hợp lệ: " + key)
    identifier(metadata["id"])
    require(metadata["status"] in OPEN, "Chỉ giữ task đang mở; task done phải được tổng hợp rồi xóa.")
    require(metadata["title"].strip() and metadata["branch"] and metadata["target"], "Thiếu title/branch/target.")
    if metadata["owner"]:
        identifier(metadata["owner"])
    require(metadata["owner"] or metadata["status"] in {"backlog", "ready"}, "Task đang thực hiện cần owner.")
    for key in ("scope", "depends_on"):
        require(isinstance(metadata[key], list) and all(isinstance(x, str) for x in metadata[key]), "Metadata danh sách không hợp lệ: " + key)
    require(metadata["scope"], "Task cần scope.")
    for item in metadata["scope"]:
        scope_path(item)
    declared_shared_paths(metadata)
    for item in metadata["depends_on"]:
        identifier(item)
    return metadata, parts[2]


def task_text(metadata, body):
    return "---\n" + "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in metadata.items()) + "---\n" + body


def atomic_json(path, value):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix="registry-")
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class Workflow:
    def __init__(self, directory, policy_required=True):
        self.root = Path(git(directory, "rev-parse", "--show-toplevel"))
        common = git(self.root, "rev-parse", "--git-common-dir")
        self.common = (self.root / common).resolve()
        # Git lists the main worktree first; every linked worktree uses this anchor.
        first = git(self.root, "worktree", "list", "--porcelain").splitlines()[0]
        self.anchor = Path(first.removeprefix("worktree "))
        self.state = self.common / "agent-workflow"
        # `sync` can run from a checkout whose branch predates the workflow; each task uses its own worktree policy.
        policy = self.root / POLICY
        self.policy = json.loads(policy.read_text()) if policy_required or policy.is_file() else None

    @contextmanager
    def registry(self):
        self.state.mkdir(exist_ok=True)
        with (self.state / "registry.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Một agent khác đang cập nhật registry; thử lại sau.") from exc
            path = self.state / "registry.json"
            data = json.loads(path.read_text()) if path.exists() else {"version": 1, "tasks": {}}
            require(data.get("version") == 1 and isinstance(data.get("tasks"), dict), "Registry không hợp lệ; giữ nguyên để kiểm tra.")
            before = json.dumps(data, sort_keys=True)
            yield data
            if json.dumps(data, sort_keys=True) != before:
                atomic_json(path, data)

    def document(self, task_id):
        return self.policy["task_directory"] + "/" + task_id + ".md"

    def owned(self, data, task_id, owner):
        require(task_id in data["tasks"], "Task chưa được đăng ký trong clone này.")
        record = data["tasks"][task_id]
        require(record["owner"] == owner, "Owner không khớp; phải handoff sau khi agent cũ dừng ghi.")
        require(record["status"] != "done", "Task đã đóng; dùng ID mới cho phần việc mới.")
        require((self.anchor / record["worktree"]).resolve() == self.root.resolve(), "Sai worktree của task.")
        require(git(self.root, "branch", "--show-current") == record["branch"], "Sai branch của task.")
        return record

    def metadata_matches(self, record, metadata):
        for key in ("id", "owner", "branch", "target", "scope", "depends_on"):
            require(metadata[key] == record[key], "Metadata khác registry: " + key + "; kiểm tra phân công, không tự ghi đè.")
        require(metadata.get("shared_paths", []) == declared_shared_paths(record),
                "Metadata khác registry: shared_paths; kiểm tra phân công, không tự ghi đè.")

    def status(self, data):
        result = json.loads(json.dumps(data))
        for record in result["tasks"].values():
            if record["status"] in {"closing", "done"}:
                continue
            path = self.anchor / record["worktree"] / self.document(record["id"])
            if not path.is_file():
                record["problem"] = "Thiếu worktree/hồ sơ; ownership vẫn được giữ."
                continue
            metadata, _ = parse_task(path.read_text())
            self.metadata_matches(record, metadata)
            record["status"] = metadata["status"]
        result["unregistered_tasks"] = []
        for path in sorted((self.root / self.policy["task_directory"]).glob("*.md")):
            metadata, _ = parse_task(path.read_text())
            if metadata["id"] not in data["tasks"]:
                result["unregistered_tasks"].append(metadata)
        return result

    def require_shared_files(self, base_oid, paths):
        if not paths:
            return
        require(re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base_oid), "Base cần SHA của commit.")
        entries = git(self.root, "--literal-pathspecs", "ls-tree", "-z", "--full-tree", base_oid, "--", *paths,
                      verbatim=True)
        regular_files = set()
        for entry in entries.split("\0")[:-1]:
            header, path = entry.split("\t", 1)
            mode, kind, _ = header.split()
            if kind == "blob" and mode in {"100644", "100755"}:
                regular_files.add(path)
        for path in paths:
            require(path in regular_files,
                    "--shared-path phải là file thường đã được Git theo dõi trong base: " + path)

    def held_shared_files(self, record):
        try:
            paths = declared_shared_paths(record)
            if paths:
                self.require_shared_files(record["base_oid"], paths)
            return set(paths)
        except (ValueError, KeyError, TypeError, OSError):
            # An invalid declaration grants no exception to the existing scope lock.
            return set()

    def available(self, data, task_id, owner, branch, scopes, shared_paths):
        require(task_id not in data["tasks"], "ID đã tồn tại; không ghi đè hoặc tái sử dụng.")
        for other in data["tasks"].values():
            if other["status"] == "done":
                continue
            require(other["owner"] != owner, "Owner đã phụ trách task khác; dùng agent riêng hoặc hoàn tất/handoff trước.")
            require(other["branch"] != branch, "Branch đã thuộc task khác.")
            overlaps = [(a, b) for a in scopes for b in other["scope"] if under(a, b) or under(b, a)]
            consent = set()
            if any(a == b and a in shared_paths for a, b in overlaps):
                consent = shared_paths.intersection(self.held_shared_files(other))
            conflicts = [f"{a} ↔ {b}" for a, b in overlaps if a != b or a not in consent]
            require(not conflicts, "Scope đang được task " + other["id"] + " giữ: " + ", ".join(conflicts)
                    + ". Thu hẹp scope hoặc chờ task hoàn tất. Chỉ chia sẻ file khi cả hai đã khai báo --shared-path.")

    def start(self, args, data):
        identifier(args.id)
        identifier(args.owner)
        require(args.title.strip(), "Task cần tiêu đề có nội dung.")
        scopes = sorted(set(scope_path(x) for x in args.scope))
        shared_paths = normalize_shared_paths(args.shared_path, scopes)
        base_oid = git(self.root, "rev-parse", "--verify", args.base + "^{commit}")
        self.require_shared_files(base_oid, shared_paths)
        target = git(self.root, "rev-parse", "--symbolic-full-name", args.target or args.base)
        require(target.startswith(("refs/heads/", "refs/remotes/")), "Target phải là branch có tên; base là SHA cần --target riêng.")
        git(self.root, "rev-parse", "--verify", target + "^{commit}")
        for dependency in args.depends_on:
            previous = data["tasks"].get(dependency)
            require(previous and previous["status"] == "done", "Dependency chưa được xác nhận tích hợp: " + dependency)
            require(git(self.root, "merge-base", "--is-ancestor", previous["head"], base_oid, check=False).returncode == 0,
                    "Base chưa chứa dependency: " + dependency)
        adopt = args.command == "adopt"
        if adopt:
            require(git(self.root, "merge-base", "--is-ancestor", base_oid, "HEAD", check=False).returncode == 0,
                    "Base không phải tổ tiên của branch đang nhận; chọn đúng commit nền.")
        else:
            require(git(self.root, "cat-file", "-e", base_oid + ":" + POLICY, check=False).returncode == 0,
                    "Base chưa chứa workflow policy; tích hợp bộ skill vào branch nền trước.")
        branch = git(self.root, "branch", "--show-current") if adopt else args.kind + "/" + args.id
        require(branch, "Không nhận task trên detached HEAD.")
        require(target != "refs/heads/" + branch, "Branch task không được tự làm target tích hợp.")
        self.available(data, args.id, args.owner, branch, scopes, set(shared_paths))
        destination = self.root if adopt else self.anchor / ".local" / "worktrees" / args.id
        relative = Path(os.path.relpath(destination, self.anchor)).as_posix()
        for record in data["tasks"].values():
            require(record["status"] == "done" or record["worktree"] != relative, "Worktree đã thuộc task khác.")
        metadata = {"id": args.id, "title": args.title, "owner": args.owner,
                    "branch": branch, "target": target, "status": "in_progress",
                    "scope": scopes, "depends_on": args.depends_on,
                    "validation": "", "architecture": ""}
        if shared_paths:
            metadata["shared_paths"] = shared_paths
        path = destination / self.document(args.id)
        inherited = None
        if adopt and path.exists():
            metadata, inherited = parse_task(path.read_text())
            if metadata["status"] in {"backlog", "ready"} and not metadata["owner"]:
                metadata.update(owner=args.owner, status="in_progress")
            for key, expected in (("id", args.id), ("owner", args.owner), ("branch", branch), ("target", target), ("scope", scopes), ("depends_on", args.depends_on)):
                require(metadata[key] == expected, "Task đã có metadata khác: " + key + "; không tự chiếm quyền.")
            require(metadata.get("shared_paths", []) == shared_paths,
                    "Task đã có metadata khác: shared_paths; kiểm tra phân công trước khi nhận.")
        elif not adopt:
            require(not destination.exists(), "Đường dẫn worktree đã tồn tại.")
            require(not (self.anchor / ".local").is_symlink() and not destination.parent.is_symlink(), "Không tạo worktree qua symlink.")
            require(git(self.anchor, "check-ignore", "-q", ".local/worktrees/" + args.id, check=False).returncode == 0,
                    "Cần ignore .local/ trước khi tạo worktree.")
            require(git(self.root, "show-ref", "--verify", "refs/heads/" + branch, check=False).returncode != 0, "Branch đã tồn tại; dùng adopt trong worktree đúng.")
            # Claim an unstarted, versioned task without discarding its acceptance criteria.
            existing = git(self.root, "show", base_oid + ":" + self.document(args.id), check=False)
            if existing.returncode == 0:
                previous, inherited = parse_task(existing.stdout)
                require(previous["status"] in {"backlog", "ready"} and previous["owner"] in {"", args.owner},
                        "Task trên base đã có writer/trạng thái đang làm; dùng worktree đã phân công.")
                for key in ("id", "branch", "target", "scope", "depends_on"):
                    require(previous[key] == metadata[key], "Task trên base có metadata khác: " + key)
                require(previous.get("shared_paths", []) == shared_paths,
                        "Task trên base có metadata khác: shared_paths")
                metadata = dict(previous, owner=args.owner, status="in_progress")
            git(self.root, "worktree", "add", "-b", branch, str(destination), base_oid)
        if inherited is not None:
            path.write_text(task_text(metadata, inherited))
        elif not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x") as stream:
                stream.write(task_text(metadata, "\n# " + args.title + "\n\n## Kết quả và phạm vi\n\nĐiền kết quả, phạm vi và điều không làm trước khi sửa code.\n\n## Acceptance criteria\n\n- [ ] Ghi tiêu chí có thể kiểm chứng.\n\n## Kiểm chứng và bàn giao\n\nGhi lệnh, kết quả, giới hạn và bước tiếp theo ngay trong file này.\n"))
        record = dict(metadata, worktree=relative, base=args.base, base_oid=base_oid)
        data["tasks"][args.id] = record
        return record

    def scope_check(self, record):
        # A rename also removes its old path; both sides must belong to this task.
        tracked = git(self.root, "diff", "--no-renames", "--name-only", "-z", record["base_oid"], verbatim=True)
        untracked = git(self.root, "ls-files", "--others", "--exclude-standard", "-z", verbatim=True)
        changed = set(tracked.split("\0")[:-1]) | set(untracked.split("\0")[:-1])
        allowed = record["scope"] + [self.document(record["id"])]
        outside = sorted(p for p in changed if not any(under(p, s) for s in allowed))
        require(not outside, "Thay đổi ngoài scope: " + ", ".join(outside))

    def documents(self, ref=None, staged=False):
        if ref:
            names = git(self.root, "ls-tree", "-r", "--name-only", "-z", ref).split("\0")
            read = lambda name: git(self.root, "show", ref + ":" + name)
        elif staged:
            names = git(self.root, "ls-files", "-z").split("\0")
            read = lambda name: git(self.root, "show", ":" + name)
        else:
            names = git(self.root, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0")
            names = [name for name in names if name and (self.root / name).is_file()]
            read = lambda name: (self.root / name).read_text()
        policy = json.loads(read(POLICY))
        require(policy["architecture_directory"] + "/overview.md" in names, "Thiếu kiến trúc tổng quan.")
        require(all(name in names for name in policy["permanent_markdown"]), "Thiếu file hướng dẫn cố định.")
        permitted = set(policy["permanent_markdown"] + policy["legacy_markdown"])
        owners, branches = {}, {}
        for name in sorted(set(names)):
            if not name.lower().endswith(".md"):
                continue
            architecture = under(name, policy["architecture_directory"])
            task = under(name, policy["task_directory"])
            require(name in permitted or architecture or task, "Markdown ngoài chính sách: " + name)
            if name in policy["legacy_markdown"]:
                continue
            content = read(name)
            require(not PERSONAL_PATH.search(content), "Markdown chứa đường dẫn cá nhân/tuyệt đối: " + name)
            if task:
                metadata, _ = parse_task(content)
                require(name == policy["task_directory"] + "/" + metadata["id"] + ".md", "Tên file không khớp task ID: " + name)
                require(metadata["branch"] not in branches, "Hai task dùng chung branch: " + name)
                branches[metadata["branch"]] = name
                if metadata["status"] in {"in_progress", "review"}:
                    require(metadata["owner"] not in owners, "Một owner đang ghi nhiều task: " + name)
                    owners[metadata["owner"]] = name

    def mutate(self, args, data):
        record = self.owned(data, args.id, args.owner if args.command != "handoff" else args.from_owner)
        path = self.root / self.document(args.id)
        if args.command == "handoff":
            require(record["status"] != "closing", "Task đang đóng; hoàn tất tích hợp trước khi đổi owner.")
            identifier(args.to_owner)
            require(not any(t["id"] != args.id and t["owner"] == args.to_owner and t["status"] != "done" for t in data["tasks"].values()), "Owner mới đang phụ trách task khác.")
            metadata, body = parse_task(path.read_text())
            self.metadata_matches(record, metadata)
            metadata["owner"] = args.to_owner
            path.write_text(task_text(metadata, body))
            record["owner"] = args.to_owner
        elif args.command == "prepare-close":
            self.scope_check(record)
            self.documents()
            metadata, body = parse_task(path.read_text())
            self.metadata_matches(record, metadata)
            require(metadata["status"] == "review", "Chỉ chuẩn bị đóng task đã chuyển sang review.")
            require(re.search(r"^- \[[xX]\] .+", body, re.M) and not re.search(r"^- \[ \]", body, re.M), "Acceptance criteria còn thiếu hoặc chưa đạt.")
            require(metadata["validation"].strip(), "Thiếu lệnh và kết quả kiểm chứng.")
            require(re.fullmatch(r"(?:updated|unchanged): .+", metadata["architecture"]), "Architecture cần 'updated: lý do' hoặc 'unchanged: lý do'.")
            if metadata["architecture"].startswith("updated:"):
                changed = git(self.root, "diff", "--name-only", record["base_oid"], "--", self.policy["architecture_directory"])
                changed += git(self.root, "ls-files", "--others", "--exclude-standard", "--", self.policy["architecture_directory"])
                require(changed, "Chưa có thay đổi kiến trúc để tổng hợp.")
            record.update(status="closing", validation=metadata["validation"], architecture=metadata["architecture"])
            path.unlink()
        elif args.command == "close":
            require(record["status"] == "closing", "Phải prepare-close trước.")
            require(not git(self.root, "status", "--porcelain"), "Worktree còn thay đổi chưa commit; chưa được đóng.")
            self.scope_check(record)
            head = git(self.root, "rev-parse", "HEAD")
            target = record["target"]
            require(git(self.root, "merge-base", "--is-ancestor", head, target, check=False).returncode == 0, "Commit chưa nằm trong branch đích; vẫn giữ ownership.")
            for ref in (head, target):
                require(git(self.root, "cat-file", "-e", ref + ":" + self.document(args.id), check=False).returncode != 0, "Hồ sơ task vẫn còn trên commit hoặc branch đích.")
            self.documents(ref=head)
            record.update(status="done", head=head, integrated_at=git(self.root, "rev-parse", target))
        return record

    def fetch(self):
        """Fetch before taking the registry lock so a slow remote never blocks other agents."""
        try:
            result = subprocess.run(["git", "-C", str(self.anchor), "fetch", "--prune", "--quiet"], text=True,
                                    capture_output=True, timeout=120, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        except subprocess.TimeoutExpired:
            return "fetch quá 120 giây; dùng ref hiện có."
        return "fetch lỗi: " + (result.stderr.strip() or "không rõ") + "; dùng ref hiện có." if result.returncode else ""

    def sync(self, args, data, report):
        """Close tasks whose commits reached their target on the remote (e.g. MR merged on the web)."""
        synced_targets = set()
        for task_id, record in sorted(data["tasks"].items()):
            if record["status"] == "done":
                continue
            try:
                self.sync_task(args, data, report, task_id, record, synced_targets)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                report["warnings"].append(task_id + ": bỏ qua, " + str(exc))
        return report

    def sync_task(self, args, data, report, task_id, record, synced_targets):
        worktree = self.anchor / record["worktree"]
        if not worktree.is_dir():
            report["warnings"].append(task_id + ": thiếu worktree; ownership vẫn được giữ, xác minh trước khi khôi phục.")
            return
        require(git(self.anchor, "rev-parse", "--verify", "-q", record["target"] + "^{commit}", check=False).returncode == 0,
                "target " + record["target"] + " không còn tồn tại; xác minh nơi đã tích hợp rồi xử lý thủ công.")
        if record["target"] not in synced_targets:
            synced_targets.add(record["target"])
            self.fast_forward(record["target"], report, args.dry_run)
        head = git(worktree, "rev-parse", "HEAD")
        merged = head != record["base_oid"] and ancestor(self.anchor, head, record["target"])
        if record["status"] != "closing":
            if merged:
                report["warnings"].append(task_id + ": commit đã vào target nhưng task chưa prepare-close; "
                                          "hồ sơ task có thể còn trên target.")
            return
        if not merged:
            report["pending"].append({"id": task_id, "reason": self.pending_reason(record, worktree, head)})
            return
        if args.dry_run:
            report["closed"].append({"id": task_id, "target": record["target"], "dry_run": True})
            return
        try:
            # Same checks as `close`: clean worktree, scope, ancestry, task document absent on HEAD and target.
            Workflow(worktree).mutate(argparse.Namespace(command="close", id=task_id, owner=record["owner"]), data)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            report["warnings"].append(task_id + ": giữ task, chưa close được: " + str(exc))
            return
        report["closed"].append({"id": task_id, "target": record["target"]})
        if args.prune:
            self.prune(record, worktree, report)

    def fast_forward(self, target, report, dry_run):
        """Move a local target branch to its upstream when MRs were merged remotely; fast-forward only."""
        if not target.startswith("refs/heads/"):
            return
        branch = target.removeprefix("refs/heads/")
        upstream = git(self.anchor, "rev-parse", "--symbolic-full-name", branch + "@{upstream}", check=False).stdout.strip()
        remote = git(self.anchor, "rev-parse", "--verify", "-q", upstream + "^{commit}", check=False).stdout.strip() if upstream else ""
        local = git(self.anchor, "rev-parse", target, check=False).stdout.strip()
        if not remote or not local or local == remote or ancestor(self.anchor, remote, local):
            return
        if not ancestor(self.anchor, local, remote):
            report["warnings"].append(branch + " lệch với " + upstream + "; không fast-forward, cần đồng bộ thủ công.")
            return
        checked_out = None
        lines = git(self.anchor, "worktree", "list", "--porcelain").splitlines()
        for path, line in zip(lines, lines[2:]):
            if path.startswith("worktree ") and line == "branch " + target:
                checked_out = path.removeprefix("worktree ")
        if checked_out and git(checked_out, "status", "--porcelain", "--untracked-files=no"):
            report["warnings"].append(branch + " đang checkout tại worktree có thay đổi; bỏ qua fast-forward.")
            return
        if not dry_run:
            result = (git(checked_out, "merge", "--ff-only", "--quiet", upstream, check=False) if checked_out
                      else git(self.anchor, "fetch", "--quiet", ".", upstream + ":" + target, check=False))
            if result.returncode:
                report["warnings"].append("fast-forward " + branch + " lỗi: " + result.stderr.strip())
                return
        report["fast_forwarded"].append({"branch": branch, "to": upstream, "dry_run": dry_run})

    def pending_reason(self, record, worktree, head):
        target, branch = record["target"], record["branch"]
        same_scope = git(worktree, "diff", "--quiet", head, target, "--", *record["scope"], check=False).returncode == 0
        if head != record["base_oid"] and same_scope:
            return "nội dung scope đã có trên target nhưng không cùng lịch sử (squash/rebase trên web?); đối chiếu patch rồi xử lý thủ công."
        upstream = git(self.anchor, "rev-parse", "--symbolic-full-name", branch + "@{upstream}", check=False).stdout.strip()
        if not upstream:
            return "chưa push branch " + branch + " (hoặc chưa đặt upstream); push rồi tạo MR vào " + target + "."
        remote = git(self.anchor, "rev-parse", "--verify", "-q", upstream + "^{commit}", check=False).stdout.strip()
        if not remote:
            return upstream + " đã bị xóa nhưng target chưa chứa HEAD local; kiểm tra MR (squash/rebase?) rồi xử lý thủ công."
        unpushed = git(self.anchor, "rev-list", "--count", remote + ".." + head)
        if unpushed != "0":
            return "local còn " + unpushed + " commit chưa push lên " + upstream + "."
        return "chờ merge MR " + upstream + " vào " + target + "."

    def prune(self, record, worktree, report):
        """Remove the closed task's worktree and merged branch without force; keep local evidence."""
        ignored = [line[3:].rstrip("/") for line in git(worktree, "status", "--porcelain", "--ignored").splitlines()
                   if line.startswith("!! ")]
        kept = [name for name in ignored if not set(PurePosixPath(name).parts) & DISPOSABLE]
        if kept:
            report["warnings"].append(record["id"] + ": giữ worktree vì có file local bị ignore: " + ", ".join(kept[:5]))
            return
        removed = git(self.anchor, "worktree", "remove", str(worktree), check=False)
        if removed.returncode:
            report["warnings"].append(record["id"] + ": worktree remove lỗi: " + removed.stderr.strip())
            return
        deleted = git(self.anchor, "branch", "-d", record["branch"], check=False)
        report["pruned"].append({"id": record["id"], "worktree": record["worktree"],
                                 "branch": record["branch"] if deleted.returncode == 0 else None})
        if deleted.returncode:
            report["warnings"].append(record["id"] + ": giữ branch " + record["branch"] + " (git branch -d từ chối); "
                                      "đã xác minh nằm trong target, tự xóa nếu muốn.")


def main():
    parser = argparse.ArgumentParser(description="Quản lý task, ownership và tài liệu gọn giữa các worktree.")
    parser.add_argument("--repo", default=".")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("start", "adopt"):
        command = commands.add_parser(name)
        for field in ("id", "owner", "title", "base"):
            command.add_argument("--" + field, required=True)
        command.add_argument("--scope", action="append", required=True)
        command.add_argument("--shared-path", action="append", default=[],
                             help="File trong scope mà task đồng ý chia sẻ với task khác đã khai báo cùng file.")
        command.add_argument("--depends-on", action="append", default=[])
        command.add_argument("--target")
        if name == "start":
            command.add_argument("--kind", choices=("feature", "hotfix", "fix", "chore", "spike"), default="feature")
    commands.add_parser("status")
    sync = commands.add_parser("sync")
    sync.add_argument("--no-fetch", action="store_true")
    sync.add_argument("--prune", action="store_true")
    sync.add_argument("--dry-run", action="store_true")
    check = commands.add_parser("check")
    source = check.add_mutually_exclusive_group()
    source.add_argument("--ref")
    source.add_argument("--staged", action="store_true")
    check.add_argument("--id")
    check.add_argument("--owner")
    for name in ("handoff", "prepare-close", "close"):
        command = commands.add_parser(name)
        command.add_argument("--id", required=True)
        if name == "handoff":
            command.add_argument("--from-owner", required=True)
            command.add_argument("--to-owner", required=True)
        else:
            command.add_argument("--owner", required=True)
    args = parser.parse_args()
    try:
        workflow = Workflow(args.repo, policy_required=args.command != "sync")
        if args.command == "sync":
            report = {"closed": [], "pending": [], "fast_forwarded": [], "pruned": [], "warnings": []}
            if not args.no_fetch:
                problem = workflow.fetch()
                if problem:
                    report["warnings"].append(problem)
            with workflow.registry() as data:
                workflow.sync(args, data, report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.command == "check":
            require(bool(args.id) == bool(args.owner), "--id và --owner phải đi cùng nhau.")
            workflow.documents(args.ref, args.staged)
            if args.id:
                with workflow.registry() as data:
                    record = workflow.owned(data, args.id, args.owner)
                    if record["status"] != "closing":
                        metadata, _ = parse_task((workflow.root / workflow.document(args.id)).read_text())
                        workflow.metadata_matches(record, metadata)
                    workflow.scope_check(record)
            print("OK: chính sách Markdown" + (", ownership và scope." if args.id else "."))
            return 0
        with workflow.registry() as data:
            if args.command == "status":
                output = workflow.status(data)
            elif args.command in {"start", "adopt"}:
                output = workflow.start(args, data)
            else:
                output = workflow.mutate(args, data)
            print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print("Lỗi: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
