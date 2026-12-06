"""Download and checksum rules against an in-process HTTP stand-in; nothing leaves the machine."""

import hashlib

import httpx
import pytest

from collector import sources


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Server:
    """Serves a dict of path -> bytes (or an int status) and counts requests per path."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        body = self.routes.get(path)
        if body is None:
            return httpx.Response(404)
        if isinstance(body, list):  # scripted statuses, then bytes
            status = body.pop(0)
            if isinstance(status, int):
                return httpx.Response(status)
            return httpx.Response(200, content=status)
        return httpx.Response(200, content=body)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self), base_url="https://host.test")


def test_download_writes_verified_file_and_skips_a_verified_copy(tmp_path):
    data = b"fitbit,rows\n"
    server = Server({"/f.csv": data})
    target = tmp_path / "out" / "f.csv"
    with server.client() as client:
        assert sources.download(client, "https://host.test/f.csv", target, "md5", md5(data))
        assert target.read_bytes() == data and not target.with_name("f.csv.part").exists()
        # A verified copy is never fetched again.
        assert not sources.download(client, "https://host.test/f.csv", target, "md5", md5(data))
    assert server.calls == ["/f.csv"]


def test_download_rejects_a_checksum_mismatch_and_leaves_no_partial_file(tmp_path):
    server = Server({"/f.csv": b"tampered"})
    target = tmp_path / "f.csv"
    with server.client() as client, pytest.raises(sources.ChecksumError, match="md5"):
        sources.download(client, "https://host.test/f.csv", target, "md5", md5(b"original"))
    assert not target.exists() and not target.with_name("f.csv.part").exists()


def test_download_retries_transient_http_errors_then_succeeds(tmp_path, monkeypatch):
    data = b"ok"
    server = Server({"/f.csv": [503, 500, data]})
    monkeypatch.setattr(sources.time, "sleep", lambda seconds: None)
    target = tmp_path / "f.csv"
    with server.client() as client:
        assert sources.download(client, "https://host.test/f.csv", target, "sha256", sha256(data))
    assert target.read_bytes() == data and server.calls == ["/f.csv"] * 3


def test_download_gives_up_after_five_failed_attempts(tmp_path, monkeypatch):
    server = Server({"/f.csv": [500, 500, 500, 500, 500]})
    monkeypatch.setattr(sources.time, "sleep", lambda seconds: None)
    with server.client() as client, pytest.raises(httpx.HTTPStatusError):
        sources.download(client, "https://host.test/f.csv", tmp_path / "f.csv", "md5", "x")
    assert len(server.calls) == 5


def test_collect_nethealth_uses_the_published_md5_for_each_listed_file(tmp_path, monkeypatch):
    activity, sleep = b"activity", b"sleep"
    record = {
        "files": [
            {
                "key": name,
                "checksum": f"md5:{md5(body)}",
                "links": {"self": f"https://host.test/files/{i}"},
            }
            for i, (name, body) in enumerate(zip(sources.NETHEALTH["files"], (activity, sleep)))
        ]
    }
    routes = {"/record": httpx.Response(200, json=record).content, "/files/0": activity}
    routes["/files/1"] = sleep
    server = Server(routes)
    monkeypatch.setitem(sources.NETHEALTH, "record_api", "https://host.test/record")
    with server.client() as client:
        info = sources.collect_nethealth(client, tmp_path / "nethealth")
    assert (tmp_path / "nethealth" / sources.NETHEALTH["files"][0]).read_bytes() == activity
    assert (tmp_path / "nethealth" / sources.NETHEALTH["files"][1]).read_bytes() == sleep
    assert info["verification"].startswith("md5") and "record_api" not in info
    assert info["name"] == "nethealth" and info["license"] == "CC-BY-4.0"


def test_collect_bidsleep_downloads_night_files_and_extras_but_not_motion(tmp_path, monkeypatch):
    files = {
        "README.md": b"readme",
        "LICENSE.txt": b"license",
        "Bidslab01/1/hr.csv": b"1,60\n",
        "Bidslab01/1/labels.mat": b"mat",
        "Bidslab01/1/motion.csv": b"huge",
        "Bidslab01/2/hr.csv": b"2,61\n",
        "Bidslab01/2/labels.mat": b"mat2",
        "Bidslab02/1/hr.csv": b"3,62\n",
        "Bidslab02/1/labels.mat": b"mat3",
    }
    sums = "".join(f"{sha256(body)} *{name}\n" for name, body in files.items())
    routes = {f"/base/{name}": body for name, body in files.items()}
    routes["/base/SHA256SUMS.txt"] = sums.encode()
    server = Server(routes)
    monkeypatch.setitem(sources.BIDSLEEP, "base_url", "https://host.test/base/")
    with server.client() as client:
        info = sources.collect_bidsleep(client, tmp_path / "bidsleep", False, workers=2)
    out = tmp_path / "bidsleep"
    assert (out / "SHA256SUMS.txt").read_text() == sums
    assert (out / "Bidslab01" / "1" / "hr.csv").read_bytes() == b"1,60\n"
    assert (out / "README.md").exists() and (out / "LICENSE.txt").exists()
    assert not (out / "Bidslab01" / "1" / "motion.csv").exists()
    assert "/base/Bidslab01/1/motion.csv" not in server.calls
    assert info["nights"] == 3 and info["subjects"] == 2
    assert info["include_motion"] is False and info["files_selected"] == ["hr.csv", "labels.mat"]
    assert "night_files" not in info and info["verification"].startswith("sha256")
