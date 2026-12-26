"""One self-contained local review handoff, with no writes to the input folders."""
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from .common import need


def checked(version):
    path = Path(version["path"])
    stat = path.stat()
    need(path.is_file() and version["stamp"] == f"{stat.st_size}/{stat.st_mtime_ns}",
         "A file changed. Check the batch before archiving.")
    return path


def pack(batches, directory):
    """Keep the original byte streams, including rejects. Only selected videos go downstream."""
    need(isinstance(directory, str) and os.path.isabs(directory) and os.path.isdir(directory),
         "Choose an existing folder")
    clips = []
    manifest = []
    with tempfile.TemporaryDirectory(dir=directory, prefix=".reelfold-") as staging:
        folder = Path(staging)
        for group, batch in enumerate(batches, 1):
            for i, row in enumerate(batch["rows"], 1):
                original = row["versions"][0]
                source = checked(original)
                key = f"{group:03d}-{i:03d}"
                # Separate directories keep identical names and filenames near the OS limit intact.
                item = dict(batch=batch["id"], item=key, state=row["state"],
                            original=f"Originals/{key}/{source.name}")
                manifest.append(item)
                if row["state"] == "done":
                    adopted = row["versions"][row.get("selected", -1)]
                    selected = checked(adopted)
                    dest = folder / "Selected" / key / (source.stem + selected.suffix)
                    dest.parent.mkdir(parents=True)
                    shutil.copy2(selected, dest)
                    checked(adopted)
                    need(dest.stat().st_size == selected.stat().st_size, "Incomplete video copy")
                    item["selected"] = dest.relative_to(folder).as_posix()
                    clips.append(dict(path=item["selected"], duration=adopted["duration"],
                                      fps=adopted.get("fps", 30), width=adopted.get("width"),
                                      height=adopted.get("height"), hasAudio=adopted.get("hasAudio", True)))
                    if adopted.get("track"):
                        audio = checked(adopted["track"])
                        target = dest.with_suffix(".m4a")
                        shutil.copy2(audio, target)
                        need(target.stat().st_size == checked(adopted["track"]).stat().st_size, "Incomplete audio copy")
                        item["track"] = target.relative_to(folder).as_posix()
                        clips[-1]["track"] = dict(path=item["track"])
        with zipfile.ZipFile(folder / "Originals.zip", "x", allowZip64=True) as archive:
            for item, row in zip(manifest, (row for b in batches for row in b["rows"])):
                source = row["versions"][0]
                archive.write(checked(source), item["original"])
                checked(source)
            archive.writestr("review.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        with zipfile.ZipFile(folder / "Originals.zip") as archive:
            need(archive.testzip() is None, "Originals did not pass verification")
        dest = folder.with_name("Reelfold-" + folder.name.removeprefix(".reelfold-"))
        need(not dest.exists(), "Choose a different destination")
        for clip in clips:
            for asset in [clip, clip["track"]] if "track" in clip else [clip]:
                stat = (folder / asset["path"]).stat()
                asset.update(path=str(dest / asset["path"]), stamp=f"{stat.st_size}/{stat.st_mtime_ns}")
        folder.rename(dest)
        return str(dest), clips
