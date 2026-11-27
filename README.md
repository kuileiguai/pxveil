# PixelVeil

一个能被人喊名字唤醒、能听会说、有表情和动作的 Live2D 数字人。

浏览器里跑舞台页和管理台，服务端负责合成、识别、对话和 utterance 队列。
支持 LivLiv / Cubism 3-5 / Cubism 2.1 三种模型格式，换模型、换音色、换大模型
都在管理台里点，业务代码不用动。

## 里面有什么

| 目录 | 是什么 | 怎么跑 |
|---|---|---|
| `live2d数字人/avatar-chat/` | **主体**：舞台页 + 管理台 + 训练数据生成 | `python run.py` |
| `live2d数字人/wake-trainer/` | 唤醒词微调，把录音变成 KWS 模型 | `python -m wake_trainer run --text 你好小哈 --zip wake.zip` |
| `tools/psd/` | PSD 分层 / 补图脚本，离线一次性工具 | 手动 `python tools/psd/inspect_psd.py` |

`live2d数字人/player/` 是第三方开源播放器（[`@livliv-dev/player`](https://github.com/livliv-dev/player)，
Apache-2.0），不随仓库分发；它的构建产物已经放在 `avatar-chat/assets/player/`，运行不需要它。

## 最快跑起来

```powershell
cd live2d数字人/avatar-chat
python run.py
```

- 舞台：http://127.0.0.1:8000/ （**先点一下页面**，浏览器才允许出声）
- 管理台：http://127.0.0.1:8000/admin

`run.py` 会自动切到 `.venv` 里的解释器，用系统 Python 启动也没问题。首次准备
（建虚拟环境、装依赖、下唤醒模型）见
[avatar-chat/README.md](live2d数字人/avatar-chat/README.md)。

## 想改代码

先读 [avatar-chat/docs/STRUCTURE.md](live2d数字人/avatar-chat/docs/STRUCTURE.md)：
它按“要改某个功能该打开哪个文件”组织，包含后端三条导入线、前端一个视图
一个模块的约定，以及加新视图要动哪五个地方。

其余文档各管一块：

- [PROVIDERS.md](live2d数字人/avatar-chat/docs/PROVIDERS.md) 供应商层：怎么加一家 ASR/TTS/LLM
- [VOICE.md](live2d数字人/avatar-chat/docs/VOICE.md) 语音交互：三种问法、状态机、协议
- [LIFE.md](live2d数字人/avatar-chat/docs/LIFE.md) 生命感：待机节拍、主动说话、情绪
- [DATASET.md](live2d数字人/avatar-chat/docs/DATASET.md) 训练语料：合成、增强、质检、打包

## 仓库里没有什么

下面这些按 `.gitignore` 排除，需要时本地生成或自行下载：

- `avatar-chat/var/` —— 运行时数据。`config.json`（**存着各家 API Key**）、合成缓存、
  本地唤醒模型、测试截图都在这里；删掉后首次启动会自动重建一份空白配置。
- `avatar-chat/assets/wake/` —— 浏览器唤醒资源，约 17MB，用
  `tools/build_wake.py` 从本地 ONNX 模型打包。
- `live2d数字人/player/` —— 第三方播放器源码，见上面的仓库地址。
- PSD 源文件、参考模型包、`psd_work/`、`psd_inspect/` —— 美术素材与中间产物。

## 许可

本仓库尚未选定代码许可，默认保留所有权利。

第三方资产各自遵循原协议，**不要**把它们当作本仓库代码的一部分再分发：

- 角色 Haru：Live2D 官方示例模型，遵循 Live2D 官方示例模型授权。
- 角色 Kujira（p01）等：见 `avatar-chat/assets/characters/CREDITS.md`。
- Cubism Core：个人/小规模免费；“Expandable Application”（中大型企业发布）
  需向 Live2D 申请。
- `assets/player/` 构建自 LivLiv Player（Apache-2.0）。

角色素材与 Cubism Core 的授权红线见
[avatar-chat/docs/VOICE.md](live2d数字人/avatar-chat/docs/VOICE.md)。
