# 数字人舞台 + 管理台

角色居中，对话气泡浮在她右侧，底部一条输入坞；后台可以换模型、换音色、换大模型。
核心是一句话：**业务系统按自己的节奏让她说话，并且能等到「她说完了」。**

视觉契约见 [DESIGN.md](DESIGN.md)：浅色工作台，朱红单一强调色，深色块只用于状态磁贴、
代码块和日志。改样式前先读它。

```
avatar-chat/
  server/
    app.py      装配：建 app、挂路由、挂静态目录（约 50 行）
    runtime.py  进程级共享状态：store / hub / 生命感引擎 / 合成
    routes/
      stage.py    /v1/stage/{id}/...：发言、取消、打断、SSE 事件
      pages.py    /api/config、/ws、/ws/voice、一轮对话的状态机
      admin.py    /admin/api/...：模型/舞台/音色/供应商/知识/规则/术语/声纹/生命感
      probe.py    /admin/api/providers/{id}/synth|transcribe|chat：三个测试台
      training.py /admin/api/dataset/...：训练语料生成任务
    stage.py    utterance 队列、状态机、事件
    store.py    config.json 读写（舞台/模型/供应商/音色/知识库/规则），含旧配置迁移
    providers/  供应商注册表 + 适配器，按能力分目录：
                asr/（识别）、tts/（合成）、llm/（大模型），一家一个文件
    voice.py    /ws/voice 的会话状态机（唤醒 / 按住说话 / 打断）
    vad.py      A1 端点检测：silero VAD，本地常驻
    wake.py     A0 语音唤醒：sherpa-onnx KWS，本地常驻
    wake_probe.py  /ws/wake：唤醒自检通道，逐段诊断采集/传输/唤醒
    audio.py    WAV 解析封装、格式判定、ffmpeg 转码
    library.py  解析 LivLiv 与 Cubism 模型包
    tts.py      SAPI / Edge 的底层实现（被 providers/tts/ 下的适配器调用）
    brain.py    人设提示词 + 离线规则引擎
    text.py     断句 + [标签] 解析
  web/          舞台页（观众看的）；wake-local.js 浏览器唤醒，wake-test.html 自检页
  admin/        管理台（你用的）
    admin.js    入口：启动导航、装图标、拉第一份数据
    js/         一个视图一个模块（stages / models / life / asr / tts / llm / dataset …）
                provider-test.js 测试台：控件由厂商声明的能力下发
                background.js    背景层：渐变 / 图片 / 视频 + 模糊、压暗
  assets/
    player/     LivLiv Player 构建产物
    cubism/     Cubism 渲染器（Pixi + untitled-pixi-live2d-engine）
    core/       live2dcubismcore.min.js（Live2D 官方）
    characters/ 模型包
  renderer/     Cubism 渲染器源码（npm + vite，构建到 assets/cubism）
  docs/
    STRUCTURE.md 代码结构：改哪个功能该开哪个文件
    PROVIDERS.md 供应商层：数据结构、适配器契约、怎么加一家
    VOICE.md     语音交互：三种问法、状态机、协议、调参、许可
    LIFE.md      角色生命感：B1–B5 的实现顺序、策略闸门、隐私边界
    DATASET.md   唤醒词训练数据：合成、增强、质检、导出压缩包
  tools/
    fetch_voice_models.py 下载本地唤醒/VAD 模型
    build_wake.py         一次性构建浏览器唤醒资源（不是服务）
    pack_wake_wasm.py     把本地模型打成浏览器 WASM 资源包
  tests/
    admin_iface.py      管理台接口（术语表/声纹/音色情感/舞台语音分区）
    admin_browser.py    管理台 13 个视图逐个渲染，任何前端报错即失败
    provider_bench.py   三个测试台端到端：分类正确、参数随厂商变、合成/识别/对话真跑
    voice_e2e.py     协议 + 状态机 + 真 ASR 全链路
    voice_local_wake.py 浏览器唤醒：待机零上传 + 命中后正常问答
    voice_browser.py 真浏览器 + 假麦克风
    life_policy.py   B 组生命感：策略闸门顺序、预演、tick 默认值、状态重启恢复
    dataset_pipeline.py 训练数据：规划、近音词、增强、质检闸门、打包、取消
  var/
    config.json 全部配置
    audio/      合成缓存
    models/     本地唤醒/VAD 模型（脚本下载，不入库）
```

