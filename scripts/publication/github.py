"""Fetch public snapshots and submit reviewed JSON through a separate, explicit command."""
import json
import os
import re
import sys
from http.client import HTTPException, HTTPSConnection
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from hvkurs_public.catalog import ASSETS, read_catalog
from scripts.catalog.common import PUBLIC_FILES, data_lock, file_hash, write_json

REPO = "aviborg/hvkurs"
RESOURCES = [f"data/{name}" for name in PUBLIC_FILES] + [f"site/{name}" for name in ASSETS]


def api(path, payload=None, *, token=None):
    """Only send credentials to the GitHub API, never to archive downloads."""
    headers = {"User-Agent": "hvkurs-import", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
    connection = HTTPSConnection("api.github.com", timeout=15)
    try:
        connection.request("GET" if payload is None else "POST", f"/repos/{REPO}/{path}",
                           None if payload is None else json.dumps(payload), headers)
        response = connection.getresponse()
        if response.status not in (200, 201):
            raise OSError(f"GitHub {path}: HTTP {response.status} {response.reason}")
        return json.loads(response.read())
    except HTTPException as exc:
        raise OSError(f"GitHub {path}: {exc}") from exc
    finally:
        connection.close()


def main_sha():
    sha = api("commits/main").get("sha", "")
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid GitHub commit ID.")
    return sha


def hashes(folder):
    return {name: file_hash(folder / name) for name in RESOURCES}


def cached(cache):
    pointer = cache / "current.json"
    if not pointer.is_file():
        raise ValueError("No cached website available. Connect and run python -m scripts.catalog fetch.")
    sha = json.loads(pointer.read_bytes())
    if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid cached website revision.")
    return verified(cache / sha)


def verified(folder):
    expected = json.loads((folder / "hashes.json").read_bytes())
    if hashes(folder) != expected:
        raise ValueError("Website cache is incomplete or modified.")
    read_catalog(folder / "data")
    return folder


def download(sha, folder):
    url = f"https://codeload.github.com/{REPO}/zip/{sha}"
    try:
        with urlopen(url, timeout=30) as response:
            archive = BytesIO(response.read())
        with ZipFile(archive) as source:
            for name in RESOURCES:
                target = folder / name
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(source.read(f"hvkurs-{sha}/{name}"))
    except (BadZipFile, KeyError) as exc:
        raise ValueError(f"Incomplete website archive at {sha}: {exc}") from exc
    read_catalog(folder / "data")


def snapshot(cache, *, offline=False):
    """Install complete snapshots only. Retain the previous one on transfer failure."""
    if offline:
        return cached(cache)
    cache.mkdir(parents=True, exist_ok=True)
    with data_lock(cache):
        try:
            sha = main_sha()
            dest = cache / sha
            if dest.exists():
                verified(dest)
            else:
                with TemporaryDirectory(dir=cache) as temp:
                    folder = Path(temp) / "snapshot"
                    folder.mkdir()
                    download(sha, folder)
                    write_json(folder / "hashes.json", hashes(folder))
                    folder.rename(dest)
            write_json(cache / "current.json", sha)
            return dest
        except (OSError, HTTPException) as exc:
            if not (cache / "current.json").exists():
                raise ValueError(f"Cannot download the website and no cache exists: {exc}") from exc
            previous = cached(cache)
            print(f"GitHub unavailable ({exc}). Using cached {previous.name}.", file=sys.stderr)
            return previous


def submit(sha, files):
    """Create one commit containing only the staged public files on a fresh branch."""
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ValueError("Set GH_TOKEN with website contents and pull request write permissions.")
    if sha != main_sha():
        raise ValueError("Website main changed. Synchronize and export again.")

    def request(path, payload=None):
        return api(path, payload, token=token)

    title = "Update course catalog"
    parent = request(f"git/commits/{sha}")
    tree = request("git/trees", dict(base_tree=parent["tree"]["sha"], tree=[
        dict(path=f"data/{name}", mode="100644", type="blob", content=files[name].decode("utf-8"))
        for name in PUBLIC_FILES
    ]))
    commit = request("git/commits", dict(message=title, tree=tree["sha"], parents=[sha]))
    branch = f"catalog/update-{uuid4().hex[:12]}"
    request("git/refs", dict(ref=f"refs/heads/{branch}", sha=commit["sha"]))
    try:
        pr = request("pulls", dict(title=title, head=branch, base="main"))
    except OSError as exc:
        raise ValueError(f"Branch {branch} was pushed. Check its pull request on GitHub: {exc}") from exc
    return dict(branch=branch, url=pr["html_url"])
