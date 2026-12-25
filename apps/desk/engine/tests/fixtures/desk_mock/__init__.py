"""The desk's test engine: an in-memory engine (fake batches, stage-by-stage runs), a rule planner with simulated
pilots, the desk's own v0.2 edits and clip editor, .srt "transcription" and Create with fake services and a fake AI.

Tests only. The desk's e2e harness starts it with DESK_ENGINE_MOCK=1 in a dev build (engine/server.py loads this
package from engine/tests/fixtures); a packaged app never passes that variable and does not ship engine/tests.
The product code (engine/desk_engine) has no fake path of its own.
"""
from desk_engine.app import Api
from desk_engine.caps import Capabilities

from .engine import MockEngine
from .intake import MockIntake, record_pilot, rule_plan, rule_revise
from .parts import MockAutopilot, MockCreateApi, MockHistory, MockOutputs, MockStrips
from .projask_desk import MockProjectAsk
from .studio import MockStudio
from .transcript import fake_transcript

KINDS = dict(History=MockHistory, Intake=MockIntake, Strips=MockStrips, CreateApi=MockCreateApi,
             Autopilot=MockAutopilot, Outputs=MockOutputs, ProjectAsk=MockProjectAsk)

__all__ = ["KINDS", "MockAutopilot", "MockCreateApi", "MockEngine", "MockHistory", "MockIntake", "MockOutputs",
           "MockProjectAsk", "MockStrips", "MockStudio", "make_api",
           "fake_transcript", "record_pilot", "rule_plan", "rule_revise"]


def make_api(engine, bus, token, origins):
    """The engine API over the test engine: the same routes, every part in its in-memory version."""
    studio = MockStudio(engine, engine.data_dir, bus, Capabilities(fixed=set()))
    api = Api(engine, bus, token, origins, studio=studio, kinds=KINDS)
    api.reviews.dictate = _voice_note
    return api


def _voice_note(_, directory):
    # The Electron mic produces beeps. A test can hold a result until it has switched clips.
    import time
    from pathlib import Path
    gate = Path(directory).parent.parent / "hold-dictation"
    limit = time.monotonic() + 30
    while gate.exists() and time.monotonic() < limit:
        time.sleep(.05)
    return dict(text="Freeze here", audio=str(Path(directory) / "mic.webm"))
