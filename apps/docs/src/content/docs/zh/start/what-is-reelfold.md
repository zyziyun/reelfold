---
title: 千剪是什么
description: "千剪（Reelfold）是开源自媒体工作者工作台：一句话，把你的素材批量剪成多平台、中英双语、可直接发布的成片，开源免费，全在本地。这里介绍它怎么工作、适合谁。"
---

千剪（Reelfold）是开源自媒体工作者工作台，给自媒体创作者和课程创作者：一句话，把你的素材批量剪成多平台、中英双语、可直接发布的成片，开源免费，全在本地。

你用大白话说想做什么，手上有什么就从什么开始：一个文件夹、一张 SD 卡、一条录像、一节录播课、一条想接着改的成片，或者只是笔记和一个选题。千剪规划要做哪些条（说“做 12 条左右”，它就规划出这么一组，每条各有角度），在你自己的 Mac 上自动驾驶地几条几条做完，做好封面，自动检查每个文件，只把需要你看的地方拿给你。每个平台各出一版：各自的时长、语言、字幕、封面、标题和标签。先 YouTube、TikTok、Instagram、X、LinkedIn，再小红书、抖音、B站、视频号，最后在发布日历上排好一周。

千剪免费、MIT 协议、完全开源，代码在 [github.com/zyziyun/reelfold](https://github.com/zyziyun/reelfold)。

## 做视频、剪视频、发视频

从想法到发布，整件事都在千剪里做完，不用来回换工具：

- **做视频。** 用笔记、导出的 Notion 页面或一个选题，做[课程视频](/docs/zh/guides/course-from-notes/)、[讲解视频](/docs/zh/guides/explainer/)、AI 短片或[产品发布片](/docs/zh/guides/launch-videos/)。也可以开提词器自己录。任何要花钱的 AI 生成，都先给你看计划和价格，你同意之前不花一分钱。剪素材的项目里，AI 生成只用来补缺（缺一个交代全景、缺一张封面背景），而且要你批准那张卡片才生成。
- **剪视频。** 处理你已经拍好的东西：口播、[录播课](/docs/zh/guides/course-slicing/)、访谈、旅行素材、照片、做好的成片。按视频类型选模板，剪点卡在节拍上，自动找镜头，逐镜头统一色彩，跳剪平滑、慢动作干净，字幕、[封面](/docs/zh/guides/covers/)、内置 CC0 曲库配乐、各平台版本。你在片段编辑器里亲手改的地方，AI 重新渲染也会保留；任何片段都能导出到 Premiere Pro、DaVinci Resolve、剪映 / CapCut 或 OpenTimelineIO。
- **发视频，成批地发。** 每个平台的发布文案和排期，一条也好，[一批几百条](/docs/zh/guides/batch-100/)也好，在「全部项目」里一起检查、批量操作。YouTube 走官方 Data API 上传；其他平台替你填好上传页。

## 两种用法

两种形态跑的是同一个引擎，在一边好用的做法，换到另一边也一样。

| | 千剪 Mac 应用 | Claude Code 技能 |
|---|---|---|
| 是什么 | 桌面应用（`apps/desk`，基于 Electron） | 把引擎做成 [Claude Code](https://claude.com/claude-code) 的技能（仓库根目录） |
| 怎么下指令 | 首页一句话，之后每个项目和成片旁边都有对话 | 在终端里直接跟 Claude 说 |
| 适合 | 自动驾驶的批量、几百条视频放在一个列表里、按日历发布 | 在素材文件夹里干活、写脚本、一次性的剪辑 |
| 平台 | Apple 芯片的 macOS（Windows x64 预览版） | 能跑 Claude Code、Python 3.10+ 和 ffmpeg 的地方 |
| 安装 | [安装 Mac 应用](/docs/zh/start/install-mac/) | [安装技能](/docs/zh/start/install-skill/) |

技能里由 `SKILL.md` 把每个请求分派到对应的工作流（`workflows/<名称>/WORKFLOW.md`），工作流带着测过的脚本和共享的 Python 库 `vstudio`。

## 一次任务怎么走

1. **说需求。** 说清楚要做什么，加上素材：一段口播、一节 70 分钟的课、一文件夹旅行素材、一份脚本都行。比如：「把这节课切成 10 条竖屏切片，发抖音和小红书，每条一分钟以内」，或者「用这张大疆卡做 12 条左右的视频，每条一个主题，发 YouTube 和小红书」。
2. **出方案。** 千剪读完素材做出方案：用哪个工作流和模板、做几条、发哪些平台、每个平台的版本多长、大概多久、可能花多少钱。
3. **制作。** 在你的 Mac 上剪。[自动驾驶](/docs/zh/app/autopilot/)（默认）下，日常的选择由 AI 来做（拿不准的口头禅、开头、封面、配乐），每个选择都记下理由，之后随时可以改。选了**先问我**，就先确认方案、看一条试看，再做剩下的。整个过程可以在[实时运行页](/docs/zh/app/live-run/)上看。
4. **审片。** 做好的文件会自动质检（漏字、画面卡住、响度、时长、字幕语言、画面文字），还有一道闪烁筛查；它也可能把明亮的运动物体标出来，所以它的标记是提醒你去看一眼。历史和讲解类旁白里 AI 说不准的「最大」「第一」和数字会被改软或删掉，列在 `facts.md` 里。只有真正卡住的事和被标出来的成片会进收件箱。做好的成片都可以打开，用大白话再改。
5. **发布。** YouTube 走官方 Data API：你在自己的浏览器里用 Google 登录，按下发布或排期，就上传视频、封面和文案。其他平台由 Mac 应用在内置浏览器里打开平台自己的上传页，把视频和文案填好，由你按下发布。你不按发布或排期，什么都不会发出去（除非你自己打开了「自动发布排好的视频」）。

每一步的细节见：[首页](/docs/zh/app/home/)、[自动驾驶和先问我](/docs/zh/app/autopilot/)、[批量与审片](/docs/zh/concepts/batch-review/)、[发布](/docs/zh/concepts/publishing/)。

## 适合谁

- **批量更新的创作者**：录一次，发一周，每条都按平台要求的尺寸、时长和响度出片。
- **播客和访谈**：一场长对话剪出多条切片，需要时给嘉宾遮脸、名字打码。
- **讲课和做课的人**：把课程、直播回放切成竖屏切片或分集，或者[把讲稿做成有配音的课程视频](/docs/zh/guides/course-from-notes/)。
- **口播创作者**：去气口、去口头禅和重复，加字幕、记笔记面板，配好封面。
- **工作室**：多个客户的批次并排跑，每个客户的风格和术语表各管各的。

## 哪些在本机运行

转写、剪辑、特效、渲染和质检都在你的 Mac 上完成。免费配音也在本机：英文 Kokoro，中文 Qwen3-TTS（Apple 芯片）。AI 用你自己的：已登录的 Claude Code 或 Codex CLI（不需要 API key）、通过 ACP 接入的其他编程助手（Gemini CLI、Cursor CLI、GitHub Copilot CLI、OpenCode、Qwen Code、Kimi CLI、CodeBuddy、iFlow CLI）、API key（Anthropic、OpenAI、DeepSeek、通义千问、Kimi、智谱 GLM、豆包、OpenRouter、Gemini、ElevenLabs；通义千问、Kimi、GLM、豆包可选国内或国际接入点），或者本地模型（Ollama、LM Studio、vLLM、llama.cpp、本地 whisper）。每个请求、项目或对话都能单独选 AI 和模型（`/model`）。

用到 AI 时，发给模型的是文字（逐字稿、字幕、标题、你的讲稿），视觉规划还会发静帧拼图（contact sheet）。选择云端转写时会发送音轨，云端生成则接收该次需要的参考输入。内部测试里，一节 72 分钟的课剪成 24 条、每条 4 个平台，共 96 个文件，AI API 费用 0.73 美元，平均每条约 0.03 美元。详见 [AI 服务](/docs/zh/concepts/ai-providers/) 和 [隐私](/docs/zh/concepts/privacy/)。

## 以前叫 video-studio 和日剪

千剪是这个项目的新名字。开源技能和引擎以前叫 **video-studio**，桌面应用以前叫 **Daycut**（日剪）。为了让已有的安装继续能用，有几处名字没变：

- Claude Code 技能仍叫 `video-studio`，安装在 `~/.claude/skills/video-studio`
- Python 包仍叫 `vstudio`
- 只有仓库地址换成了 `github.com/zyziyun/reelfold`

## 相关页面

- [安装 Mac 应用](/docs/zh/start/install-mac/)
- [安装 Claude Code 技能](/docs/zh/start/install-skill/)
- [第一个项目](/docs/zh/start/first-project/)
- [示例指令](/docs/zh/examples/)
