<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.fr.md">Français</a> · <a href="README.es.md">Español</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/wordmark-on-dark.svg">
    <img alt="Reelfold" src="docs/brand/wordmark-on-light.svg" width="340">
  </picture>
</p>

<p align="center"><b>Reelfold · Free video editor for creators on Mac</b><br>
Review a folder of clips one at a time. Turn your picks into captioned videos for YouTube, TikTok and more.</p>

<p align="center">
  <a href="https://github.com/zyziyun/reelfold/releases/latest">Download for Mac · Windows preview</a> ·
  <a href="https://reelfold.com/demo/">30-second demo</a> ·
  <a href="https://reelfold.com/docs/">Docs</a> ·
  <a href="https://reelfold.com/">Website</a> ·
  <a href="docs/PRESS_KIT.md">Media kit</a> ·
  <a href="LICENSE">License</a>
</p>

<p align="center">
  <a href="https://reelfold.com/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=organic-discovery#tour">
    <img src="apps/site/public/media/tour-review.jpg" alt="The Reelfold editor with three clips, a trim marked on the timeline and a tray of photos to attach" width="840">
  </a><br>
  <a href="https://reelfold.com/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=organic-discovery#tour"><b>▶ Watch a clip review in 20 seconds</b></a> ·
  <a href="https://reelfold.com/docs/app/review-footage/">Follow the guide</a>
</p>

<p align="center">⭐ If Reelfold helps you edit, <a href="https://github.com/zyziyun/reelfold">give it a star on GitHub</a>.</p>

## Edit one clip while the last one renders

1. Open **Home → Review footage**. Select videos and photos together, including HEIC. Each clip gets its own edit list.
2. Pause at 0:13 and say or type “Cut everything from the start to here.” Keep watching. To show a photo for three seconds, add a note and drag the photo onto it.
3. Click a suggested fix to jump to the frame. Accept, adjust or dismiss it. Rendering waits until you choose **Process & continue**.
4. Move to the next clip. Compare each result with the original, make another pass or save the versions you like as separate files. You can use those picks in a new draft.

## From a folder to a publishing calendar

- **Batch video editing.** Ask for a week of clips from one lesson, several highlights from a podcast or a travel vlog. Start with footage, a screen recording or written notes.
- **Transcript editing and captions.** Cut pauses, correct words and prepare English and Chinese versions. Record with a teleprompter or add a voiceover.
- **Framing and sound.** Follow a subject in a vertical crop, check for flicker and reduce background noise. Match cuts to the beat or pick from 52 CC0 tracks.
- **Exports for 20 platforms.** Compare a full YouTube video with a vertical Short. Check captions, covers and safe areas, or continue in Premiere Pro, DaVinci Resolve or CapCut via a timeline export.
- **Publishing.** Schedule YouTube uploads through the official API. On supported sites, Reelfold can fill out the upload form for you to review and publish.

![Talking head · lecture slices · photo story · beat-cut vlog · podcast with masked faces · explainer](docs/demos/strip.jpg)

[Make a batch](https://reelfold.com/docs/guides/several-videos/) ·
[Record your screen](https://reelfold.com/docs/guides/recording/) ·
[Share a workflow](https://github.com/zyziyun/reelfold/discussions/new?category=show-and-tell) ·
[Ask a question](https://github.com/zyziyun/reelfold/discussions/new?category=q-a)

## Download and install

[Download the latest release](https://github.com/zyziyun/reelfold/releases/latest). On Apple Silicon, choose the signed and notarized Mac DMG. The Windows x64 installer is an unsigned preview. You can also [build the Mac app from source](https://reelfold.com/docs/start/install-mac/).

**Claude Code skill** · Install the same editing engine as `video-studio`.

```bash
git clone https://github.com/zyziyun/reelfold ~/.claude/skills/video-studio
~/.claude/skills/video-studio/install.sh
cp ~/.claude/skills/video-studio/persona.example.yaml ~/.claude/skills/video-studio/persona.local.yaml
```

Editing and rendering run locally. Use Claude Code, Codex, another ACP agent, your own API key or a local model. Cloud AI providers receive the inputs needed for their tasks and may charge for usage.

## Editing prompts to try

| You want | Say something like |
|---|---|
| A photo at the playhead | “Show this photo on the right for three seconds.” Drag the photo onto the note. |
| Several videos from one card | "Make about 12 videos from my DJI card, each with its own theme, for YouTube and Xiaohongshu" |
| Keep editing a finished video | "Here is last week's video: tighten the opening, new cover, and make a vertical version for TikTok" |
| A tight talking-head short | "Cut the pauses, filler words and repeats, speed it up 1.1×, add captions and a progress bar, export for TikTok and Shorts" |
| A lecture as vertical clips | "Slice this 70-minute lecture into 3 vertical episodes, one idea each, zoom into the code, with covers and post copy" |
| A podcast clip | "Find the best minute of this Zoom podcast, hide the guest's face and name label, vertical" |
| A fast travel vlog | "Make a fast beat-cut vlog from these Disneyland photos and clips, with day stamps, places, sound effects, 9:16" |
| One video, many platforms | "Export this for YouTube Shorts, TikTok and Xiaohongshu 3:4, each with its own safe zones and loudness" |

[More examples](https://reelfold.com/docs/examples/)

## Learn more

[Getting started](https://reelfold.com/docs/start/what-is-reelfold/) ·
[Guides](https://reelfold.com/docs/guides/talking-head/) ·
[Concepts](https://reelfold.com/docs/concepts/projects/) ·
[Reference](https://reelfold.com/docs/reference/) ·
[Troubleshooting](https://reelfold.com/docs/help/troubleshooting/) ·
[Contributing](https://reelfold.com/docs/contributing/)

## License

Anyone can use the official app, engine and skill for free, including paid video production. You can reuse code and share forks for noncommercial purposes. Commercial software development and commercial hosted editing services require written permission. Earlier MIT grants remain valid. [Reelfold Community License 1.0](LICENSE)

Fonts and models are downloaded at install time under their own licences (SIL OFL 1.1, Apache-2.0); the website and the docs ship
their own OFL web fonts. Built with
[HyperFrames](https://hyperframes.heygen.com) for the HTML-to-video workflows.

Formerly **video-studio** (the skill and engine) and **Daycut** (the desktop app). Existing installs in
`~/.claude/skills/video-studio` keep working; point them at the new URL with
`git -C ~/.claude/skills/video-studio remote set-url origin https://github.com/zyziyun/reelfold`.