## 启动

推荐用 Python 直接启动，不用进 PowerShell、也不用先激活虚拟环境：

```powershell
cd F:\easy_live2d\live2d数字人\avatar-chat
python run.py
```

- 舞台：http://127.0.0.1:8000/ （**先点一下页面**，浏览器才允许出声）
- 管理台：http://127.0.0.1:8000/admin

`run.py` 会自动切到 `.venv` 里的解释器（用系统 python 启动也没问题），启动后自动打开浏览器，`Ctrl+C` 停止。

| 参数 | 说明 |
|---|---|
| `--port` / `-p` | 监听端口，默认 `8000`（环境变量 `AVATAR_PORT` 可覆盖） |
| `--host` / `-H` | 监听地址，默认 `127.0.0.1`；`0.0.0.0` 表示局域网可访问 |
| `--reload` / `-r` | 改 `server/`、`admin/`、`web/` 下的代码自动重启（开发用） |
| `--no-browser` | 启动后不自动打开浏览器 |

```powershell
python run.py --port 8012          # 换端口
python run.py --reload             # 开发模式
python run.py -H 0.0.0.0 --no-browser
```

输出是 UTF-8；在 PowerShell 5.1 里重定向后请按 UTF-8 读回，否则中文会是乱码：

```powershell
python run.py *> run.log
Get-Content run.log -Encoding UTF8 -Wait
```

PowerShell 脚本仍然保留，等价于 `python run.py`：

```powershell
.\run.ps1
.\run.ps1 -Port 8012 -Reload
```

首次准备：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install fastapi "uvicorn[standard]" pywin32 python-multipart edge-tts
```

## 核心概念：Utterance

一次「说话」就是一个 utterance，不是一个 chat turn。这是它能接业务流程的原因。

```http
POST /v1/stage/{stageId}/utterances
{
  "text": "订单已经处理完成。[smile]",
  "priority": "queue",
  "wait": false
}
```

```json
{
  "utteranceId": "u_8f2a1c",
  "utteranceIds": ["u_8f2a1c"],
  "status": "queued",
  "clips": 1
}
```

| 字段 | 说明 |
|---|---|
| `text` | 要说的话，支持 `[smile]` `[nod]` 标签，按句号/问号/感叹号自动断句 |
| `audioUrl` | 你自己的 TTS 已经生成好了音频，直接给她播。**给了就不走服务端 TTS** |
| `duration` | 配合 `audioUrl` 用，告诉服务端这段多长 |
| `expression` | 强制指定表情，覆盖标签 |
| `actions` | 强制指定动作，例如 `["nod"]` |
| `cues` | 预留：细粒度时间点（说到某词做动作） |
| `priority` | `queue` 排队 / `interrupt` 打断当前这句 |
| `wait` | `true` 阻塞到整段说完再返回 |

### 其余舞台接口

```http
GET  /v1/stage/{id}/state                     当前状态 + 队列 + 最近 10 条
GET  /v1/stage/{id}/utterances/{uid}          单条状态
POST /v1/stage/{id}/utterances/{uid}/cancel   取消某条
POST /v1/stage/{id}/interrupt                 立刻打断
POST /v1/stage/{id}/clear                     清空队列
POST /v1/stage/{id}/say                       便捷版：带标签的一段话，自动断句
GET  /v1/stage/{id}/events                    SSE 事件流
```

### 事件流

```js
const es = new EventSource('/v1/stage/default/events')
es.addEventListener('utterance.ended', (e) => {
  const { utteranceId, text } = JSON.parse(e.data)
  // 她说完了，可以走下一步
})
```

事件类型：`utterance.started` / `utterance.ended` / `utterance.canceled`。
浏览器每播完一段会回 `{"type":"played"}`，服务端据此推进队列——**不靠猜时长**。

### 三种驱动方式

```python
# 1. 同步：等她说完再往下走
requests.post(f"{BASE}/v1/stage/default/utterances",
              json={"text": "第一步完成。", "wait": True})

