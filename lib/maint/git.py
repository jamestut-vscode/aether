"""Git helpers for the commands in bin/.

Standard library only. Has to run on Python 3.9, which macOS ships.
"""

import os
import re
import subprocess
import sys

# Upstream's hooks, signing and submodule recursion must not take part in what the tools do.
# rerere remembers how a conflict was resolved and reuses that on the next rebuild.
CONFIG = {
    "core.hooksPath": os.devnull,
    "commit.gpgSign": "false",
    "submodule.recurse": "false",
    "advice.detachedHead": "false",
    "rerere.enabled": "true",
    "rerere.autoUpdate": "true",
}

# Generated commits have a fixed author and date, so that the same input always gives the same commit.
GENERATED_BY = ("Aether tooling", "aether@localhost")


class MaintError(Exception):
    """An error to show to the user without a traceback."""


def run_main(main):
    """Run a command's main function and turn MaintError into a message and exit code 2."""
    try:
        sys.exit(main() or 0)
    except MaintError as e:
        sys.stdout.flush()
        print("error: {}".format(e), file=sys.stderr)
        sys.exit(2)


class Git:
    def __init__(self, path):
        self.path = str(path)

    def run(self, *args, input=None, env=None, check=True):
        """Run git and return the finished process, with text output."""
        cmd = ["git", "-C", self.path]
        for key, value in CONFIG.items():
            cmd += ["-c", "{}={}".format(key, value)]
        result = subprocess.run(
            cmd + list(args), input=input, env=dict(os.environ, **(env or {})), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, encoding="utf-8", errors="surrogateescape")
        if check and result.returncode:
            raise MaintError("git {} failed in {}:\n{}".format(
                " ".join(args), self.path, (result.stdout + result.stderr).strip()))
        return result

    def __call__(self, *args, **kwargs):
        """Run git and return its output without the final newline."""
        return self.run(*args, **kwargs).stdout.rstrip("\n")

    def ok(self, *args):
        return self.run(*args, check=False).returncode == 0

    def commit(self, ref):
        """The commit a ref names, or None."""
        return self("rev-parse", "--verify", "--quiet", ref + "^{commit}", check=False) or None

    def branches(self, *patterns):
        """Local branches as {name without refs/heads/: commit}."""
        out = self("for-each-ref", "--format=%(refname) %(objectname)", *["refs/heads/" + p for p in patterns])
        pairs = (line.split(" ") for line in out.splitlines())
        return {name[len("refs/heads/"):]: sha for name, sha in pairs}

    def file(self, name):
        """The path of a file in the git directory."""
        return os.path.join(self.path, self("rev-parse", "--git-path", name))

    def commit_tree(self, tree, parents, message, date):
        """Make a generated commit."""
        env = {}
        for role in ("AUTHOR", "COMMITTER"):
            env["GIT_{}_NAME".format(role)], env["GIT_{}_EMAIL".format(role)] = GENERATED_BY
            env["GIT_{}_DATE".format(role)] = "@{} +0000".format(date)
        args = [a for p in parents for a in ("-p", p)]
        return self("commit-tree", "--no-gpg-sign", tree, *args, "-F", "-", input=message, env=env)

    def is_shallow(self):
        return self("rev-parse", "--is-shallow-repository") == "true"

    def fetch_upstream(self, name):
        """Get a tag or a full commit hash from the upstream remote and return its commit, or None."""
        depth = ["--depth=1"] if self.is_shallow() else []
        if re.fullmatch("[0-9a-f]{40}", name):
            spec, ref = name, name
        else:
            ref = "refs/tags/" + name
            spec = "{0}:{0}".format(ref)
        if not self.ok("fetch", "--quiet", "--no-tags", *depth, "upstream", spec):
            return None
        return self.commit(ref)


REBUILD_STATE = "aether-rebuild.json"


def require_clean(git):
    changes = git("status", "--porcelain", "--untracked-files=no", "--ignore-submodules=all")
    if changes:
        raise MaintError("{} has uncommitted changes, commit or discard them first:\n{}".format(git.path, changes))


def current_checkout(git):
    """What is checked out: a branch name, or a commit when HEAD is detached."""
    return git("symbolic-ref", "--short", "--quiet", "HEAD", check=False) or git("rev-parse", "HEAD")


class Checkout:
    """Use the checkout for other commits for a while: refuses a dirty one, and puts back what was there."""

    def __init__(self, git):
        self.git = git

    def __enter__(self):
        if os.path.exists(self.git.file(REBUILD_STATE)):
            raise MaintError("a rebuild is paused; finish it with --resume or drop it with --abort first")
        require_clean(self.git)
        self.original = current_checkout(self.git)
        return self

    def go(self, commit):
        self.git("checkout", "--quiet", "--detach", commit)

    def __exit__(self, *_):
        # Nothing is lost: the checkout was clean at the start, so any change was made by a step.
        self.git("reset", "--hard", "--quiet")
        self.git("checkout", "--quiet", self.original)
