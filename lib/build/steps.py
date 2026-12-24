"""Build steps that are skipped when nothing they depend on has changed."""

import hashlib
import json
import os
import shutil
import time
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def code(*names):
    """A digest of files in lib/build, for steps whose result depends on them."""
    return digest([(Path(__file__).parent / (name + ".py")).read_text(encoding="utf-8") for name in names])


def remove(path):
    path = Path(path)
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(str(path))
    elif path.is_symlink() or path.exists():
        path.unlink()


def fingerprint(path):
    """Changes when a file in the folder is added, removed or modified."""
    path, entries = str(path), []
    for folder, names, files in os.walk(path):
        names.sort()
        for name in sorted(files) + [n for n in names if os.path.islink(os.path.join(folder, n))]:
            stat = os.lstat(os.path.join(folder, name))
            entries.append((os.path.relpath(os.path.join(folder, name), path), stat.st_size, stat.st_mode, stat.st_mtime_ns))
    if not entries and os.path.isfile(path):
        stat = os.stat(path)
        entries.append((stat.st_size, stat.st_mtime_ns))
    return digest(entries)


def duration(seconds):
    return "{:.0f} s".format(seconds) if seconds < 100 else "{:.0f} min {:02.0f} s".format(seconds // 60, seconds % 60)


class Steps:
    """Remembers for each step what it was made from and what it made.

    The record of a step is removed before the step starts and written after it has finished, so an interrupted step runs again.
    """

    def __init__(self, folder):
        self.folder = Path(folder)

    def run(self, name, inputs, outputs, action, clean=True):
        """Run the action, unless it has run with the same inputs and its outputs are still as it left them. Returns the key of the inputs.

        With clean, old outputs are removed first and changes to them are noticed. Without it, they only have to exist.
        """
        key, record = digest(inputs), self.folder / (name + ".json")
        state = lambda: [(fingerprint(o) if clean else True) if Path(o).exists() else None for o in outputs]
        try:
            old = json.loads(record.read_text(encoding="utf-8"))
            if old["key"] == key and old["outputs"] == state() and None not in old["outputs"]:
                print("{}: up to date".format(name), flush=True)
                return key
        except (OSError, ValueError, KeyError):
            pass
        remove(record)
        if clean:
            for output in outputs:
                remove(output)
        print("{} ...".format(name), flush=True)
        start = time.time()
        action()
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"key": key, "outputs": state()}), encoding="utf-8")
        print("{}: done in {}".format(name, duration(time.time() - start)), flush=True)
        return key
