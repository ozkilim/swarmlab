"""Git plumbing: one private worktree per role, committing only an idea's allowed files, merging into main."""
import subprocess
from pathlib import Path

from .core import home

GIT_ID = []          # set by the CLI from --git-name/--git-email or the problem's git config


def git(*args, cwd, check=True):
    r = subprocess.run(["git"] + list(args), cwd=str(cwd), capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), r.stderr.strip() or r.stdout.strip()))
    return r


def ident():
    return GIT_ID


def main_root(start):
    """The main checkout of the repository containing `start` (worktrees share its .git)."""
    start = Path(start).resolve()
    common = git("rev-parse", "--git-common-dir", cwd=start).stdout.strip()
    p = Path(common)
    if not p.is_absolute():
        p = (start / p).resolve()
    return p.parent


def worktree(root, name, branch="main"):
    """A private checkout for one role, on branch swarm/<name>, brought up to date with main."""
    wt = home() / "wt" / name
    if not wt.exists():
        wt.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "prune", cwd=root, check=False)
        git("worktree", "add", "-B", "swarm/" + name, str(wt), branch, cwd=root)
    clean(wt)
    r = git(*ident(), "merge", "--no-edit", "-q", branch, cwd=wt, check=False)
    if r.returncode:
        git("merge", "--abort", cwd=wt, check=False)
        raise RuntimeError("worktree %s cannot merge %s: %s" % (name, branch, r.stdout + r.stderr))
    return wt


def clean(wt):
    git("reset", "--hard", "-q", cwd=wt, check=False)
    git("clean", "-fdq", cwd=wt, check=False)


def commit_files(wt, patterns, message):
    """Commit only files matching `patterns`; everything else the session changed is thrown away."""
    files = sorted({str(f.relative_to(wt)) for pat in patterns for f in wt.glob(pat) if f.is_file()})
    if not files:
        raise RuntimeError("no files to commit")
    git("add", "-f", "--", *files, cwd=wt)
    git(*ident(), "commit", "-q", "-m", message, cwd=wt)
    sha = git("rev-parse", "HEAD", cwd=wt).stdout.strip()
    clean(wt)
    return sha
