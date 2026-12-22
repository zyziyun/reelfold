---
name: video-studio
description: >-
  Open-source one-stop workbench (开源自媒体工作台, 一站式) for creators and course makers: create from notes/Notion/a topic, edit your footage, publish to every platform (YouTube/TikTok/Instagram/X/LinkedIn, then 小红书/抖音/B站/视频号) on a calendar; hundreds per batch. Talking-head 口播 (去气口, 去 filler/重复/口误, 加速, 字幕, 记笔记面板, 气泡, 进度条, 高光预告/快剪 hooks, 精剪风, 修图/美颜, 封面, 发布文案); long recordings → 切片/分集/剪成课程 (去浏览器头/书签栏, 学员变声, 竖屏切片); calls/interviews/podcasts → clips + 遮脸/打码/放个小猫; promo recuts with 左右分栏/split screen, 截图卡片高亮, 定格放大, 精选插片; 文艺片/photo stories with effects; travel vlogs (calm, 卡点快节奏 or 电影感多效果 胶片/幻灯片, 调色, 转场, 配乐); 3Blue1Brown-style explainers; AI-generated skits; covers/thumbnails, slides, scripts, pronunciation drills. Use whenever the user hands over footage, photos, screenshots or a topic and wants it edited, cut shorter, captioned, given effects, music, a cover or post copy, or wants to tweak one stage of such a video.
---

# video-studio

