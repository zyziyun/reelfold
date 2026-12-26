---
title: The Home screen
sidebar:
  label: Home
description: "Reelfold's Home screen: start a video in one sentence or from one row of starting points, then see what needs you, what is running, what is ready to post and what goes out today."
---

Choose **Review footage** to work through raw clips, **Record yourself** to open the teleprompter, or **Edit a finished video** to revise an existing cut. To start from an idea, describe your video in the box below the tools. The format buttons fill in an editable request.

The sidebar links to **Home**, **Review footage**, **All projects**, **Publish**, **Your numbers** and **Settings**. The badge on All projects counts items waiting for you. Press ⌘K and type “Review footage” to return to a batch, even with the sidebar collapsed.

On first launch, choose **Explore the features** to see each control highlighted on Home. Finish or skip the tour and it stays closed on future launches. Reopen it from **Settings → General → Show the tour** without changing your preferences.

## Start a video

Type what you want in plain words and add files or a folder (drop them anywhere on the card):

> Cut this 1-hour talk into 5 YouTube Shorts and 5 Xiaohongshu clips, about a minute each.

- **Where it goes.** The platform chip under the box applies to this request only. Pick other platforms for this one video, or press **Make this my default** to keep them for new projects. International platforms are listed first.
- **Record yourself** opens the recorder with the teleprompter. See [Record yourself](/docs/guides/recording/).
- **Make it** sends the request. With [Autopilot](/docs/app/autopilot/) (the default), the request becomes a project at once and runs to finished clips. With **Ask me first**, the button reads **Make a plan** and the plan waits for your Start.
- **No files?** That is fine for explainers, series, scripts, AI shorts and slides. Links are read first: web pages, public Notion pages and exported Notion folders. See [Course videos from notes](/docs/guides/course-from-notes/).

The box has no AI picker. Every request uses the AI you set in **Settings › AI**; see [AI providers](/docs/concepts/ai-providers/).

## Review footage before building a video

Open **Review footage** at the top of Home or in the sidebar. The Home tile shows progress for the last batch you opened. If the files are already in your draft, click **Review attached media** to start a new batch with just the videos and photos. Choose or drop videos and photos together. Large selections stay in one batch while Reelfold checks a few files at a time. On Mac this includes HEIC and HEIF photos. Each clip has its own edit list. The playback speed menu changes only how fast you watch.

The player reads the display orientation of each item. Use the curved arrows to turn a sideways shot 90° in either direction. The correction takes effect in the new video when you submit it. For a photo, choose **Hold still**, **Push in**, or **Zoom in and back** and set the length from 0.1 to 60 seconds. The default is a three-second push in. Use **Create clip & continue** to make a separate silent video.

Click a clip in the queue or a thumbnail in **Batch media** to switch without submitting. Return in the same window to resume at the previous frame with your draft and panel intact. Each clip has a separate edit list. When you stop dictation, a row appears in the edit list. Keep watching, dictate again or switch clips. The transcript fills that row on the original clip with its original time or whole-clip scope.

**Auto check** starts with the selected clip and checks the others in the background. Click a time in **Suggestions** to pause there. Use **←** and **→** to move one second or **,** and **.** to step a frame. Choose **Add to edits**, **Adjust**, or **Dismiss**. Unselected suggestions do not change the video. Use the button at the top right of the sidebar to hide it across pages. You can also hide the clip list and collapse **Batch media** independently.

Local checks flag possible flicker, low rumble, dark or blurry ends, consistent tilt and sustained bright areas. Use **AI settings** to opt into checks for edge obstructions and possible visual effects with local Ollama or your editing AI. The latter requires confirmation and shares up to 12 thumbnails per clip with Codex or Claude Code. The original video and audio stay local. For a clip already checked, use **Retry check**. The proposed crop is a starting point. Check it before adding it.

Try “Rotate two degrees clockwise” or “Soften the highlights here.” Click a suggestion to change the timing or amount using the same controls as **More tools**. In **Level & rotate**, use the grid to check the angle (±15°). A full turn needs at least 1.5 seconds and zooms in to avoid empty corners. The grid stays out of exports. Lowering highlights cannot restore detail lost to pure white.

For a steady detail, try a corner zoom. **Triptych** repeats the middle strip across a wide frame or down a tall frame. Choose one color look at a time. If an edit needs a photo or another video, choose the attachment yourself.

Choose **Whole clip** beside the time to apply a request to just this video. You can also say “Speed up the whole clip 1.5x.” Click the time to return to a local edit. Both kinds of requests share one edit list. Persistent low rumble or a possible obstruction along the same edge across all sampled frames can prompt a **Whole clip** suggestion. Click it to check a representative moment.

