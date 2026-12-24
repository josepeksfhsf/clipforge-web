import ai_video


def test_ai_video_requires_owner_key_with_at_least_32_utf8_bytes(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "a" * 31)

    assert ai_video.ai_video_available() is False

    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "a" * 32)
    assert ai_video.ai_video_available() is True


def test_ai_video_owner_key_minimum_counts_utf8_bytes(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "é" * 16)

    assert ai_video.ai_video_available() is True