# 2. 异步：发完就返回，用事件回调
uid = requests.post(..., json={"text": "稍等一下。"}).json()["utteranceId"]

# 3. 抢占：告警类，打断正在说的
requests.post(..., json={"text": "注意，出现异常。", "priority": "interrupt"})
```

## 管理台

打开 `/admin`，十三个页面。左侧导航按「舞台 / 角色 / 训练 / 对话 / 接入 / 工具」
分组：首次进入每组默认折叠，切到组内页面自动展开，并记住上次的展开状态。

| 页面 | 作用 |
|---|---|
| 舞台 | 一个业务场景一个舞台：绑模型、音色、回复源、识别供应商、人设；语音分区含唤醒/断句/垫场/情绪/说话人/翻译 |
| 模型库 | 上传 zip（Cubism 或 LivLiv），自动解析表情/动作组，配**语义映射** |
| 生命感 | 待机节拍、主动交互、存在感知、情绪持久化、视线注意（B 组），含预演与真播 |
| 训练数据 | 多音色合成唤醒词语料，自动增强与质检，导出可直接训练的压缩包 |
| 语音识别 | 识别供应商配置 + 识别台：上传音频、选语种/热词，当场看转写 |
| 语音合成 | 合成供应商 + 音色管理 + 合成台：文本、音色、语速/音量/音高/情绪，直接试听 |
| 大模型 | 大模型供应商配置 + 对话台：流式直连厂商，不过舞台人设 |
| 知识库 | 上传资料，回答前检索相关段落 |
| 互动规则 | 关键词命中直接回复，优先于大模型 |
| 术语表 | 品牌名/专名一份数据两处用：自动补 ASR 热词、约束外译（A11） |
| 声纹 | 本地注册说话人声纹，区分主人与访客，不出机（A5） |
| 动作调试 | 逐个试播动作/表情，核对映射，开关眼神跟随 |
| 参数调试 | 像 Cubism Viewer 一样逐项拖参数、调部件透明度、导出参数快照 |
| 调试台 | 用业务同一条路径发 utterance，看事件流和实时状态 |

### 供应商：识别 / 语音 / 大模型

三类外部服务都走同一套「供应商记录 + 适配器」，换一家只改管理台里的卡片，
舞台和业务代码不动。详见 [docs/PROVIDERS.md](docs/PROVIDERS.md)。

| 类别 | 已内置 |
|---|---|
| 语音识别 ASR | 阿里云百炼 Qwen-Audio-ASR、OpenAI 兼容 `/audio/transcriptions` |
| 语音合成 TTS | Edge TTS、Windows SAPI、阿里云百炼（Qwen-Audio / CosyVoice / Qwen3-TTS / MiniMax）、火山引擎豆包、MiniMax |
| 大模型 LLM | OpenAI 兼容 `/chat/completions`（流式） |

加一家 = 在 `server/providers/asr|tts|llm/` 下加一个适配文件 + 在注册表 `VENDORS`
登记一行（`fields` 描述配置表单，`test` 描述测试台能调什么），管理台自动出现。

「接入」下按能力分三个子页，每页都带一个真实测试台：

- **语音识别**：上传音频，选语种/热词，看转写文本与耗时。
- **语音合成**：写文本、挑音色，调这家真支持的语速/音量/音高/情绪，当场试听。
- **大模型**：流式对话框，直连厂商接口，用来判断模型本身通不通。

测试台的控件由厂商声明下发：Edge 出语速/音量/音高三个滑块，SAPI 只出语速档位与
音量，MiniMax 多一个情绪下拉。百炼一张卡片里装了四族模型，面板会按当前模型裁剪：
Qwen-Audio 与 CosyVoice 有语速/音量（CosyVoice 另有音高与情绪），Qwen3-TTS 只有
语种。**加供应商不用改前端。**

### 语音输入：三种问法

| 交互 | 怎么用 | 打断 |
|---|---|---|
| **语音唤醒** | 开常听 → 喊「你好小哈」→ 直接说话 | 她回答时你开口，自动停嘴听新问题 |
| **按住说话** | 按住麦克风说，松开识别 | 她回答时按下按钮，立刻停嘴 |
| **打字** | 输入框 Enter | 她回答时发新问题，立刻停嘴 |

麦克风按钮在「舞台 → 语音输入」里打开并绑定 ASR 供应商后出现。需要 **localhost 或 HTTPS**。

语音唤醒还要装本地模型（约 12MB，不装则只有后两种）：

```powershell
.\.venv\Scripts\python.exe -m pip install sherpa-onnx pypinyin numpy
.\.venv\Scripts\python.exe tools\fetch_voice_models.py
```

**唤醒默认在浏览器里跑**（sherpa-onnx WASM，独立 Worker）。待机期间**一个字节都不
上传**，喊中了才开始送音频，响应也不用等网络往返。

浏览器资源是一次性构建的静态文件，**不是服务、不占端口**：

```powershell
.\.venv\Scripts\python.exe tools\build_wake.py
```

产物在 `assets/wake/`（约 17MB，gitignore）。已构建过再跑会直接跳过，`--force` 重建。
只在换机器、删了 assets、或更新唤醒模型时需要重跑。

**不构建也能用**：页面自动退回服务端唤醒，只是待机要持续推流。桌宠壳 / 终端采集端
跑不了 WASM，本来就走服务端那条路，协议一致。

唤醒词和断句都在**本机**跑，只有切出来的那一段音频才上云识别。
状态机、协议、调参和许可红线见 [docs/VOICE.md](docs/VOICE.md)。

喊了没反应就跑 `tools\check_voice.py`，它会指出断在哪一环。要在浏览器里逐段看
「麦克风 / 传输 / 唤醒模型 / 识别」断在哪，打开 `/wake-test.html`（舞台页 Debug ·
语音状态里也有入口）。

### 语义映射：换模型不用改代码

每个模型的 motion group 和 expression id 都不一样。管理台里把业务词映射到模型自己的 id：

```
smile → F01
nod   → TapBody#2
```

业务代码永远只写 `smile` / `nod`，换模型只改映射表。上传时会自动猜一版，猜不准可以手改。

**动作要映射到具体的 motion，不要只映射到组。** 一个组里通常有好几个动作（Haru 的
`TapBody` 里是害羞 / 挥手 / 抱臂 / 微笑）。只写组名时引擎会随机挑一个，于是「点头」
可能播成挥手。`组名#序号` 才是指定某一个。

