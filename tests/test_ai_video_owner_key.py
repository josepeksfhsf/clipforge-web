"""Regression coverage for the administrative AI-video owner key strength."""
import ai_video


def test_owner_key_requires_at_least_32_utf8_bytes(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "x" * 31)
    assert ai_video.ai_video_available() is False
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "x" * 32)
    assert ai_video.ai_video_available() is True


def test_owner_key_strength_counts_utf8_bytes(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "á" * 16)
    assert ai_video.ai_video_available() is True
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "á" * 15)
    assert ai_video.ai_video_available() is False


def test_owner_key_missing_disables_ai_video(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.delenv("CLIPFORGE_OWNER_KEY", raising=False)
    assert ai_video.ai_video_available() is False
