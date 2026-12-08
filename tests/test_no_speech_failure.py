"""A talking-head recording with no speech in it (a muted or wrong microphone): the step stops with a structured
failure the app can word ("No speech was heard ... check the microphone, record again") instead of a raw ValueError,
and it is not offered a Try again that would hear the same silence."""
import json
import shutil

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


def silent_transcriber(path, language=None, prompt=None):
    """What the ASR hears on a muted microphone: nothing."""
    return dict(language="en", segments=[], words=[])


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_the_fast_talking_head_path_stops_with_the_same_failure(tmp_path, monkeypatch):
    """The fast pipeline (talkinghead-clips: native frame) used to make a speechless video with no captions; it now
    stops at cleanup with the vtrack path's failure, mapped to stage-no-speech and never retried."""
    import numpy as np
    import yaml

    import _batch_helpers as H
    from vstudio.batch.plan import plan_batch
    from vstudio.batch.run import run_batch
    from vstudio.batch.store import Store

    monkeypatch.setenv("VSTUDIO_BATCH_BENCH", str(tmp_path / "bench.json"))
    (tmp_path / "raw").mkdir()
    beep = (np.sin(np.arange(48000 * 3) / 48000 * 2 * np.pi * 440) * 0.2).astype("float32")
    H.make_video(str(tmp_path / "raw" / "take.mp4"), beep, 48000, 3.0)
    spec = dict(name="silent", recipe="talkinghead-clips", inputs=dict(folder="raw"), plugins=["_batch_helpers"],
                asr=dict(transcriber="test_no_speech_failure:silent_transcriber", language="en"),
                defaults=dict(platforms=["youtube"], preset="ultrafast"), qc=dict(sample_pct=0))
    (tmp_path / "b.yaml").write_text(yaml.safe_dump(spec))
    r = plan_batch(str(tmp_path / "b.yaml"), echo=False)
    assert run_batch(r["batch_dir"], echo=False)["exit_code"] != 0
    st = Store(r["batch_dir"])
    try:
        cl = st.stage("take", "cleanup")
        assert st.job("take")["state"] == "failed" and cl["state"] == "failed"
        assert cl["error"].startswith("NoSpeechError: " + thfolder.NO_SPEECH)
        assert (cl.get("attempts") or 1) == 1
        assert proctail.tool_failure(cl["error"]) == dict(code="stage-no-speech", params=dict(fix="check-mic"))
        assert st.stage("take", "compose") is None or st.stage("take", "compose")["state"] != "done"
    finally:
        st.close()
