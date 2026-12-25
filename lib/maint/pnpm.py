"""Read pnpm's lockfiles and pnpm-workspace.yaml.

Python has no YAML module, so this only knows the part of YAML that pnpm writes: nested mappings and lists, {} or [] on one line, and text blocks with "|-" or ">-". Everything else raises an error. All scalars are returned as text.
"""

import json
import re

from .git import MaintError

_QUOTED = r"'(?:[^']|'')*'|\"(?:[^\"\\]|\\.)*\""
_PLAIN = r"[^\s'\"#{}\[\],&*!|>%@`:-](?:[^:#]|:(?! |$)|(?<! )#)*"
_KEY = re.compile(r"({}|{}):(?: +(.*))?$".format(_QUOTED, _PLAIN))
_FLOW_ITEM = r"(?:" + _QUOTED + r"|[^\s'\"{}\[\],](?:[^{}\[\],]*[^\s{}\[\],])?)"
_FLOW_ITEMS = _FLOW_ITEM + "(?:, " + _FLOW_ITEM + ")*"
_FLOW = re.compile(r"\{" + _FLOW_ITEMS + r"\}|\[" + _FLOW_ITEMS + r"\]")


def _scalar(text):
    if re.fullmatch(_QUOTED, text):
        return text[1:-1].replace("''", "'") if text[0] == "'" else json.loads(text)
    if not text or text[0] in "'\"#{}[],&*!|>%@`" or text.startswith(("- ", "? ")) or ": " in text or " #" in text or text.endswith(":"):
        raise ValueError("unsupported value " + text)
    return text


def _value(text):
    if text in ("{}", "[]"):
        return {} if text == "{}" else []
    if text[0] not in "{[":
        return _scalar(text)
    if not _FLOW.fullmatch(text):
        raise ValueError("unsupported value " + text)
    items = re.findall(_FLOW_ITEM, text[1:-1])
    if text[0] == "[":
        return [_scalar(item) for item in items]
    result = {}
    for item in items:
        key, colon, value = item.partition(": ")
        if not colon:
            raise ValueError("unsupported value " + text)
        _add(result, _scalar(key), _scalar(value))
    return result


def _add(mapping, key, value):
    if key in mapping:
        raise ValueError("duplicate key " + key)
    mapping[key] = value


def parse(text, where):
    """The last document of a file, as dicts, lists and strings."""
    root, number = {}, 0
    # The open mappings and lists as [indentation, value]. The value of a key without one is only known at the next line.
    stack, pending = [(0, root)], None
    block = None  # the indentation of the key whose text block is being read
    try:
        for number, line in enumerate(text.splitlines(), 1):
            content = line.strip(" ")
            indent = len(line) - len(line.lstrip(" "))
            if not content or block is None and content.startswith("#"):
                continue
            if block is not None and indent > block:
                continue
            block = None
            if line == "---":
                if pending:
                    raise ValueError("the key before this has no value")
                root = {}
                stack = [(0, root)]
                continue
            is_item = content.startswith("- ")
            if pending:
                parent, key = pending
                if indent <= stack[-1][0]:
                    raise ValueError("the key before this has no value")
                container = [] if is_item else {}
                _add(parent, key, container)
                stack.append((indent, container))
                pending = None
            while indent < stack[-1][0]:
                stack.pop()
            at, container = stack[-1]
            if indent != at or is_item != isinstance(container, list):
                raise ValueError("unexpected indentation")
            if is_item:
                container.append(_scalar(content[2:].strip(" ")))
                continue
            match = _KEY.match(content)
            if not match:
                raise ValueError("not a key with a value")
            key, value = _scalar(match.group(1)), match.group(2)
            if value in ("|-", ">-"):  # only messages for the user are written like this, so the text is left out
                _add(container, key, "")
                block = indent
            elif value:
                _add(container, key, _value(value))
            else:
                pending = container, key
        if pending:
            raise ValueError("the last key has no value")
    except ValueError as e:
        raise MaintError("{} line {}: {}".format(where, number, e))
    return root


def split_key(key):
    """"name@version(peers)" as (name, version)."""
    name, _, version = key.partition("(")[0][1:].partition("@")
    return key[0] + name, version


class Lock:
    """A pnpm-lock.yaml. The document with the version of pnpm, which pnpm writes before the actual lockfile, is skipped."""

    def __init__(self, text, where):
        self.where = where
        data = parse(text, where)
        if not str(data.get("lockfileVersion")).startswith("9."):
            raise MaintError("{} has the unknown version {}".format(where, data.get("lockfileVersion")))
        missing = [name for name in ("importers", "packages", "snapshots") if not isinstance(data.get(name), dict)]
        if missing:
            raise MaintError("{} has no {}".format(where, ", ".join(missing)))
        self.importers, self.packages, self.snapshots = data["importers"], data["packages"], data["snapshots"]
        self.ignored = data.get("ignoredOptionalDependencies", [])

    @staticmethod
    def _key(name, version):
        """The key of a dependency in snapshots, or None for a folder of the workspace."""
        if version.startswith("link:"):
            return None
        plain = version.partition("(")[0]
        # An alias has the name of the actual package. A URL or a file is a version.
        alias = "@" in plain[1:] and not re.match(r"[a-z+]+:", plain)
        return version if alias else "{}@{}".format(name, version)

    def _dependencies(self, item):
        for kind in ("dependencies", "optionalDependencies"):
            for name, value in item.get(kind, {}).items():
                key = self._key(name, value["version"] if isinstance(value, dict) else value)
                if key:
                    yield name, key

    def package(self, key):
        """(name, version, entry in packages) for a key of snapshots."""
        plain = key.partition("(")[0]
        entry = self.packages.get(plain)
        if entry is None or key not in self.snapshots:
            raise MaintError("{} has no entry for {}".format(self.where, key))
        name, version = split_key(key)
        return name, entry.get("version", version), entry

    def dependencies(self, key):
        """The direct dependencies of a package, as {name: key}."""
        return dict(self._dependencies(self.snapshots[key]))

    def production(self, importer):
        """The keys of all packages that a folder of the workspace needs, without its development dependencies."""
        if importer not in self.importers:
            raise MaintError("{} has no {}".format(self.where, importer))
        found, queue = {}, [key for _, key in self._dependencies(self.importers[importer])]
        while queue:
            key = queue.pop()
            if key not in found:
                found[key] = True
                self.package(key)
                queue += self.dependencies(key).values()
        return sorted(found)

    def version(self, importer, name):
        """The version of a direct dependency, or None."""
        key = dict(self._dependencies(self.importers.get(importer, {}))).get(name)
        return key and self.package(key)[1]
