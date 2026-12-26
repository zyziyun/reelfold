<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b> · <a href="README.fr.md">Français</a> · <a href="README.es.md">Español</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/wordmark-on-dark.svg">
    <img alt="Reelfold 千剪" src="docs/brand/wordmark-on-light.svg" width="340">
  </picture>
</p>

<p align="center"><b>千剪 Reelfold · 给创作者的免费 Mac 视频剪辑工作台</b><br>
一整天的素材，逐条拉片，分别精剪。选好镜头后，再批量制作带字幕、封面和发布文案的视频。</p>

<p align="center">
  <a href="https://github.com/zyziyun/reelfold/releases/latest">下载 Mac 版或 Windows 预览版</a> ·
  <a href="https://reelfold.com/zh/demo/">30 秒看全流程</a> ·
  <a href="https://reelfold.com/docs/zh/">使用文档</a> ·
  <a href="https://reelfold.com/zh/">官网</a> ·
  <a href="docs/PRESS_KIT.md">媒体资料</a> ·
  <a href="LICENSE">许可</a>
</p>

<p align="center">
  <a href="https://reelfold.com/zh/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=organic-discovery#tour">
    <img src="apps/site/public/media/tour-review.jpg" alt="千剪素材初剪界面，左边逐条切换视频，右边是带时间点的要求清单和可拖入的照片" width="840">
  </a><br>
  <a href="https://reelfold.com/zh/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=organic-discovery#tour"><b>▶ 20 秒看素材拉片</b></a> ·
  <a href="https://reelfold.com/docs/zh/app/review-footage/">图文指南</a>
</p>

<p align="center">⭐ 如果千剪帮到了你，欢迎<a href="https://github.com/zyziyun/reelfold">在 GitHub 上给我们点个 Star</a>！</p>

## 上一条在后台剪，下一条接着看

1. 打开 **首页 → 素材初剪**，一次选中视频和照片，支持 HEIC。每条素材都有自己的要求清单。
2. 看到 0:13，暂停说一句「从开头到这里剪掉」，记下后继续看。想叠图时，记一句「右边放张照片，停三秒」，再把照片拖到这条要求上。
3. 点一下自动检查的建议，画面就跳到对应位置。可以采纳、修改或忽略。记要求时不渲染，整条看完再点 **后台处理，继续下一条**。
4. 逐条对照原片复看，还能再改一轮。选中的版本分别保存，原片保留。想拼 Vlog 时，再把选好的素材带到新草稿。

## 从拍摄到发布

- **批量剪辑。** 用一节课做一周的短视频，从访谈里挑高光，或把旅途素材剪成 Vlog。也能从录屏或文字笔记开始。
- **按文稿剪辑。** 删停顿、改字幕，分别做中英文版本。可开提词器录口播，也能后期补配音。
- **画面和声音。** 竖屏裁切跟随主体，检查灯光闪烁，降低背景噪声。支持音乐卡点，内置 52 首 CC0 配乐。
- **适配 20 个平台。** 对比 YouTube 横版、Shorts 竖版和小红书 3:4，检查字幕、封面和安全区。也可导出时间线到 Premiere Pro、DaVinci Resolve 或剪映继续剪。
- **发布日历。** YouTube 走官方 API，支持定时发布。其他支持辅助填写的平台，由你核对上传页并点发布。

![口播 · 切片 · 文艺片 · 卡点 vlog · 播客遮脸 · 讲解短片](docs/demos/strip.jpg)

[批量制作](https://reelfold.com/docs/zh/guides/several-videos/) ·
[录制屏幕](https://reelfold.com/docs/zh/guides/recording/) ·
[分享工作流](https://github.com/zyziyun/reelfold/discussions/new?category=show-and-tell) ·
[提问](https://github.com/zyziyun/reelfold/discussions/new?category=q-a)

## 下载安装

打开 [GitHub 最新版本](https://github.com/zyziyun/reelfold/releases/latest)。Apple 芯片 Mac 选择已签名并公证的 DMG，Windows x64 提供未签名预览版。也可以[从源码构建 Mac 应用](https://reelfold.com/docs/zh/start/install-mac/)。

**Claude Code 技能** · 用 `video-studio` 安装同一套剪辑引擎。

```bash
git clone https://github.com/zyziyun/reelfold ~/.claude/skills/video-studio
~/.claude/skills/video-studio/install.sh
cp ~/.claude/skills/video-studio/persona.example.yaml ~/.claude/skills/video-studio/persona.local.yaml
```

剪辑和渲染在本机完成。可以使用 Claude Code、Codex、其他 ACP 编程助手、自己的 API 密钥或本地模型。选择云端 AI 时，服务商会收到任务所需的输入，并可能另行收费。

## 可以这样说

| 你想要 | 可以这样说 |
|---|---|
| 在当前画面叠图 | 「右边放这张照片，显示三秒。」把照片拖到这条要求上。 |
| 一张卡剪出好几条 | 「把这张大疆卡里的素材做成几条视频，每条一个主题，发 YouTube 和小红书」 |
| 成片导入接着改 | 「这是上周做好的视频：开头再紧一点，换个封面，再出一个抖音竖屏版」 |
| 口播精剪 | 「把这个口播剪一下：去气口、去口头禅和重复，1.1 倍速，加字幕、记笔记、进度条，发小红书」 |
| 长课切片 | 「这个 70 分钟的课切成 3 条竖屏短视频，每条一个知识点，代码放大，带封面和发布文案」 |
| 播客切片 | 「从这个 Zoom 播客里找一段最有意思的 1 分钟，嘉宾遮脸、名字打码，竖屏」 |
| 卡点 vlog | 「迪士尼照片和片段剪一个快节奏卡点 vlog，DAY 标签、地点、音效、弹字，9:16」 |
| 一条发多平台 | 「同一条导出 YouTube Shorts、小红书 3:4、抖音，各自的安全区和响度」 |

[更多示例](https://reelfold.com/docs/zh/examples/)

## 了解更多

[快速开始](https://reelfold.com/docs/zh/start/what-is-reelfold/) ·
[使用指南](https://reelfold.com/docs/zh/guides/talking-head/) ·
[核心概念](https://reelfold.com/docs/zh/concepts/projects/) ·
[参考](https://reelfold.com/docs/zh/reference/) ·
[常见问题排查](https://reelfold.com/docs/zh/help/troubleshooting/) ·
[参与贡献](https://reelfold.com/docs/zh/contributing/)

## 许可

任何个人或企业都可免费使用官方应用、引擎和技能制作视频，包括接单和变现。允许非商业复用代码和分享改版。商业二次开发和商业托管剪辑服务须另获书面许可。此前按 MIT 授予的权利继续有效。[Reelfold Community License 1.0](LICENSE)

字体和模型在安装时从上游下载，
遵循各自的许可（SIL OFL 1.1、Apache-2.0）。HTML 转视频的工作流基于 [HyperFrames](https://hyperframes.heygen.com)。

千剪的前身是 **video-studio**（技能和引擎）和 **Daycut / 日剪**（桌面应用）。已经装在 `~/.claude/skills/video-studio`
的技能照常可用，把远程地址改到新仓库即可：
`git -C ~/.claude/skills/video-studio remote set-url origin https://github.com/zyziyun/reelfold`。
