"""Change single values in a JSON file and leave the rest of its text as it is.

Loading and dumping a file such as package.json would reformat lines that upstream wrote differently, and every such line can conflict later.
"""

import json
import re

from .git import MaintError

_SPACE = re.compile(r"\s*")
_DECODER = json.JSONDecoder()


class JsonFile:
    def __init__(self, path):
        self.path = str(path)
        with open(self.path, encoding="utf-8", newline="") as f:
            self.text = f.read()
        json.loads(self.text)

    def _members(self, start):
        """Yield (key, key start, value start, value end) for the object at a position."""
        skip = lambda pos: _SPACE.match(self.text, pos).end()
        if self.text[start] != "{":
            raise MaintError("{}: expected an object at offset {}".format(self.path, start))
        pos = skip(start + 1)
        while self.text[pos] != "}":
            key_start = pos
            key, pos = _DECODER.raw_decode(self.text, pos)
            value_start = skip(skip(pos) + 1)
            _, end = _DECODER.raw_decode(self.text, value_start)
            yield key, key_start, value_start, end
            pos = skip(end)
            if self.text[pos] == ",":
                pos = skip(pos + 1)

    def _find(self, keys):
        """Start and end of the value at a path of keys, or None."""
        span = (_SPACE.match(self.text).end(), None)
        for key in keys:
            span = next(((s, e) for k, _, s, e in self._members(span[0]) if k == key), None)
            if span is None:
                return None
        return span

    def get(self, *keys):
        span = self._find(keys)
        return None if span is None else _DECODER.raw_decode(self.text, span[0])[0]

    def set(self, *keys, value):
        """Replace the value of a key that has to exist."""
        span = self._find(keys)
        if span is None:
            raise MaintError("{} has no {!r} any more; adapt the step to what upstream does now".format(
                self.path, ".".join(keys)))
        if self.get(*keys) != value:
            self.text = self.text[:span[0]] + json.dumps(value, ensure_ascii=False) + self.text[span[1]:]

    def add(self, key, value):
        """Append a key to the top level object, or accept it when it already has this value."""
        old = self.get(key)
        if old == value:
            return
        if old is not None:
            raise MaintError("{} now has its own {!r}; adapt the step to what upstream does now".format(self.path, key))
        *_, (_, key_start, _, end) = self._members(_SPACE.match(self.text).end())
        indent = self.text[self.text.rindex("\n", 0, key_start) + 1:key_start]
        text = json.dumps(value, ensure_ascii=False, indent=indent).replace("\n", "\n" + indent)
        self.text = "{},\n{}{}: {}{}".format(self.text[:end], indent, json.dumps(key), text, self.text[end:])

    def remove(self, key):
        """Remove a key of the top level object, or accept that it is gone."""
        members = list(self._members(_SPACE.match(self.text).end()))
        index = next((i for i, member in enumerate(members) if member[0] == key), None)
        if index is None:
            return
        if index + 1 < len(members):
            start, end = members[index][1], members[index + 1][1]
        elif index:
            start, end = members[index - 1][3], members[index][3]
        else:
            start, end = members[index][1], members[index][3]
        self.text = self.text[:start] + self.text[end:]

    def save(self):
        json.loads(self.text)
        with open(self.path, "w", encoding="utf-8", newline="") as f:
            f.write(self.text)
