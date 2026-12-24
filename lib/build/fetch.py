"""Pinned downloads. Each has a checksum, is kept in work/cache/downloads and is checked again on every use."""

import base64
import hashlib
import os
import shutil
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import namedtuple
from pathlib import Path

from maint.git import MaintError

ATTEMPTS = 3

# checksum is "sha256-<hex>" as in the usual lists of checksums, or "sha512-<base64>" as in npm's lockfiles.
# fallbacks are other URLs with the same file, for when the first one is gone.
Download = namedtuple("Download", "url checksum fallbacks", defaults=((),))


def npm(name, version, checksum):
    return Download("https://registry.npmjs.org/{}/-/{}-{}.tgz".format(name, name.split("/")[-1], version), checksum)


def file_checksum(path, like):
    """The checksum of a file, written in the same way as another checksum."""
    kind = like.partition("-")[0]
    if kind not in ("sha256", "sha512"):
        raise MaintError("not a checksum: {}".format(like))
    digest = hashlib.new(kind)
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return kind + "-" + (digest.hexdigest() if kind == "sha256" else base64.b64encode(digest.digest()).decode())


class Cache:
    def __init__(self, folder, offline=False):
        self.folder = Path(folder)
        self.offline = offline
        self.lock = threading.Lock()  # modules are built in parallel and share archives

    @staticmethod
    def name(download):
        """The name in the cache. It changes with the checksum."""
        digest = hashlib.sha256(repr((download.url, download.checksum)).encode()).hexdigest()[:12]
        return digest + "-" + download.url.rsplit("/", 1)[-1]

    def get(self, download):
        """The path of a download that has the right checksum. Raises when there is none."""
        name = self.name(download)
        path = self.folder / "downloads" / name
        if not path.exists():
            if self.offline:
                raise MaintError("missing download: {} is not in the cache, and --offline is set".format(download.url))
            path.parent.mkdir(parents=True, exist_ok=True)
            handle, part = tempfile.mkstemp(prefix=name + ".", suffix=".part", dir=str(path.parent))
            os.close(handle)
            try:
                self._fetch(download, part)
                os.replace(part, str(path))
            finally:
                if os.path.exists(part):
                    os.remove(part)
        self._check(download, path)
        return path

    def _fetch(self, download, path):
        """Try each URL. When all fail, raise the errors of all of them."""
        problems = []
        for url in (download.url,) + tuple(download.fallbacks):
            print("downloading {}".format(url), flush=True)
            try:
                self._transfer(url, path)
                return self._check(download._replace(url=url), path)
            except MaintError as e:
                problems.append(str(e))
        raise MaintError("\n".join(problems))

    @staticmethod
    def _check(download, path):
        actual = file_checksum(path, download.checksum)
        if actual != download.checksum:
            raise MaintError("wrong checksum: {}\n  expected: {}\n  actual:   {}{}".format(
                download.url, download.checksum, actual,
                "" if str(path).endswith(".part") else "\n  Delete {} to download it again.".format(path)))

    @staticmethod
    def _transfer(url, path):
        for attempt in range(1, ATTEMPTS + 1):
            try:
                with urllib.request.urlopen(url, timeout=60) as response, open(path, "wb") as f:
                    shutil.copyfileobj(response, f)
                    size = response.headers.get("Content-Length")
                    if size and f.tell() != int(size):
                        raise OSError("the connection closed early")
                return
            except OSError as e:  # includes URLError and timeouts
                if attempt == ATTEMPTS or isinstance(e, urllib.error.HTTPError) and e.code < 500:
                    raise MaintError("missing download: {}: {}".format(url, e))
                time.sleep(2 * attempt)

    def unpack(self, download, strip=1):
        """The folder with the contents of a tar archive, without the first folders of each path."""
        folder = self.folder / "unpacked" / self.name(download)
        with self.lock:
            if not folder.exists():
                archive = self.get(download)
                folder.parent.mkdir(parents=True, exist_ok=True)
                temporary = tempfile.mkdtemp(prefix=folder.name + ".", dir=str(folder.parent))
                try:
                    extract(archive, temporary, strip)
                    os.replace(temporary, str(folder))
                finally:
                    shutil.rmtree(temporary, ignore_errors=True)
        return folder


def extract(archive, folder, strip=1):
    with tarfile.open(str(archive)) as tar:
        members = []
        for member in tar.getmembers():
            parts = member.name.split("/")[strip:]
            if parts and ".." not in parts:
                member.name = "/".join(parts)
                members.append(member)
        # The filter refuses paths outside the folder. Older versions of Python do not have it.
        options = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        tar.extractall(str(folder), members, **options)
