from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path


def _run_git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def commit_and_push(
    repo_dir: Path,
    output_dir: Path,
    valid_count: int,
    commit_prefix: str = "chore: update playlists",
    branch: str = "main",
) -> tuple[bool, str]:
    """Stage output_dir, commit if changed, and push to origin/<branch>."""
    if not (repo_dir / ".git").exists():
        return False, "当前目录不是 Git 仓库，已跳过自动推送。请先初始化仓库或使用 --no-push。"

    try:
        rel_output = output_dir.resolve().relative_to(repo_dir.resolve())
        target = str(rel_output)
    except ValueError:
        target = str(output_dir)

    status = _run_git(["status", "--porcelain", "--", target], cwd=repo_dir)
    if status.returncode != 0:
        return False, f"git status 失败：{status.stderr.strip()}"

    if not status.stdout.strip():
        return True, "output 目录无变更，无需提交或推送。"

    add_res = _run_git(["add", "--", target], cwd=repo_dir)
    if add_res.returncode != 0:
        return False, f"git add 失败：{add_res.stderr.strip()}"

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    message = f"{commit_prefix} ({timestamp}, {valid_count} valid)"
    commit_res = _run_git(["commit", "-m", message], cwd=repo_dir)
    if commit_res.returncode != 0:
        return False, f"git commit 失败：{commit_res.stderr.strip() or commit_res.stdout.strip()}"

    push_res = _run_git(["push", "origin", branch], cwd=repo_dir)
    if push_res.returncode != 0:
        return False, f"已本地提交，但 git push 失败：{push_res.stderr.strip()}"

    return True, f"已提交并推送到 origin/{branch}：{message}"
