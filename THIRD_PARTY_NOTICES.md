# 第三方代码

仓库里直接带的，或从别处改来的部分。它们不受根目录 MIT 许可覆盖，各按原许可。

| 部分 | 来源 | 许可 | 位置 |
|---|---|---|---|
| 手机听写（千问小号）的编码、解码、分词、声学特征 | [soniqo/speech-swift](https://github.com/soniqo/speech-swift) | Apache-2.0，有改动，写在各文件开头 | `ios/TowerMirror/Sources/iOS/Voice/Ear/Qwen3/`，许可文本 `Speech-Swift-LICENSE.txt` |
| Aura 配色 | [daltonmenezes/aura-theme](https://github.com/daltonmenezes/aura-theme) | MIT | `tower_themes/aura/`、`tower_themes/aura-soft/`，声明在文件开头 |
| Lucide 图标 | [lucide-icons/lucide](https://github.com/lucide-icons/lucide) | ISC，部分来自 Feather（MIT） | `tower_app/features/web/core/icons/`，许可文本 `LUCIDE-LICENSE.txt` |
| 机器人头像里的星球图 | [Solar System Scope](https://www.solarsystemscope.com/textures/) 的星球贴图（基于 NASA 数据，少数几颗为想象） | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，有改动：投到球面、打光、调色，加光边和光环 | `tower_plugins/bots/planets/` |
| cua-driver 的许可文本（程序本身不在仓库） | cua-driver | 见随附文本 | `tools/visitor-helper/licenses/cua-driver/` |

`desktop-go/` 打包时用到 [Wails](https://github.com/wailsapp/wails)（MIT）及其 Go 依赖，版本见 `desktop-go/go.mod`；源码不在仓库里。

不在仓库、需要自己下载的内核、语音库和模型（Chromium/CEF、sherpa-onnx、onnxruntime、各语音模型）按各自的许可使用。