### 动作按钮从哪来

舞台左下角的按钮**不是写死的**，而是这个模型实际拥有的动作（跳过 idle 组）。所以：

- Haru 显示「害羞 / 挥手 / 抱臂 / 微笑」
- 只有 idle 的模型不显示任何按钮
- 换模型不用改前端

模型导出的动作通常只有文件名（`haru_g_m26.motion3`），看不出是什么。管理台
「模型库」→「动作名」给它们起中文名，舞台就按这个显示。

### 动作播完回到默认

Cubism Editor 导出的动作经常带 `Loop: true`，直接播会一直循环卡在动作里。
渲染器统一用 `loop: false` 播放，并在结束时显式切回 idle 组——不依赖模型的元数据。

### 鼠标跟随

舞台监听整页的 `pointermove`（不是只在 canvas 上，否则被上方浮层挡住就失效），
把光标位置归一化到 -1..1 后直接写进引擎的 `focusController`，头和眼睛会跟着转，
阻尼 0.6 避免甩得太猛。运行时可以 `player.setPointerTracking(false)` 关掉。

> 不要用 `model.focus(x, y)` 做这件事：它会先把画布坐标转回模型坐标，再取
> `atan2` 的方向塞进控制器，结果是幅度被压扁、方向被旋转（鼠标在上，她往下看）。

### 动作调试窗口

管理台 →「动作调试」。它用当前舞台绑定的模型，走和线上完全相同的渲染路径：

- 动作/表情列表按模型真实条目生成，未映射的业务词直接标黄。
- 「设为…」把某个动作/表情绑到业务词，写回模型的 `mapping`。
- 构图可切「完整显示」看全身（舞台构图可能裁掉腿），缩放滑块单独生效。
- 「眼神跟随鼠标」开关控制指针追踪；九宫格手动注视会先关掉追踪，两者不打架。

