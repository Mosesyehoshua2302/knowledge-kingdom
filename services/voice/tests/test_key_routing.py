"""Which keys ParseUpload treats as recordings. The EventBridge rule only matches .webm and .wav."""
import pytest

from voice.common import parse_audio_key


def test_the_recording_layout_is_parsed():
    assert parse_audio_key("user-a/audio/s-1/exp-0001/att_1.webm") == {
        "user_id": "user-a", "session_id": "s-1", "card_id": "exp-0001", "attempt_id": "att_1", "ext": "webm",
    }
    assert parse_audio_key("user-b/audio/s-2/tech-0003/att2.wav")["user_id"] == "user-b"


@pytest.mark.parametrize(
    "key",
    [
        "chunks/user-a/resume-v1/experience/0.webm",
        "user-a/tts/s1/exp-0001.webm",
        "user-a/transcripts/s1/exp-0001/att.wav",
        "user-a/resume/v1/cv.webm",
        "user-a/jd/s1/jd.wav",
        "user-a/audio/s1/att.webm",
        "user-a/audio/s1/exp-0001/sub/att.webm",
        "x/user-a/audio/s1/exp-0001/att.webm",
        "user a/audio/s1/exp-0001/att.webm",
        "user-a/audio/s 1/exp-0001/att.webm",
        "user-a/audio/s1/exp-0001/att",
        "",
        None,
    ],
)
def test_other_keys_are_not_recordings(key):
    assert parse_audio_key(key) is None
