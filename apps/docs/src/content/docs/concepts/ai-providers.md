---
title: AI providers
description: Bring your own AI to Reelfold, from your Claude Code or Codex login, a coding agent you signed in to, an API key, or a local model. Pick the AI by stage, route each task, set fallbacks and see what each step costs.
---

Reelfold doesn't come with its own AI. It uses one you already have: your logged-in Claude Code or Codex CLI, another coding agent you installed and signed in to, an API key from a provider you choose, or a model running on your own machine. Choose a single provider or a different one for each stage.

## Why it matters

You stay in control of cost, quality and where your text goes. A subscription you already pay for can do the planning at no extra cost. A local model keeps everything on your Mac. And when one provider is down or your login expires, a fallback can take over and you are told which one answered.

## Which steps use AI

| Step | What the AI does |
|---|---|
| Intake | Turns your request and files into a plan |
| Segment planning | Picks the segments of a long recording, with titles and hooks |
| Caption proofreading and glossary | Fixes names and terms the speech recognizer got wrong |
| Post copy and scripts | Writes titles, post text and scripts |
| Output edits and chat | Turns a plain-language edit into edit steps; runs the project and clip chat |
| Autopilot decisions | Judges the unsure choices (filler cuts, opening, cover, music) and gives its reason |
| Explainer scenes | Drafts the script from your notes and draws each scene as a diagram or animation |

Speech recognition and voice are separate: transcription runs locally by default (whisper on Apple Silicon), and narration can use the free local voice, your cloned voice, or a hosted one (see [Voices](/docs/guides/voices/)). Most text steps also work with no model at all, through a rule-based path. Drawing an explainer's scenes is the exception: it needs a model, and without one the project waits in Needs you instead of making a text-only video.

## Ways to connect

| Way | Providers | Notes |
|---|---|---|
| CLI login, no API key | Claude Code, Codex | Uses the plan you are logged into. Runs in a temporary folder. Claude Code uses read-only access for image analysis |
| Coding agent (ACP), no API key | Gemini CLI, Cursor CLI, GitHub Copilot CLI, OpenCode, Claude Code and Codex through their ACP adapters, Qwen Code (Alibaba), Kimi CLI (Moonshot), CodeBuddy (Tencent), iFlow CLI | Any agent you installed and signed in to yourself, driven over the Agent Client Protocol. Reelfold runs your own program with its own sign-in, in an empty folder, with every tool refused, and never sees your account |
| API key | Anthropic, OpenAI, DeepSeek, Qwen, Kimi, GLM, Doubao, OpenRouter, Gemini; ElevenLabs for voice | Keys are referenced by environment variable name, never written into config files. Qwen, Kimi, GLM and Doubao keys use their mainland China or international endpoint |
| Local | Ollama, LM Studio, vLLM, llama.cpp; local whisper; your own whisper or TTS server | Nothing leaves your machine |

### In mainland China

Qwen Code, Kimi CLI and CodeBuddy work in mainland China; Settings › AI › **Coding agents** marks each agent **Works in China**, **Partly in China** or **Needs access outside China**. For API keys, pick the **Endpoint** of Qwen (Alibaba Cloud Bailian), Kimi (Moonshot), GLM (Zhipu) and Doubao (Volcengine Ark, the same key as Seedance): **Mainland China** or **International**, matching where the key was made. DeepSeek has one endpoint for everyone. When a provider answers "not available in your region", Reelfold says so plainly and the next AI in your fallback order answers.

:::note[Subscription CLIs are for your own use]
Claude Code and Codex logins come with their own usage limits and terms. Before using one to produce paid client work at volume, check the provider's current terms, and use an API key or a local model where they call for it.
:::

## AI by stage

Open **Settings → AI** to choose your default. With no configuration, the full edition starts with Codex and uses Claude Code as backup. Existing choices stay in place. Opening a coding tool does not switch your settings.

| Stage | Tasks |
|---|---|
| Narration & captions | Scripts, proofreading and glossary |
| Planning & editing | Home plans, batch planning, segment picking and AI edits |
| Post copy | Writing and adjusting text for posts. No post is sent by this setting. |

For example, set Codex as the default and choose Claude Code for post copy. Use the arrows to swap the primary and backup in one row. **No backup** prevents that stage from trying another provider. **Same as default** restores inheritance. To remove individual choices, choose **Apply default to all stages** and confirm.

Dictation, voice synthesis and video generation have separate engines. Choose a local speech recognizer under **Dictation and footage review**. Auto check runs local signal checks by default. Edge obstruction detection can use local Ollama. Choosing **Use editing AI** and confirming allows up to 12 thumbnails per clip to go to Codex or Claude Code as configured for AI edits. This permission follows subsequent editing AI changes. Select **Off** to stop future sharing.

## Models