调试页离开时会销毁 WebGL 上下文和监听器，不会在后台继续吃帧。

## 换语音

管理台「接入 → 语音合成」→ 确认/新建一个供应商 → 在合成台试听调参 → 下方「音色」
新建 → 选供应商和音色 → 保存，然后在「舞台」里绑上。

- **SAPI**：离线、20ms 出结果，但音质一般
- **Edge TTS**：在线、音质明显更好，中文有 8 个音色（晓晓、云希等）

想接阿里云/火山/GPT-SoVITS，在 `server/providers/tts/` 写一个适配文件并登记到
`VENDORS`，实现 `available / voices / synth` 三个函数即可，舞台不用改。
契约见 [docs/PROVIDERS.md](docs/PROVIDERS.md)。

## 换大模型

回复源有三种，只有选「大模型」才会走 LLM：

- `rules` — 本地规则，零依赖
- `llm` — 舞台里绑定的 LLM 供应商（OpenAI 兼容接口，流式）
- `script` — 业务自己决定说什么，服务端不生成

你的业务场景里，大部分台词应该是 `script`（直接 POST utterance）或 `webhook`（业务算好回什么）。LLM 只在自由问答时介入。接口不可用时会自动退回规则引擎，舞台不会哑。

## 换模型

管理台「模型库」→ 上传 zip。支持三种：

| 格式 | 入口文件 | 状态 |
|---|---|---|
| LivLiv | `model.json`（带 `layers`） | 解析 + 播放都已接通 |
| Cubism 3/4/5 | `model3.json` | 解析 + 播放都已接通（Pixi v8 + Cubism Core 5） |
| Cubism 2.1 | `model.json` + `*.moc` + `*.mtn` | 解析 + 播放都已接通（legacy 运行时） |

Cubism 2 与 LivLiv 都用 `model.json` 做入口，靠内容区分：有 `layers` 是
LivLiv，有 `model`/`textures`/`.moc` 是 Cubism 2。Cubism 2 没有 Expressions
块，表情只能来自模型自带的 `.exp.json`；动作按 `idle`、`tap_body` 等组名
自动打标签。

