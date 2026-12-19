#!/usr/bin/env python3
"""Install or check Agile Agent Workflow (agile-agent-workflow) in one Git project."""

import argparse
from dataclasses import dataclass
import importlib.util
import json
from pathlib import Path
import sys


def load_helper():
    """Load only the adjacent reviewed helper, including when run from a different checkout."""
    script = Path(__file__).absolute()
    helper = script.with_name("workflow.py")
    if (script.parent.is_symlink() or any(path.is_symlink() or not path.is_file()
                                         or path.stat().st_mode & 0o022 for path in (script, helper))):
        sys.exit("Unsafe installer source / Nguồn cài đặt không an toàn")
    spec = importlib.util.spec_from_file_location("agile_workflow", helper)
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    return module


wf = load_helper()
SOURCE = Path(__file__).resolve().parents[1]
NAME = wf.SKILL_NAME
IGNORES = (".local/worktrees/", ".local/reviews/", ".local/agent-runs/", "docs/agile/changes/")
OVERVIEW = {
    "en": """# Architecture overview

Describe the system's purpose, components, interfaces, constraints and validation
commands from the actual code. Keep only decisions still in force.
""",
    "vi": """# Tổng quan kiến trúc

Dựa vào mã nguồn, mô tả mục đích, các thành phần, giao tiếp giữa chúng,
giới hạn và lệnh kiểm tra. Chỉ giữ những quyết định còn hiệu lực.
""",
}


def guide_files(host, claude):
    yield "AGENTS.md", host + "/skills/" + NAME + "/SKILL.md"
    if claude:
        yield "CLAUDE.md", ".claude/skills/" + NAME + "/SKILL.md"


def guide_text(skill, language):
    if language == "vi":
        return ("# Agile Agent Workflow – Quy trình cho trợ lý lập trình\n\n"
                f"Khi thay đổi mã qua nhiều bước, đọc và áp dụng [{NAME}]({skill}) trong dự án.\n"
                "Kiểm tra công việc hiện có trước khi tạo nhánh và thư mục Git riêng. "
                "Giữ nguyên thay đổi ngoài phạm vi và kiểm chứng kết quả trước khi bàn giao.\n"
                "Với câu hỏi hoặc chỉnh sửa đơn giản, xử lý trực tiếp.\n")
    return ("# Agile Agent Workflow\n\n"
            f"For multi-step Git changes, read and follow the project skill [{NAME}]({skill}).\n"
            "Check existing assignments before creating a worktree. Preserve unrelated edits and "
            "verify the outcome before handoff.\n"
            "Handle questions and trivial edits directly.\n")


def checked(root, name):
    path = wf.managed_path(root, name)
    if path.exists() and path.suffix == ".py" and path.stat().st_mode & 0o022:
        raise ValueError(f"Unsafe runtime permissions / Quyền ghi mã quá rộng: {name}")
    return path


def package(source):
    manifest = "skill-manifest.txt"
    names = checked(source, manifest).read_text(encoding="utf-8").splitlines()
    required = {manifest, "SKILL.md", "LICENSE", "agents/openai.yaml", "assets/logo.png", "assets/mark.svg",
                "scripts/init.py", "scripts/workflow.py"}
    if (names != sorted(set(names)) or not required.issubset(names)
            or any(name not in required and not (name.startswith("references/") and name.endswith(".md")
                   and len(name.split("/")) == 2 and "\\" not in name) for name in names)):
        raise ValueError("Invalid skill manifest / Danh sách tệp đóng gói không hợp lệ")
    return {name: checked(source, name).read_bytes() for name in names}


