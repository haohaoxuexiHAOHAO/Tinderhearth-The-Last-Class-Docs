# -*- coding: utf-8 -*-
"""提交推送一轮的改动：先跑两个仓的检查，过了才提交，先设计仓后代码仓，推完核对远端（ADR-0040）。

为什么存在：一轮的提交原先要手打十来条命令（暂存、提交、比远端、推送、核对、删信息文件），
检查跑没跑过事后也看不出来。本入口把它们串成一条，检查不过就停在提交之前。

用法（在设计仓根目录运行）：

    python tools/ship.py --docs <信息文件> --code <信息文件>
    python tools/ship.py --docs <信息文件>              只提交设计仓
    python tools/ship.py --code <信息文件>              只提交代码仓

    --docs / --code FILE              这个仓的提交信息，UTF-8。第一行 `<模块>：<简述>`（全角冒号），
                                      空一行，正文一行一件这一轮做的事。不给就不提交那个仓。
    --docs-add / --code-add PATH ...  另外要暂存的新文件。已跟踪文件的改动默认全暂存。
    --docs-only / --code-only PATH ...
                                      只暂存这几项，别的改动留在工作树里（作者没提交的改动不带进去）。
    --leave PATH ...                  明确这一次不提交的未跟踪文件或目录，按仓内相对路径的前缀比。
    --dry-run                         跑检查、列出要提交什么，不暂存、不提交、不推送。

照这个先后做，哪一步不过就停：

    1. 要提交的仓都在 main 上；`git fetch` 之后本地不落后远端。
    2. 跑设计仓 `tools/check_docs.py`；代码仓有要提交的改动时，再跑代码仓 `tools/verify.py`。
    3. 暂存。没列进 --X-add、也没写进 --leave 的未跟踪文件会让它停下：检查跑的是工作树，
       漏掉一个新文件，推上去的就和检查过的不是同一份。
    4. 先设计仓、后代码仓，各提交一次。
    5. 推送，再用 `git ls-remote` 核对远端与本地 HEAD 对上；连 GitHub 失败会隔几秒重试。
    6. 都推上去之后，删掉放在工作区根 `temp/` 下的信息文件。

重跑是安全的：一个仓没有可提交的改动、但本地比远端多出提交时，只补推送。
输出：每步一行 [..]／[OK]／[WARN]／[FAIL]，末尾一行「结果：」和 `EXIT=`。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

DOCS_ROOT = Path(__file__).resolve().parent.parent
CODE_ROOT = DOCS_ROOT.parent / "Tinderhearth-The-Last-Class"
WORKSPACE_TEMP = (DOCS_ROOT.parent / "temp").resolve()
BRANCH = "main"
# 第一行：模块名里不许有冒号，后面紧跟全角冒号与简述。半角冒号是最常见的写错。
SUBJECT_RE = re.compile(r"^[^：:\s][^：:]*：\S")
# 连 GitHub 偶尔断开或卡住，重试能过。远端走 HTTPS：传得太慢就自己断开；不弹登录框，凭据由 Git 的凭据管理器给，
# 凭据失效时 git 直接报错，到终端里跑一次 git fetch 登录。
NET_RETRIES = 3
NET_WAITS = (5, 15)
HTTP_ENV = {
    "GIT_HTTP_LOW_SPEED_LIMIT": "1000",  # 字节每秒
    "GIT_HTTP_LOW_SPEED_TIME": "20",  # 秒：低于上面那个速度这么久就断开
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "never",
}
# 推完之后远端要过几秒才报新的 HEAD。
REMOTE_CHECKS = 4
REMOTE_WAIT = 5
CHECK_DOCS_OK = re.compile(r"^\[OK\] 无必须修复项")
VERIFY_OK = re.compile(r"^\[OK\] \d+ 步全过")
LIST_LIMIT = 30


class Stop(Exception):
    """停在这一步，不往下做。消息就是给人看的原因。"""


@dataclass
class Repo:
    name: str
    root: Path
    message: Path | None
    add: list[str] = field(default_factory=list)
    only: list[str] = field(default_factory=list)
    staged: list[str] = field(default_factory=list)
    hashes: dict[str, str] = field(default_factory=dict)
    commit: str | None = None
    pushed: bool = False


def say(tag: str, text: str) -> None:
    print(f"[{tag}] {text}", flush=True)


def git_env() -> dict[str, str]:
    env = dict(os.environ)
    for key, value in HTTP_ENV.items():
        env.setdefault(key, value)
    return env


def git(repo: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=false", *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=git_env())
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise Stop(f"`git {' '.join(args)}` 在 {repo.name} 失败（{proc.returncode}）：{detail}")
    return proc.stdout


def git_net(repo: Path, *args: str) -> str:
    """要连远端的 git 命令：失败了隔几秒重试，几次都不过才停。"""
    last = ""
    for attempt in range(NET_RETRIES):
        try:
            return git(repo, *args)
        except Stop as exc:
            last = str(exc)
            if attempt < len(NET_WAITS):
                say("..", f"连远端失败，{NET_WAITS[attempt]} 秒后重试：{repo.name} git {args[0]}")
                time.sleep(NET_WAITS[attempt])
    raise Stop(last)


def read_message(path: Path) -> str:
    if not path.is_file():
        raise Stop(f"提交信息文件不存在：{path}")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise Stop(f"提交信息是空的：{path}")
    lines = text.splitlines()
    first = lines[0]
    if not SUBJECT_RE.match(first):
        raise Stop(f"提交信息第一行要写成 `<模块>：<简述>`（全角冒号）：{first}")
    # git 把第一个空行之前的都当标题：正文紧贴着第一行写，一行显示的提交记录里正文也挤进了标题。
    if len(lines) > 1 and lines[1].strip():
        raise Stop(f"提交信息第一行与正文之间要空一行：{path}")
    return text


def status_entries(repo: Path) -> list[tuple[str, str]]:
    """`git status` 的每一项：（两位状态码，路径）。改名只记新路径。"""
    raw = git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    parts = raw.split("\0")
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(parts):
        item = parts[i]
        i += 1
        if len(item) < 4:
            continue
        code, path = item[:2], item[3:]
        if "R" in code or "C" in code:
            i += 1                      # 改名与复制后面还跟一个旧路径
        out.append((code, path))
    return out


def under(path: str, prefixes: list[str]) -> bool:
    norm = [p.replace("\\", "/").rstrip("/") for p in prefixes]
    return any(path == p or path.startswith(p + "/") for p in norm)


def plan_stage(repo: Repo, leave: list[str]) -> tuple[list[str], list[str]]:
    """这个仓这一次会暂存哪些路径、哪些改动留着不提交。没交代过的未跟踪文件当场停下。"""
    entries = status_entries(repo.root)
    untracked = [p for code, p in entries if code == "??"]
    tracked = [p for code, p in entries if code != "??"]
    if repo.only:
        chosen = [p for p in tracked + untracked if under(p, repo.only)]
        missing = [p for p in repo.only if not any(under(q, [p]) for q in tracked + untracked)]
        if missing:
            raise Stop(f"{repo.name} 的 --only 里这几项没有改动：{'、'.join(missing)}")
        # 提交拿的是整个暂存区，早先暂存过、却不在 --only 里的会被一起提交。
        staged_before = [p for code, p in entries if code[0] not in " ?" and p not in chosen]
        if staged_before:
            raise Stop(f"{repo.name} 有已经暂存、却不在 --only 里的：{'、'.join(staged_before)}"
                       f" —— 先 `git restore --staged` 它们，或者列进 --only")
    else:
        chosen = tracked + [p for p in untracked if under(p, repo.add)]
        missing = [p for p in repo.add if not any(under(q, [p]) for q in untracked)]
        if missing:
            raise Stop(f"{repo.name} 的 --add 里这几项不是未跟踪的新文件：{'、'.join(missing)}")
    stray = [p for p in untracked if p not in chosen and not under(p, leave)]
    if stray:
        raise Stop(f"{repo.name} 有没交代过的未跟踪文件（列进 --{'docs' if repo.root == DOCS_ROOT else 'code'}-add，"
                   f"或写进 --leave）：{'、'.join(stray[:LIST_LIMIT])}")
    left = [p for p in tracked if p not in chosen]
    return chosen, left


def fingerprint(repo: Path, paths: list[str]) -> dict[str, str]:
    """每个路径此刻的内容哈希；删掉的记成空串。用来判检查期间工作树有没有变。"""
    existing = [p for p in paths if (repo / p).is_file()]
    out = {p: "" for p in paths}
    if existing:
        proc = subprocess.run(["git", "-C", str(repo), "hash-object", "--stdin-paths"],
                              input="\n".join(existing) + "\n", capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise Stop(f"`git hash-object` 在 {repo.name} 失败：{proc.stderr.strip()}")
        out.update(zip(existing, proc.stdout.split()))
    return out


def ahead_of_remote(repo: Path) -> int:
    return int(git(repo, "rev-list", "--count", f"origin/{BRANCH}..HEAD").strip() or "0")


def preflight(repo: Repo) -> None:
    branch = git(repo.root, "symbolic-ref", "--short", "HEAD").strip()
    if branch != BRANCH:
        raise Stop(f"{repo.name} 不在 {BRANCH} 上（在 {branch}）")
    git_net(repo.root, "fetch", "-q", "origin")
    behind = int(git(repo.root, "rev-list", "--count", f"HEAD..origin/{BRANCH}").strip() or "0")
    if behind:
        raise Stop(f"{repo.name} 落后远端 {behind} 个提交：先看清远端多了什么，再决定怎么合")


def run_check(title: str, root: Path, script: str, ok: re.Pattern[str]) -> None:
    say("..", f"{title}：python {script}")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen([sys.executable, script], cwd=root, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", env=env)
    tail: list[str] = []
    passed = flagged = False
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip("\n")
        tail = (tail + [line])[-15:]
        if ok.match(line):
            passed = True
        if line.startswith(("[OK]", "[FAIL]", "[WARN]", "结果：", "摘要")):
            flagged = flagged or line.startswith("[FAIL]")
            print(f"       {line}", flush=True)
    code = proc.wait()
    if code != 0 or not passed:
        if not flagged:                 # 没打出 [FAIL] 就退了（多半是崩了），把最后几行带出来
            print("\n".join(f"       {l}" for l in tail), flush=True)
        raise Stop(f"{title}没过（退出码 {code}），这一次不提交")
    say("OK", f"{title}过了")


def show(paths: list[str], what: str, repo: Repo) -> None:
    if not paths:
        return
    shown = "、".join(paths[:LIST_LIMIT]) + (f" 等 {len(paths)} 项" if len(paths) > LIST_LIMIT else "")
    say("..", f"{repo.name}{what}：{shown}")


def stage(repo: Repo) -> None:
    # 已经整个暂存好的（例如 `git rm` 过的）不再 add：那个路径既不在工作树也不在暂存区，add 会报找不到。
    pending = {p for code, p in status_entries(repo.root) if code[1] != " "}
    todo = [p for p in repo.staged if p in pending]
    for start in range(0, len(todo), 50):
        git(repo.root, "add", "-A", "--", *todo[start:start + 50])


def commit(repo: Repo) -> None:
    if not git(repo.root, "diff", "--cached", "--name-only").strip():
        say("..", f"{repo.name}没有可提交的改动")
        return
    assert repo.message is not None
    git(repo.root, "commit", "-q", "-F", str(repo.message))
    repo.commit = git(repo.root, "rev-parse", "--short", "HEAD").strip()
    say("OK", f"{repo.name}提交 {repo.commit}")


def push(repo: Repo) -> None:
    if not ahead_of_remote(repo.root):
        say("..", f"{repo.name}和远端一样，不用推")
        return
    git_net(repo.root, "push", "-q", "origin", BRANCH)
    head = git(repo.root, "rev-parse", "HEAD").strip()
    for _ in range(REMOTE_CHECKS):
        time.sleep(REMOTE_WAIT)
        remote = git_net(repo.root, "ls-remote", "origin", f"refs/heads/{BRANCH}").split()
        if remote and remote[0] == head:
            repo.pushed = True
            say("OK", f"{repo.name}已推送，远端是 {head[:7]}")
            return
    raise Stop(f"{repo.name}推送之后远端还不是 {head[:7]}：过一会儿用 `git ls-remote origin` 再看，别急着重推")


def clean_messages(repos: list[Repo]) -> None:
    for repo in repos:
        if repo.message is None or not repo.message.exists():
            continue
        try:
            repo.message.resolve().relative_to(WORKSPACE_TEMP)
        except ValueError:
            continue                    # 不在工作区 temp/ 下的不归它删
        repo.message.unlink()
        say("清理", f"删掉 {repo.message.name}")


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="跑两个仓的检查，过了就提交推送")
    ap.add_argument("--docs", type=Path, help="设计仓的提交信息文件")
    ap.add_argument("--code", type=Path, help="代码仓的提交信息文件")
    ap.add_argument("--docs-add", nargs="+", default=[], metavar="PATH", help="设计仓另外暂存的新文件")
    ap.add_argument("--code-add", nargs="+", default=[], metavar="PATH", help="代码仓另外暂存的新文件")
    ap.add_argument("--docs-only", nargs="+", default=[], metavar="PATH", help="设计仓只暂存这几项")
    ap.add_argument("--code-only", nargs="+", default=[], metavar="PATH", help="代码仓只暂存这几项")
    ap.add_argument("--leave", nargs="+", default=[], metavar="PATH", help="这一次不提交的未跟踪文件或目录")
    ap.add_argument("--dry-run", action="store_true", help="只跑检查、列出要提交什么")
    args = ap.parse_args()
    if args.docs is None and args.code is None:
        ap.error("至少给 --docs 或 --code 之一")
    for side in ("docs", "code"):
        if getattr(args, f"{side}_add") and getattr(args, f"{side}_only"):
            ap.error(f"--{side}-add 与 --{side}-only 只能给一个")
    return args


def main() -> int:
    args = parse_args()
    repos = [Repo("设计仓", DOCS_ROOT, args.docs, args.docs_add, args.docs_only),
             Repo("代码仓", CODE_ROOT, args.code, args.code_add, args.code_only)]
    plan = [r for r in repos if r.message is not None]
    try:
        for repo in plan:
            read_message(repo.message)
        for repo in plan:
            preflight(repo)
            repo.staged, left = plan_stage(repo, args.leave)
            repo.hashes = fingerprint(repo.root, repo.staged)
            show(repo.staged, "要提交", repo)
            show(left, "留着不提交", repo)
            if not repo.staged and not ahead_of_remote(repo.root):
                say("..", f"{repo.name}没有改动，也不比远端多，跳过")
        for repo in repos:
            if repo.message is None and status_entries(repo.root):
                say("WARN", f"{repo.name}有没提交的改动，这一次没给 --{'docs' if repo is repos[0] else 'code'}，不提交它")
        run_check("设计仓检查", DOCS_ROOT, "tools/check_docs.py", CHECK_DOCS_OK)
        code = repos[1]
        if code in plan and code.staged:
            run_check("代码仓验收", CODE_ROOT, "tools/verify.py", VERIFY_OK)
        if args.dry_run:
            say("OK", "预演完：检查过了，上面列的就是要提交的；没暂存、没提交、没推送")
            print("EXIT=0")
            return 0
        for repo in plan:
            # 检查跑的是开头那一刻的工作树；跑的过程中改动变了，提交的就不是检查过的那一份。
            again, _ = plan_stage(repo, args.leave)
            now = fingerprint(repo.root, again)
            changed = sorted(set(again) ^ set(repo.staged)) + sorted(
                p for p in again if p in repo.hashes and now[p] != repo.hashes[p])
            if changed:
                raise Stop(f"{repo.name} 在检查期间改动变了：{'、'.join(changed[:LIST_LIMIT])} —— 看清再重跑")
            if repo.staged:
                stage(repo)
            commit(repo)
        for repo in plan:
            push(repo)
        clean_messages(plan)
    except Stop as exc:
        say("FAIL", str(exc))
        done = [f"{r.name} {r.commit}" for r in plan if r.commit]
        if done:
            say("..", f"已经提交、还没推上去的：{'、'.join(done)}；修好之后重跑会补推送")
        print("EXIT=1")
        return 1
    parts = []
    for repo in plan:
        if repo.commit:
            parts.append(f"{repo.name} {repo.commit}{' 已推送' if repo.pushed else ''}（{len(repo.staged)} 项）")
        elif repo.pushed:
            parts.append(f"{repo.name} 补推送完")
        else:
            parts.append(f"{repo.name} 没有可提交的")
    print(f"\n结果：{'／'.join(parts)}")
    print("[OK] 提交推送完成")
    print("EXIT=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
