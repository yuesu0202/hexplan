"""The Git-free arammeta download, against a fake GitHub."""

import json

from hexplan.sources import arammeta_http as H

SHA = "a" * 40
TIER = {"patch_prefix": "16.24", "champions": []}


class Resp:
    def __init__(self, status=200, content=b"", headers=None):
        self.status_code, self.content, self.headers = status, content, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return json.loads(self.content)


class FakeGitHub:
    def __init__(self):
        self.headers, self.calls = {}, []

    def get(self, url, timeout=None, headers=None, params=None):
        self.calls.append(url)
        if url == H.REFS:
            return Resp(content=b"001e# service=git-upload-pack\n0000015" + SHA.encode() + b" HEAD\x00multi_ack")
        rel = url.split(f"/{SHA}/docs/api/", 1)[-1]
        if (headers or {}).get("If-None-Match") == f'"{rel}"':
            return Resp(304)
        body = json.dumps(TIER if rel == "tier-list.json" else {}).encode()
        return Resp(content=body, headers={"ETag": f'"{rel}"'})


def test_fetch_reads_the_tier_list_files_and_skips_unchanged_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "champion_ids", lambda api_dir: ["1", "103"])
    gh = FakeGitHub()
    assert H.fetch(tmp_path, session=gh) == SHA
    for rel in ("tier-list.json", "augment-pools.json", "champions/augment-stats.json", "champions/1.json",
                "champions/103.json"):
        assert (tmp_path / rel).is_file(), rel
    assert not any("api.github.com" in u for u in gh.calls)         # no GitHub API needed for the current data
    gh2 = FakeGitHub()
    H.fetch(tmp_path, session=gh2)
    assert len(gh2.calls) == 6                                       # refs + 5 conditional requests (all 304)


def test_previous_patch_lookup_gives_up_quietly_when_the_api_refuses():
    class Refusing(FakeGitHub):
        def get(self, url, **kw):
            if "api.github.com" in url:
                return Resp(429)
            return super().get(url, **kw)

    assert H.previous_patch_commit("16.24", session=Refusing()) is None
