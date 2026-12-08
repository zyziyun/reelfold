"""A talking-head recording with no speech in it (a muted or wrong microphone): the step stops with a structured
failure the app can word ("No speech was heard ... check the microphone, record again") instead of a raw ValueError,
and it is not offered a Try again that would hear the same silence."""
import json

import pytest

from vstudio import proctail
from vstudio.batch import thfolder


def test_a_silent_recording_raises_the_no_speech_error(tmp_path):
    w = tmp_path / "a1.json"
    w.write_text(json.dumps(dict(segments=[], words=[])))
    with pytest.raises(thfolder.NoSpeechError) as ei:
        thfolder.edit_list(str(w))
    assert isinstance(ei.value, ValueError)
    assert thfolder.NO_SPEECH in str(ei.value)


def test_the_failure_has_a_code_and_a_fix():
    err = f"NoSpeechError: {thfolder.NO_SPEECH} (a1.json: no sentences)"
    assert proctail.tool_failure(err) == dict(code="stage-no-speech", params=dict(fix="check-mic"))
    assert proctail.tool_failure("ValueError: something else") is None
