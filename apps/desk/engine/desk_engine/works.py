"""Plain work folders made with the video-studio skill (no batch.db / project.yaml): the engine's
``vstudio.project.works`` is the one implementation (discovery, the work page, clip listing, ``adopt``); the desk
imports it under the names it has always used."""
from vstudio.project.works import (  # noqa: F401  (re-exported for the desk modules)
    CLIP_ID_RE, IMAGE, MAIN_KEY, NOTE_FILES, OUT_DIRS, SRC_DIRS, TYPES, VIDEO, adopt, aspect_from_name, aspect_of,
    clip_key, clips, confirmations, detail, file_row, guess_type, looks_like_work, parse_picks, parse_post_single,
    parse_posts, recipe_type, record_path, scan, summarize,
)
