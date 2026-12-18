#!/usr/bin/env python3
"""Install a reviewed Agile Software Delivery package in one Git checkout."""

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


def checked(root, name):
    path = wf.managed_path(root, name)
    if path.exists() and path.suffix == ".py" and path.stat().st_mode & 0o022:
        raise ValueError(f"Unsafe runtime permissions / Quyền ghi mã quá rộng: {name}")
    return path


def package(source):
    manifest = "skill-manifest.txt"
    names = checked(source, manifest).read_text(encoding="utf-8").splitlines()
    required = {manifest, "SKILL.md", "LICENSE", "agents/openai.yaml", "scripts/init.py", "scripts/workflow.py"}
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
    overview = policy.architecture + "/overview.md"
    add(overview, OVERVIEW[policy.language].encode(), keep=True)
    ignore = checked(root, ".gitignore")
    before = ignore.read_bytes() if ignore.exists() else None
    missing = [name for name in IGNORES if name.encode() not in (before or b"").splitlines()]
    if missing:
        data = before or b""
        if data and not data.endswith(b"\n"):
            data += b"\n"
        data += ("# agile-software-delivery\n" + "\n".join(missing) + "\n").encode()
        changes.append(Change(".gitignore", before, data))
    return changes, host, overview


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="target Git checkout")
    parser.add_argument("--lang", choices=wf.LANGUAGES, help="language for records and helper messages")
    parser.add_argument("--kinds", help="allowed branch prefixes, comma separated, default first")
    parser.add_argument("--markdown", choices=("warn", "enforce", "off"), help="documentation policy")
    parser.add_argument("--claude", action="store_true", help="also copy to .claude/skills")
    parser.add_argument("--dry-run", action="store_true", help="check the entire plan without writing")
    parser.add_argument("--version", action="version", version=wf.__version__)
    args = parser.parse_args()
    if args.kinds is not None:
        args.kinds = [kind.strip() for kind in args.kinds.split(",")]
    wf.set_language(args.lang)
    try:
        root = Path(wf.git(args.repo, "rev-parse", "--show-toplevel")).resolve()
        changes, host, overview = plan(root, args)
        for change in changes:
            print("+" if change.before is None else "~", change.name)
        if args.dry_run:
            print("Preview only / Chỉ xem trước")
            return 0
        for change in changes:
            change.apply(root)
        flow = wf.Workflow(root)
        wf.set_language(flow.policy.language)
        for warning in flow.documents():
            print(wf.t("warning") + warning, file=sys.stderr)
        print(wf.t("check_ok"))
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