Part of [Reelfold](https://github.com/zyziyun/reelfold) (千剪), the open-source workbench for creators: the engine behind the
Reelfold desktop app (`apps/desk`); works on its own in Claude Code. One entry point, many workflows, one library (`lib/vstudio`), one
creator persona. `$VSTUDIO` = this folder. Run scripts from the **project folder** of the video being edited.

Setup once: `$VSTUDIO/install.sh` (deps, open fonts, MediaPipe models), `cp persona.example.yaml persona.local.yaml`
(her speeds, theme, tags, term fixes, format overrides), `export PYTHONPATH="$VSTUDIO/lib:$PYTHONPATH"`.
HyperFrames workflows (explainer, promo-recut, launch-kit) also need Node 18+ and `npx hyperframes`.

Creator-led exploration, notes, voice/video thoughts, demo material and post drafts: follow [Creator workspace](references/CREATOR_WORKSPACE.md). Preserve existing editing tools. For selected source excerpts plus recorded commentary, use [learning-commentary](workflows/learning-commentary/WORKFLOW.md).

## 1. Every job, in this order
1. **Format first.** `python -m vstudio.formats detect "<her request>"` (or pick from `formats list`). Say its summary
   line to her before any render, e.g. "按「口播」默认：正文 1.25x，hook 给 12 条候选你挑，严格去 filler，封面与正片同尺寸、修图，
   不加系列角标". Her words for this job override it; persona `formats.<id>` holds her lasting overrides. Ask at most one
   question, and only when the material or the platform is unclear.
2. **Register** so the desktop app shows it: `python -m vstudio.project new` when a recipe fits, else
   `python -m vstudio.project touch <folder> --status running --stage plan`; `--stage <s> --progress 0.4` at long steps,
   `--status waiting --needs-you` at a question, `--status done` at the end (details: references/PROJECTS.md).
3. **Before scripting or generating a new video**, run the [reference pass](references/REFERENCE_PASS.md).
   Record actual watched intervals, the useful skill or tool, one test cut and how it changes the shot list.
   Keep this in the project folder. For re-exports reuse the plan.
4. **Open the workflow's `WORKFLOW.md`** (table below) and follow it.
5. **First-pass check before she sees anything:** `python -m vstudio.firstpass final.mp4 --format <id> --source <raw>
   --cues <cues.json> --cover <cover> --post <post.md>` (an HTML / HyperFrames-made video: add `--hf <project>`, or
   run `python -m vstudio.look <project>`: frames drawn twice in shuffled order, fonts, text cut, sounds, contact
   sheet). Fix every 必须修 item, then look at 3-4 frames (busiest moment, a transition, the cover). Never hand over
   with a red item.
6. **Hand over**: the file paths (finals in one place, intermediates under `work/`), the summary line of what was applied
   (speed, cleanup, hooks, cover), the firstpass result, and any choice left to her as a numbered menu.

## 2. Route: material → deliverable

| Material → deliverable | Workflow |
|---|---|
| 口播 / talking-head clip(s) → captioned short (phone vertical, webcam / camera landscape, 剪映 export) | `workflows/talkinghead` |
| 口播 **plus** screenshots, links, a demo or a finished video of her work → premium promo (split screen, 3D screenshot cards, freeze-zoom, 精选 inserts) | `workflows/promo-recut` |
| Lecture, webinar, livestream, screen-share → course video or N slices | `workflows/longform-to-short` |
| Call / interview / **podcast** (Zoom, Meet) → clips, guest faces hidden — even when she says 切片 | `workflows/call-clips` |
| A **lesson** (teacher / tutor / coach; screen share and / or camera) → one clip per teaching point (今日短语 / 知识点), recap, study notes, 中英字幕 | `workflows/lesson-clips` |
| Interview / podcast / coaching → **Q&A clips** (一问一答: opens on the question, answer cut tight, role labels) | `workflows/interview-qa` |
| Filmed comedy / sketch, with or without dialogue → source-grounded cuts preserving setup, payoff and reactions | `workflows/performance-edit` |
| Her own voice-over + clips / photos → vlog (`calm`, `fun` 卡点, or `cine` 电影感多效果: 胶片 / 幻灯片 / 分屏, no flashes) | `workflows/vlog` |
| Photos / clips + narration or music → 文艺片 / photo story | `workflows/photo-story` |
| A topic → 3b1b-style explainer (AI voice, bilingual captions) | `workflows/explainer` |
| Her product + release notes → launch / update kit: recorded demo (16:9, 9:16, 1:1), README GIF, feature clips, PH stills, EN + 中文 post copy, schedule | `workflows/launch-kit` |
| Script / idea → AI-generated video (可灵, Seedance / 即梦, 海螺), AI series | `workflows/ai-video` |
| An exported edit (Descript / CapCut / 剪映) → cover on frame 1, loudness, speed, cleanup | `workflows/polish` |
| Cover / thumbnail only · square slides · script or pronunciation drill | `workflows/cover` · `workflows/slides` · `workflows/preproduction` |
| 10s-100s of videos at once (one long recording → N slices, a folder of 口播) | `workflows/batch` (references/BATCH.md) |
| A **finished** clip to tweak (trim, captions, theme, effects, cover, speed, re-layout, plain-language edits, undo) | `python -m vstudio.project output ...` (references/OUTPUT_EDIT.md) |
| A sentence + a mixed pile of files → a plan of recipes | `python -m vstudio.intake` (references/INTAKE.md) |
| "Just make it" / several jobs at once, no questions → finished exports | `python -m vstudio.intake apply --plan P --autopilot`, then `python -m vstudio.project run --dir D --autopilot`: the engine decides every checkpoint itself (AI judge + rules), records why (`decisions --dir D`), and only stops for consent, spend over the cap, a red QC or a file only she can write (references/PROJECTS.md §3) |
| Which template fits, what each shot gets, where AI generation would help (proposals with a price, never spent) | `python -m vstudio.brain classify / treat / gen / show --dir D` (references/INTAKE.md §9) |
| How long each platform's version is (a long cut with chapters for YouTube / B站, a short cut for Shorts / 小红书 / TikTok) | `vstudio.platform_habits` + one editable file per platform: `references/platforms/<name>.md` (references/PLATFORMS.md) |
| 气口 / filler / 重复 / 口误 in any recording with her speech | `python -m vstudio.cleanup` (references/CLEANUP.md), inside every workflow |

Second-pass narration: a new full narration replaces earlier overlapping full narrations and their subtitle track together. Use one `voiceover` op, not extra `caption_add` ops for the same words; Undo restores the earlier take. See `references/OUTPUT_EDIT.md`.

Mixed jobs chain workflows (preproduction → record → talkinghead → cover → polish). Phrase table, capability index and
library modules: [references/CAPABILITIES.md](references/CAPABILITIES.md). Full topic → post SOP: references/SOP_SHORT_VIDEO.md.

For product/ecommerce films, company/brand films or comedy, read
[references/CONTENT_MODES.md](references/CONTENT_MODES.md). Editorial purpose and executable workflow are separate:
inspect the material before choosing a renderer; a commercial request alone does not authorise generated footage.

For polished personal-story / expert talking-head shorts, including clips from a long recording, read
[references/SPOKEN_EDITING.md](references/SPOKEN_EDITING.md). Selecting ranges and burning subtitles is only
an assembly; the editorial, visual-explanation and finishing passes still need to be executed.

## 3. Rules learned from her corrections (all workflows)
- **Speed is intentional and recorded.** Use the format/persona speed when appropriate; preserve 1.0x when
  requested or when performance matters. Do not substitute blanket speed-up for editing. Hooks above 1.6x and
  Chinese speech above ~1.4x sound fake.
- **Hooks follow request mode.** In Ask-me-first, formats with `hooks: menu` offer candidates for her choice;
  Autopilot selects a source-faithful opening and records why. Promo / explainer / vlog get no hook montage
  unless requested.
- **Request mode governs review.** Ask-me-first presents taste-critical choices (hooks, cuts, style, voice)
  with a recommendation. Autopilot makes and records routine choices; do not add another confirmation gate.
  Respect any specific review request for sensitive names or self-introduction.
- **Framing**: keep the source framing; no big-face crop (a 1.7x upscale was 太丑). A finished master with burned
  captions must not be cropped blindly. Keep people fully in frame. Changing aspect means rebuilding the
  composition from original sources (shots, titles, captions), not adding black/blank borders to a finished movie.
  If a true remake is unavailable, keep the video canvas and adapt only its cover, with a viewing-orientation hint.
  Padding/band layouts are only for an explicit request for that layout, never the default platform adaptation.
- **Look = one design theme** (`vstudio.theme`, references/STYLE_RULES.md), `editorial` by default; never hard-code
  colours; no saturated red text; notes = light paper card; quotes = typography; subtle stamps / pops.
- **No series labels** (01/04, PART n, 第n集, 系列名 + 编号) unless she says it is a series.
- **Bilingual captions** (中英): `vstudio.bilingual` (source line + smaller translated line in the theme's secondary
  ink, or translation only); persona `subtitles.glossary` is enforced; a failed translation stops the job (never a
  silent mono). Per-language SRT / VTT go with every export.
- **Captions**: after ASR always run proofread with entity verification (宏都拉斯 → 洪都拉斯) before burning captions or
  writing cards / copy, and put every new mis-hearing into persona `subtitles.term_fixes` (references/CAPTION_RULES.md).
- **Cleanup**: strict on fillers, stutters and restarts (persona `cleanup.profile`); deliberate doubling (起起落落,
  泛泛) and rhetorical repeats stay; every cut is re-transcribed (`cleanup verify`).
- **Cover**: same canvas as the video, bright, her full face (retouched: slimmer, light makeup), designed type, no
  clutter labels, burned into frame 1 when the platform shows frame 1. Look at it before handing over.
- **Voice**: her own recording over TTS; her cloned voice next; a stock TTS voice only when she says so. A stock voice
  is cast per video, never a fixed default: `vstudio.voicecast` picks the speaker + delivery for the kind (history
  calm and authoritative, a course clear and warm, a vlog lively), language, platform and script (the routed AI, else
  rules; catalog `lib/vstudio/voices.json`) and records `voice: {engine, speaker, style, reason}`; a voice she named
  is never re-cast, "换个男声" re-casts and re-makes only the voice and the mix.
- **Persona first**: speeds, loudness, theme, tags (`publish.tag_sets` per format: no career tags on an art post),
  voice rules come from `persona()`; never hard-code her taste in a script.
- **Delivery**: H.264 High, bt709, AAC 192k / 48k, `+faststart`, two-pass loudnorm to −14 LUFS (platform profile),
  resolution never below the source or the platform canvas.
- **Watermark**: only her own (`python -m vstudio.watermark show`); exports add it when she set one up with
  `default: on` (safe area, above captions). A final not made by `vstudio.export` gets it with
  `python -m vstudio.watermark apply final.mp4 out.mp4 --platform <p>` when `show` says on by default. Never invent
  one; "不加水印" for one job = `--watermark off` / `watermark: false`.
- **Public-safe**: fonts / models only via `vstudio.config.font()/model()`; no personal paths or media in the repo.

Tests: `python3 -m pytest tests -q`. Repo check: `python3 scripts/check_skill.py`.
