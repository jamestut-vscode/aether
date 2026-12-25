"""A source: an upstream project, its fork with the custom branches, and the steps that make them."""

import ast
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections import OrderedDict, namedtuple
from pathlib import Path

from .git import Checkout, Git, MaintError
from .pnpm import Lock

ROOT = Path(__file__).resolve().parents[2]
TRAILER = "Aether-Step"
FINAL = "@final"
INTEGRATION = "integration"
VERSION_FILE = "package.json"

Step = namedtuple("Step", "branch kind name")
Commit = namedtuple("Commit", "sha parents title trailers")


def label(step):
    """A step as it is written in steps.list and in the trailer of its commit."""
    return " ".join(step)


def add_source_argument(parser):
    names = sorted(p.parent.name for p in ROOT.glob("sources/*/steps.list"))
    parser.add_argument("source", choices=names, help="the source to work on: " + ", ".join(names))


class Source:
    def __init__(self, name):
        self.name = name
        self.dir = ROOT / "sources" / name
        self.config = json.loads((self.dir / "config.json").read_text(encoding="utf-8"))
        self.path = ROOT / "work" / name
        self.git = Git(self.path)
        self.base_name, self.base = self._read_pointer("base")
        self._read_steps()

    # ---- files in sources/<name>

    def _read_pointer(self, file):
        """Read a "<name> <commit>" file: base or source.lock."""
        path = self.dir / file
        if not path.exists():
            return None, None
        words = path.read_text(encoding="utf-8").split()
        if len(words) != 2 or not re.fullmatch("[0-9a-f]{40}", words[1]):
            raise MaintError("{} has to be one line: <name> <full commit hash>".format(path.relative_to(ROOT)))
        return words

    def lock(self):
        return self._read_pointer("source.lock")

    def write_pointer(self, file, name, commit):
        """Write a "<name> <commit>" file and return its path from the repository root."""
        path = self.dir / file
        path.write_text("{} {}\n".format(name, commit), encoding="utf-8")
        return path.relative_to(ROOT)

    def _read_steps(self):
        self.branches = OrderedDict()
        self.finals = []
        seen = set()
        for number, line in enumerate((self.dir / "steps.list").read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip() or line.startswith("#"):
                continue
            where = "sources/{}/steps.list line {}".format(self.name, number)
            if not re.fullmatch(r"(@final script|[a-z0-9-]+(/[a-z0-9-]+)? (pick|script)) [a-z0-9-]+", line):
                raise MaintError("{}: expected <branch> <pick|script> <step>: {}".format(where, line))
            step = Step(*line.split(" "))
            if (step.branch, step.name) in seen:
                raise MaintError("{}: {} is listed twice".format(where, line))
            seen.add((step.branch, step.name))
            if step.kind == "script" and not self.script(step).is_file():
                raise MaintError("{}: steps/{}.py does not exist".format(where, step.name))
            if step.branch == FINAL:
                self.finals.append(step)
            else:
                self.branches.setdefault(step.branch, []).append(step)

    def script(self, step):
        return self.dir / "steps" / (step.name + ".py")

    # ---- the npm package that VSCode uses, for a source with "npmPackage" in config.json

    def version_in_vscode(self):
        """The version that upstream's lockfile at the base of VSCode has, or None when work/vscode does not have that base."""
        vscode = Source("vscode")
        if not (vscode.path / ".git").exists() or vscode.git.commit(vscode.base) is None:
            return None
        name = "pnpm-lock.yaml"
        lock = Lock(vscode.git("show", "{}:{}".format(vscode.base, name)), "{} of VSCode {}".format(name, vscode.base_name))
        version = lock.version(".", self.config["npmPackage"])
        if version is None:
            raise MaintError("VSCode {} no longer uses {}".format(vscode.base_name, self.config["npmPackage"]))
        return version

    def npm_commit(self, version):
        """The commit that a version on npm was published from. Upstream has no tags for beta versions."""
        url = "https://registry.npmjs.org/{}/{}".format(self.config["npmPackage"].replace("/", "%2f"), version)
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                commit = json.loads(response.read().decode("utf-8")).get("gitHead")
        except urllib.error.URLError as e:
            raise MaintError("cannot look up {} {} on npm: {}".format(self.config["npmPackage"], version, e))
        if not re.fullmatch("[0-9a-f]{40}", commit or ""):
            raise MaintError("npm has no commit for {} {}".format(self.config["npmPackage"], version))
        return commit

    # ---- commits in the checkout

    def require_checkout(self):
        if not (self.path / ".git").exists():
            raise MaintError("work/{0} does not exist; run bin/setup {0}".format(self.name))
        version = [int(n) for n in re.findall(r"\d+", self.git("version"))[:2]]
        if version < [2, 38]:
            raise MaintError("git 2.38 or newer is needed")
        if self.git.commit(self.base) is None:
            raise MaintError("the base {} is not in work/{}; run bin/setup {}".format(
                self.base_name, self.name, self.name))

    def commits(self, base, tip, *args):
        """The commits after base up to tip, oldest first."""
        fields = "%H%x1f%P%x1f%s%x1f%(trailers:key={},valueonly,separator=%x1e)%x00".format(TRAILER)
        out = self.git("log", "--reverse", "--topo-order", "--format=" + fields, *args, "{}..{}".format(base, tip))
        result = []
        for record in out.split("\0"):
            if record.strip():
                sha, parents, title, trailers = record.strip("\n").split("\x1f")
                result.append(Commit(sha, parents.split(), title, trailers.split("\x1e") if trailers else []))
        return result

    def check_branch(self, branch, tip):
        """Problems of one custom branch, as a list of texts."""
        if tip is None:
            return ["the branch does not exist"]
        if not self.git.ok("merge-base", "--is-ancestor", self.base, tip):
            return ["not built on the base {}; run bin/rebuild {} <tag>".format(self.base_name, self.name)]
        problems, found, parent = [], [], self.base
        for commit in self.commits(self.base, tip):
            where = "{} {}".format(commit.sha[:10], commit.title)
            if commit.parents != [parent]:
                problems.append("not a straight line of commits from the base: " + where)
            parent = commit.sha
            if len(commit.trailers) != 1:
                problems.append("{} {} trailers instead of one: {}".format(len(commit.trailers), TRAILER, where))
            found += commit.trailers
        expected = [label(s) for s in self.branches[branch]]
        for name in found:
            if name not in expected:
                problems.append("step is not in steps.list for this branch: " + name)
            elif found.count(name) > 1:
                problems.append("step has more than one commit: " + name)
        problems += ["step has no commit: " + name for name in expected if name not in found]
        if not problems and found != expected:
            problems.append("steps are not in the order of steps.list: " + ", ".join(n.split(" ")[-1] for n in found))
        return problems

    def check_branches(self):
        """Check all custom branches. Returns ({branch: tip}, {branch: problems})."""
        refs = self.git.branches("custom/")
        tips = {b: refs.pop("custom/" + b, None) for b in self.branches}
        problems = OrderedDict((b, self.check_branch(b, tip)) for b, tip in tips.items())
        for ref in refs:
            problems[ref[len("custom/"):]] = ["the branch is not in steps.list"]
        return tips, OrderedDict((b, p) for b, p in problems.items() if p)

    # ---- building

    def run_script(self, step):
        """Run a script step in the checkout. It may only change files that git already tracks."""
        list_untracked = lambda: set(self.git("ls-files", "--others", "--exclude-standard").splitlines())
        untracked = list_untracked()
        result = subprocess.run([sys.executable, str(self.script(step))], cwd=str(self.path),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        if result.returncode:
            self.git("reset", "--hard", "--quiet")  # the checkout was clean before the step
            raise MaintError("steps/{}.py failed:\n{}".format(step.name, result.stdout.strip()))
        created = list_untracked() - untracked
        if created:
            raise MaintError("steps/{}.py may only change existing files, but it created: {}".format(
                step.name, ", ".join(sorted(created))))

    def commit_script(self, step, date):
        """Run a script step on the commit that is checked out, commit the result and check that out."""
        parent = self.git("rev-parse", "HEAD")
        self.run_script(step)
        self.git("add", "--update")
        if self.git.ok("diff", "--cached", "--quiet", "HEAD"):
            raise MaintError("steps/{}.py changed nothing; remove the step if upstream made it obsolete".format(step.name))
        text = ast.get_docstring(ast.parse(self.script(step).read_text(encoding="utf-8")))
        if not text:
            raise MaintError("steps/{}.py needs a docstring, it is the commit message".format(step.name))
        message = "{}\n\n{}: {}\n".format(text.strip(), TRAILER, label(step))
        commit = self.git.commit_tree(self.git("write-tree"), [parent], message, date)
        self.git("update-ref", "--no-deref", "HEAD", commit)
        return commit

    def build(self):
        """Merge all branches onto the base, run the @final steps and return the resulting commit.

        The same branches, scripts and versions always give the same commit. No branch is changed.
        """
        self.require_checkout()
        with Checkout(self.git) as checkout:
            tips, problems = self.check_branches()
            if problems:
                raise MaintError("the custom branches are not in order; run bin/check {}".format(self.name))
            dates = self.git("log", "--no-walk", "--format=%ct", self.base, *tips.values()).split()
            date = max(int(d) for d in dates)
            commit = self.base
            for branch, tip in tips.items():
                commit = self._merge(commit, branch, tip, date)
            print("Merged {} branches onto {}".format(len(tips), self.base_name))
            checkout.go(commit)
            for step in self.finals:
                commit = self.commit_script(step, date)
                print("Ran steps/{}.py".format(step.name))
        return commit

    def _merge(self, commit, branch, tip, date):
        result = self.git.run("merge-tree", "--write-tree", "--name-only", "--no-messages", commit, tip, check=False)
        lines = result.stdout.splitlines()
        if result.returncode == 1:
            files = lines[1:]
            others = [b for b in self.branches if b != branch and self.git(
                "diff", "--name-only", self.base, "custom/" + b, "--", *files)]
            raise MaintError(
                "custom/{} conflicts with branches merged before it, in:\n  {}\nBranches that change the same files: {}\n"
                "Dependent changes have to share a branch.".format(branch, "\n  ".join(files), ", ".join(others)))
        if result.returncode:
            raise MaintError("git merge-tree failed: " + result.stderr.strip())
        return self.git.commit_tree(lines[0], [commit, tip], "Merge custom/{}\n".format(branch), date)

    def check_build(self, commit, tips):
        """Problems of the integration branch: stale merges, missing steps and script leftovers."""
        merged, steps = [], []
        for c in self.commits(self.base, commit, "--first-parent"):
            if len(c.parents) == 2:
                merged.append(c.parents[1])
            else:
                steps += c.trailers or ["{} without a trailer".format(c.sha[:10])]
        if merged != list(tips.values()):
            return ["does not match the custom branches; run bin/integrate {}".format(self.name)]
        if steps != [label(s) for s in self.finals]:
            return ["does not have the @final steps of steps.list; run bin/integrate {}".format(self.name)]
        problems = []
        with Checkout(self.git) as checkout:
            checkout.go(commit)
            for step in self.finals:
                try:
                    self.run_script(step)
                except MaintError as e:
                    problems.append(str(e))
                changed = self.git("diff", "--name-only", "--ignore-submodules=all")
                if changed:
                    problems.append("steps/{}.py still finds something to change in {}".format(
                        step.name, ", ".join(changed.splitlines())))
                    self.git("reset", "--hard", "--quiet")
        return problems
