"""FFmpeg scheduler compatibility without changing the connected filter chains."""
import pytest

from vstudio import media


@pytest.mark.parametrize("version, count", [((6, 1), 2), ((7, 1), 2), ((8, 0), 1), ((8, 1), 1), ((9, 0), 2)])
def test_independent_stream_graphs_follow_scheduler_version(monkeypatch, version, count):
    monkeypatch.setattr(media, "_version", lambda: version)
    video, audio = "[0:v]null[vout]", "[0:a]anull[aout]"
    args = media.filter_graphs_args([video, audio])
    assert args.count("-filter_complex") == count
    assert ";".join(args[1::2]) == f"{video};{audio}"