Cubism 播放需要 `live2dcubismcore.min.js`（已放在 `assets/core/`，来自
[Live2D 官网](https://www.live2d.com/download/cubism-sdk/download-web/)，**不要用 npm 上同名的第三方包**）。

渲染器源码在 `renderer/`，改完这样重新构建：

```powershell
cd renderer
npm install
npx vite build        # 输出到 ../assets/cubism/cubism.js
```

`web/app.js` 会按 `model.format` 自动选 LivLiv、Cubism 或 Cubism 2 分支，业务接口完全一样。

构建会输出两个入口：`cubism.js`（Cubism 3/4/5）和 `cubism2.js`（Cubism 2.1）。
Cubism 2 依赖 `assets/core/live2d.min.js`，它必须是**经典脚本**并先于渲染器加载；
上游原始 ESM 放在 `renderer/vendor/live2d.core.mjs`（它含重复的顶层声明，
不能直接当模块或脚本用），需要时重新生成：

```powershell
node renderer/vendor/build-live2d-core.mjs
```

### Cubism 构图

Cubism 模型的画布单位不是像素（Haru 是 2400×4500），所以每个模型都要单独调构图。
管理台「模型库」→「构图」：填充方式（铺满/完整显示）、缩放、水平/垂直偏移，
保存后刷新舞台即可。存的是模型记录里的 `view` 字段。

### 口型是怎么来的

模型 `model3.json` 里声明了 `LipSync` 组（通常是 `ParamMouthOpenY`）。播放音频必须走
渲染引擎自己的 `model.speak()`：引擎持有音频和 analyser，才会在每帧把音量写进
`LipSync` 参数。自己 `new Audio()` 播虽然有声，但引擎不知道在播，嘴不会动。

### 参数调试（Cubism Viewer 那套）

「动作调试」是按**动作/表情**试播；「参数调试」是直接按**参数**调，对应 Cubism Viewer
左侧那排滑块。两者走同一条渲染路径，看到的和线上一致。

- 参数表来自模型自己的 `cdi3`（DisplayInfo）：有中文/日文名、按「顔 / 目 / 口 / 胴体」分组。
  模型没带 cdi3 时退回裸 id，功能不受影响。
- 滑块的 min/max/default 取自 moc3，不是猜的。拖一下就自动锁定该参数，之后动作、物理、
  眨眼都不会再改写它；取消勾选即交还运动引擎。
- 参数写入走核心的参数索引，不是字符串 id。Cubism 核心按对象句柄比较 id，直接传字符串会
  静默写进一个不存在的参数槽，界面看起来正常但模型不动。
- 未锁定的行每 500ms 回读一次真实值，所以「当前值」永远是模型真正在用的值，不会骗人。
- 部件透明度按 `cdi3` 的 Parts 列表逐项调，双击滑块恢复 1.0。
- 「复制当前参数 JSON」导出 `{ model, parameters, parts }`，可直接贴给美术或写进动作文件。

已知边界：Cubism 2.1 的核心只支持按 id 读写、不能枚举参数表，所以那一栏只提示去看「动作调试」。
参数快照目前只做导出，还没有「保存到模型」——如果要把某个表情固化成默认值，建议直接改 moc3
或在 Cubism Editor 里导出表情。

## 已验证

- utterance 排队、`wait` 阻塞、`interrupt` 打断、`clear`
- SSE 事件流，浏览器播完回执推进队列
- 多句自动断句 + 标签逐句生效
- Edge TTS 合成 → 字幕 → 口型（峰值 90%+）
- Cubism（Haru）真实渲染 + 口型 + 表情 + 动作组
- 动作播完自动回 idle；动作按钮按模型实际动作生成
- 鼠标跟随（头 + 眼睛）
- 角色生命感（B 组）：待机节拍、主动交互（任务完成/失败/久坐/定时提醒）、
  存在感知、情绪持久化、视线注意；服务端策略闸门 + 页面侧导演，摄像头帧不出浏览器
- 动作调试窗口：试播、映射核对与写入、构图切换、眼神跟随开关
- zip 上传 → 解压 → 解析 → 自动生成语义映射（LivLiv、Cubism 3/4/5、Cubism 2.1）
- 管理台十三个页面渲染、构图编辑器、无控制台报错
- 浅色工作台重构：舞台 / 管理台 / 唤醒自检三页统一视觉，真浏览器截图核对，三种语音入口回归通过
- 供应商层：新建/编辑/测试/删除，舞台与音色绑定，旧配置自动迁移
- 语音唤醒：真语音命中唤醒词 → VAD 断句 → 百炼识别 → 回答上屏
- 三种入口（唤醒 / 按住说话 / 打字）各自在她说话时打断，并接上新问题
- 真浏览器 + 假麦克风跑通 AudioWorklet、常听开关、按住说话与常听并存

## 已知边界

- SAPI 仅 Windows；Edge TTS 需要联网。
- 浏览器麦克风只在 localhost 或 HTTPS 下可用；按住说话的 webm 转 wav 需要本机装 ffmpeg
  （常听走 PCM，不需要 ffmpeg）。
- 唤醒词只支持中文；还没有说话人区分（A5）、情绪感知（A7）、垫场响应（A8）。
- KWS 模型许可需逐个确认，商用前读 [docs/VOICE.md](docs/VOICE.md) 的红线备忘。
- 断句按中文标点，单句超过 42 字在逗号处再切。
- 配置存在 `var/config.json`，单机单进程。要多实例就把 `store.py` 换成数据库。
- 管理台**没有登录**。部署到公网前必须加认证或限制来源 IP。
- Cubism Core 授权：个人/小规模免费；「Expandable Application」（中大型企业发布）
  需向 Live2D 申请，发布前一个月提交。

## 许可

角色 Kujira（p01）：上善无形、ZipZipPipe（CC BY-NC-SA 4.0），模型由 LivLiv 制作，见
`assets/characters/CREDITS.md`。公开使用请保留署名。
角色 Haru：Live2D 官方示例模型，遵循 Live2D 官方示例模型授权。
Cubism Core 与模型资产各自遵循 Live2D 官方协议。
