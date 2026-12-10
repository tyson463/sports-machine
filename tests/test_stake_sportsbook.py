import stake_sportsbook as stake


def test_stake_sports_api_uses_key_header_and_read_only_get(monkeypatch):
    seen = {}

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return b'{"data":[{"id":"football"}]}'

    def fake_urlopen(request, timeout):
        seen["method"] = request.method
        seen["key"] = request.get_header("X-api-key")
        seen["url"] = request.full_url
        return Response()

    monkeypatch.setenv("SPORTSBOOK_API_KEY", "test-key")
    monkeypatch.setattr(stake.urllib.request, "urlopen", fake_urlopen)
    result = stake.health_check()
    assert result["ok"] is True
    assert result["read_only"] is True
    assert seen["method"] == "GET"
    assert seen["key"] == "test-key"
    assert "/en/sports?" in seen["url"]


def test_stake_match_route_requires_ids():
    try:
        stake.list_matches("", "tournament")
    except stake.StakeSportsbookError as exc:
        assert "sport_id and tournament_id" in str(exc)
    else:
        raise AssertionError("missing IDs must be rejected")