@dataclass(frozen=True)
class Change:
    name: str
    before: bytes | None
    after: bytes

    def apply(self, root):
        path = checked(root, self.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        if self.before is None:
            with path.open("xb") as stream:
                stream.write(self.after)
            if path.suffix == ".py":
                path.chmod(0o755)
        else:  # Only an append to the existing .gitignore is permitted.
            with path.open("r+b") as stream:
                if stream.read() != self.before:
                    raise ValueError("File changed / Tệp đã thay đổi: " + self.name)
                stream.write(self.after[len(self.before):])


def configuration(root, args):
    for host in (".agents", ".codex", ".claude"):
        old = root / host / "skills" / wf.LEGACY_SKILL_NAME
        if old.is_symlink() or old.exists():
            raise ValueError("Existing skill / Đã có kỹ năng " + old.relative_to(root).as_posix()
                             + ". Keep it or review migration first / Giữ bản cũ hoặc xem hướng dẫn chuyển đổi.")
    existing = [path for path in wf.POLICY_PATHS if checked(root, path).exists()]
    if len(existing) > 1:
        raise ValueError("Choose one workflow policy / Hãy giữ một chính sách duy nhất")
    if existing:
        name = existing[0]
        policy = wf.policy_in(root)
        if ((args.lang and policy.language != args.lang) or (args.kinds and policy.kinds != args.kinds)
                or (args.markdown and args.markdown != policy.mode)):
            raise ValueError("Review existing policy / Kiểm tra chính sách đã có: " + name)
        return name, policy, None

    name = wf.POLICY_PATHS[0]
    if (root / ".codex/skills" / NAME).exists():
        raise ValueError("Review legacy installation / Kiểm tra bản cài cũ trong .codex")
    kinds = args.kinds or list(wf.DEFAULT_KINDS)
    data = {
        "version": 2, "language": args.lang or "en",
        "architecture_directory": "docs/agile/architecture",
        "task_directory": "docs/agile/tasks",
        "branches": {"kinds": kinds, "default_kind": kinds[0]},
        "markdown": {"mode": args.markdown or "warn",
                     "allowed": ["AGENTS.md", "CLAUDE.md", "README*.md", "CHANGELOG.md",
                                 "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md",
                                 "docs/**", ".github/**", "**/README.md"]},
        "integration": {"detect_squash": False},
    }
    return name, wf.Policy(data, name), (json.dumps(data, indent=2) + "\n").encode()


def plan(root, args, source=SOURCE):
    payload = package(source)
    policy_name, policy, content = configuration(root, args)
    host = policy_name.split("/")[0]
    hosts = [host]
    if args.claude:
        hosts.append(".claude")
    changes = []

    def add(name, value, keep=False):
        path = checked(root, name)
        if path.exists():
            if keep or path.read_bytes() == value:
                return
            raise ValueError("Review conflicting file / Tệp đã có nội dung khác: " + name)
        ignored = wf.git(root, "check-ignore", "-q", "--", name, check=False)
        if ignored.returncode != 1:
            raise ValueError("Cannot track managed file / Git không thể theo dõi tệp: " + name)
        changes.append(Change(name, None, value))

    for directory in hosts:
        prefix = directory + "/skills/" + NAME + "/"
        for name, value in payload.items():
            add(prefix + name, value)
    if content is not None:
        add(policy_name, content)
    if args.guides:
        for name, skill in guide_files(host, args.claude):
            text = guide_text(skill, policy.language)
            if (not checked(root, name).exists() and policy.mode == "enforce" and not policy.is_legacy(name)
                    and (not policy.allows(name) or any(pattern.search(text) for pattern in policy.forbidden))):
                raise ValueError("Guide blocked by project policy / Chính sách dự án chặn tệp hướng dẫn: " + name)
            add(name, text.encode(), keep=True)
    overview = policy.architecture + "/overview.md"
    add(overview, OVERVIEW[policy.language].encode(), keep=True)
    ignore = checked(root, ".gitignore")
    before = ignore.read_bytes() if ignore.exists() else None
    missing = [name for name in IGNORES if name.encode() not in (before or b"").splitlines()]
    if missing:
        data = before or b""
        if data and not data.endswith(b"\n"):
            data += b"\n"
        data += ("# agile-agent-workflow\n" + "\n".join(missing) + "\n").encode()
        changes.append(Change(".gitignore", before, data))
    return changes, host, overview


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="target Git checkout")
    parser.add_argument("--lang", choices=wf.LANGUAGES, help="language for records and helper messages")
    parser.add_argument("--kinds", help="allowed branch prefixes, comma separated, default first")
    parser.add_argument("--markdown", choices=("warn", "enforce", "off"), help="documentation policy")
    parser.add_argument("--claude", action="store_true", help="also copy to .claude/skills")
    parser.add_argument("--guides", action="store_true",
                        help="create missing AGENTS.md and, with --claude, CLAUDE.md. Preserve existing guides")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help="preview the plan without writing")
    action.add_argument("--check", action="store_true", help="verify this installation without writing")
    parser.add_argument("--version", action="version", version=wf.__version__)
    args = parser.parse_args()
    if args.kinds is not None:
        args.kinds = [kind.strip() for kind in args.kinds.split(",")]
    wf.set_language(args.lang)
    try:
        root = Path(wf.git(args.repo, "rev-parse", "--show-toplevel")).resolve()
        changes, host, overview = plan(root, args)
        print("Agile Agent Workflow", wf.__version__, "·", "$" + NAME)
        print("Project / Dự án:", root)
        for change in changes:
            print("+" if change.before is None else "~", change.name)
        if args.guides:
            for name, skill in guide_files(host, args.claude):
                if not any(change.name == name for change in changes):
                    print("Preserved / Giữ nguyên:", name, "· Review link / Kiểm tra liên kết:", skill)
        if args.dry_run:
            print("Preview only / Chỉ xem trước")
            return 0
        if args.check:
            if changes:
                raise ValueError("Incomplete installation / Cài đặt chưa đầy đủ")
        else:
            for change in changes:
                change.apply(root)
        flow = wf.Workflow(root)
        wf.set_language(flow.policy.language)
        for warning in flow.documents():
            print(wf.t("warning") + warning, file=sys.stderr)
        print(wf.t("check_ok"))
        if args.check:
            return 0
        print("Review / Kiểm tra:", overview)
        print("Commit the reviewed setup on the base before start. / "
              "Lưu phần thiết lập đã kiểm tra vào Git trên nhánh nền trước khi bắt đầu.")
        print("python3 " + host + "/skills/" + NAME + "/scripts/workflow.py status")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(wf.t("error") + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