1. Press **M** to pause and type, then press Enter. Click **Dictate** once to start and again to stop, or hold to talk and release to stop. The playhead is pinned on press. Local transcription saves the note when you stop. With **Resume playback** on, you can keep watching while it transcribes. All times refer to the version you started watching. Recording notes does not start a render.
2. Check the numbered list on the right. At 0:13, try “Remove everything from the start to here.” A suggestion shows the action and range. Choose **Accept**, **Original note** or **Keep both**. Keeping both saves both descriptions and applies the edit once. Click the suggestion to adjust it. Use **I** and **O** for precise boundaries.
3. **Extend** slows a range. **Freeze** adds a silent hold at the playhead, optionally zooming in and back. Overlay photos on a hold, choose left, center or right, and turn animation on or off. To insert part of another video, choose it and set its in and out times.
4. Choose **Process & continue** once per clip. You can submit during transcription. Only this clip waits for its voice notes. Other ready clips can render first. If transcription fails, replay the audio, retry, type the correction or remove the note, then submit again. Keep the app open while it processes in the background. Manual edits and clear local commands work without a model. Notes that need the configured editing model send text and timings. If a range is uncertain or conflicts with another edit, check the highlighted notes and resubmit.
5. Compare the result with an earlier version. Check **Reduce noise** by ear. **Reduce flicker** may leave some flashes. If needed, use **Still flickering? Cut this range** and check the new list before submitting. Use **Crop** to trim a distracting edge.
6. Select **Use this version** to restore an earlier result, or reopen its edit list. Choose **Save this clip** as soon as it is ready. Once the batch is ready, start another pass or save the selected versions as **separate files** in a folder. Keeping an original copies it unchanged. The batch stays separate and the Home draft stays intact.

### Move the selected versions into a draft

Click **Use in a new video** after the batch finishes. Each selected version replaces its source in the Home draft. Excluded clips drop out. Your prompt and unrelated attachments stay in place. Nothing starts or merges automatically. For example, choose **Make a vlog**, adjust the request, then submit it when ready.

### Attach media to a note

At the desired frame, add a note like “Show two photos on the left for two seconds.” Drag photos from **Batch media** onto the note one by one. Use the pencil to adjust the timing or placement. Drag a video onto an insert note to attach a single clip. Click **+** on a thumbnail to add it at the playhead. Dropping media on an unaccepted suggestion creates a separate edit at its time and leaves the suggestion for you to review.

### Exclude a clip and archive completed batches

Use **Exclude clip** to skip an item in exports and later passes. Select the dimmed item and choose **Restore to batch** to undo. A nearly blank clip or a possible obstruction in every sampled frame can prompt this option. You decide whether to exclude it. Media you have already attached to other edits stays in those edits.

Choose **Archive batches**, select one or more completed batches and choose a destination with room for both copies. **Originals.zip** contains the imported originals, including excluded files, and a list of selections. **Selected** contains the kept versions as separate videos. Leave the new batch option checked to review those copies next. Keep Reelfold open until verification finishes. Your originals stay in place.

## Start from

Under the box is one row of starting points. **Creator workspace** opens the [learning and commentary workspace](/docs/guides/learning-commentary/). The other entries start a new series in one format, and **Write a script** lets the AI plan one from a sentence. On the very first launch the row is joined by a sample project you can try.

## Make a set from a folder

Turn on **Several videos** and name the count, platforms and languages. The collection is planned together, with its own progress and retries for each language or platform version. See [Make several videos](/docs/guides/several-videos/).

## Suggestions from your work

Under the starting points, a row of chips suggests what to do next. They come from real signals on this Mac, not from a template:

| Chip | When it shows |
|---|---|
| **New recording** | A new video landed in a folder Reelfold watches (Settings › General › Folders to look in) |
| A request you repeat | You asked for the same kind of video more than once; one click fills the box again |
| **Share "…" on …** | A finished video is out on some of your platforms but not all of them |
| **Next …** | A series is due for its next episode |
| **Finish …** | A project still has clips left to make |

**More from your work** shows the rest.

## Needs you

The first few things waiting on you, with an estimate of your time ("3 need you · about 4 min"). Each row has one button for the next step: **Pick cover**, **Review**, **Decide**, **Fix** (for a run that stopped) or **Add files**. What you do here can be undone from the notice that follows. **See all** opens every waiting item in All projects.

## Running

A request shows here the moment you send it, while it is still being planned, so you never wonder whether it was received. Each running job then shows its current step in words (transcribe, cut, captions, render, check, copy), a progress bar, the time left and **Open**. A group of videos shows how many are made. Up to two projects run at once; others wait their turn and survive a restart. **Watch all** opens every running job side by side; see [The live run page](/docs/app/live-run/).

## Ready to post

Videos that are made but not scheduled or posted yet, newest first, up to three. Each tile has one button: **Review** if you have not checked it yet, or **Publish** once you approved it. **All ready videos** opens the full list in All projects.

## Going out today

Today's posts, in time order, each with its platform and state: **Scheduled**, **Ready to post**, **Waiting on** a platform, or **Posted** (with views where the platform reports them). Click one to open it in [Publish](/docs/guides/scheduling-publishing/).

When nothing runs, nothing needs you and nothing waits to be posted, Home says **All clear** and names the next post.

## Related

- [All projects](/docs/app/all-projects/)
- [Autopilot and Ask me first](/docs/app/autopilot/)
- [The live run page](/docs/app/live-run/)
- [Your first project](/docs/start/first-project/)
- [Example prompts](/docs/examples/)