Choose a model for a provider or a single stage in **Settings → AI**. Open **Models and backup order by task** for individual choices. A stage with differing task choices shows **Custom by task**. Choosing a provider at that stage replaces those choices. Older projects with a dedicated provider retain that choice.

## Routing and fallbacks

Each task (intake, segment planning, proofreading, glossary, copy, script, output edits) can have its own provider, with a default for the rest. Each route can list fallbacks in order: if the first fails, the next is tried. A provider you name explicitly for one run never falls back.

When a fallback runs you see a message rather than a silent switch:

- `llm-fallback`: "Claude Code failed (login expired); Codex answered instead." The job continued.
- `llm-all-failed`: every provider in the chain failed. The step stops and lists them. Where a rule-based path exists (segment planning, intake), it fills in and says so.

Failure reasons include an expired login, not logged in, not installed, a missing key, rate limiting and timeouts.

## Cost

API calls are costed per token and reported with each step. Subscription CLIs and local models count as zero. In an internal test, a 72-minute lecture became 24 clips for 4 platforms (96 files) for $0.73 in API cost, about $0.03 per clip.

## Time limits and effort

- **Time limits.** A CLI model (Claude Code, Codex) gets a time limit per attempt, so an expired login can't hang a step. The clip chat gives it 180 s; a slow answer is better than none. When it runs out, the next provider in the chain is tried and you are told ("Claude Code didn't answer within 120 s, so Codex was used this time"); a CLI that just timed out is skipped for a while. Set your own limit per route (`timeout: 300`) or for every CLI call (`VSTUDIO_LLM_CLI_TIMEOUT=300`).
- **Effort.** Big generations, such as drawing an explainer scene, ask Claude Code for a medium reasoning effort (`--effort medium`): about a minute per scene instead of five. Set `effort:` (`low`, `medium`, `high`) on a route to change it. An older Claude Code without `--effort` is called without it.
- **Model.** Leave the model empty to use the CLI's own default. If you set one for Codex, it must be a model your ChatGPT account can use; a model the account doesn't support fails every call ("didn't answer").

## In the Mac app

Settings › **AI** shows your default AI, whether it is working and when it was checked, with **Switch AI…**. From there you sign in to Claude Code or Codex (your browser opens), **Test** a provider, pick each provider's **Model**, add **API keys** (kept in the system keychain), find **Models on this computer**, **Change order** of the backups, and set **Models and backup order by task**. **Coding agents** shows which agents are installed and signed in, whether each works in China, a one-click test, sign-in, the agent's own model list, and the install command of the others; any of them can be the AI of a job or a fallback (for example Claude Code, then Qwen Code, then a DeepSeek key). A changed key needs an engine restart; the page offers it. The [Mac App Store edition](/docs/help/editions/) offers Anthropic and OpenAI API keys and local models only, plus a Google Gemini key for Veo video.

## Troubleshooting

| You see | Meaning | Fix |
|---|---|---|
| **No model** / "No AI model connected" | Nothing is connected, or every provider is unavailable | Settings › AI: sign in, add a key or start a local model, then **Test** |
| "The model didn't answer this time" / "Claude Code didn't answer" | A model is connected but did not reply in time, or failed | **Try again** (it gets more time); check the login; add a backup in **Change order** |
| "… login expired, so … was used this time" | The first provider's login expired; a backup answered | Sign in again in Settings › AI |
| "… hit its usage limit" | Your plan's limit was reached; a backup answered | Wait for the limit to reset, or route heavy jobs to an API key or local model |
| Every Codex call fails right away | The Codex model set for the route isn't available to your account | Settings › AI flags it with a one-click fix; or clear the model, or pick one your account supports |
| "… isn't available in your region" | The provider refuses your region | Pick an AI that works where you are (Qwen Code, Kimi, DeepSeek …) or set the key's **Endpoint** |
| "The visuals need an AI model" | An explainer's scenes can't be drawn without a model | Connect one, then **Try again** |

More: [Troubleshooting](/docs/help/troubleshooting/#ai-providers).

## With the Claude Code skill

Put an `llm:` section in your `persona.local.yaml`:

```yaml
llm:
  default: {provider: claude-code, timeout: 300, fallback: [codex, ollama]}
  tasks:
    copy:      {provider: codex}                     # no model: the CLI's own default
    proofread: {provider: ollama, model: "qwen3:8b"}
```

Then check it from the `lib/` folder:

```bash
python3 -m vstudio.llm providers   # what works on this machine; nothing is sent
python3 -m vstudio.llm route       # which provider each task uses, and why
python3 -m vstudio.llm test --provider ollama --model llama3.2:1b   # one tiny round-trip
```

## Related

- [Privacy](/docs/concepts/privacy/)
- [Settings](/docs/app/settings/)
- [Persona reference](/docs/reference/persona/)
- [Providers engine reference](/docs/reference/engine/providers/)
- [Engine messages](/docs/reference/messages/)
