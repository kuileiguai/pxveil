# 语音交互（A 层）

三种问法，一条对话链路。对应 [ROADMAP.md](../ROADMAP.md) 的 A0/A1/A2/A3/A4。

| 交互 | 怎么用 | 打断 |
|---|---|---|
| **语音唤醒** | 点「语音唤醒」开常听 → 喊「你好小哈」→ 直接说话 | 她回答时你开口，自动停嘴并听你的新问题 |
| **按住说话** | 按住麦克风按钮说，松开识别 | 她回答时按下按钮，立刻停嘴 |
| **打字** | 输入框 Enter 发送 | 她回答时发新问题，立刻停嘴 |

三条入口最后都进同一个回合：`turn_start → reply → utterance`。所以打断规则完全一致，
不存在「语音能打断、打字不能」这种不一致。

## 装模型（只有语音唤醒需要）

```powershell
.\.venv\Scripts\python.exe -m pip install sherpa-onnx pypinyin numpy
.\.venv\Scripts\python.exe tools\fetch_voice_models.py
```

约 12MB，落在 `var/models/`（已 gitignore）。**不装也能用**：按住说话和打字照常，
管理台的唤醒开关会提示模型缺失，舞台页不显示「语音唤醒」按钮。

| 模型 | 用途 | 大小 | 许可 |
|---|---|---|---|
| silero-vad | A1 端点检测 | 0.6MB | MIT |
| sherpa-onnx KWS wenetspeech 3.3M | A0 中文唤醒词 | 11MB（int8） | 代码 Apache-2.0，**模型许可需逐个确认** |

> 商用红线：KWS 模型来自上游，截至 sherpa-onnx issue #3760 部分模型无书面许可。
> 发布前要么取得书面确认，要么用其自训管线训自己的唤醒词。详见 ROADMAP「许可证红线备忘」。

## 喊了没反应？先跑诊断

```powershell
.\.venv\Scripts\python.exe -X utf8 tools\check_voice.py
```

按链路顺序逐环检查（依赖 → 模型 → 唤醒词拼音 → 服务端配置 → 真实语音识别），
第一个 ✗ 就是断点。服务端全绿还不行，就一定是浏览器采集侧，按输出第 6 节确认。

最常见的两个原因：

1. **页面上的「语音唤醒」没点开。** 管理台里开了唤醒只是让它*能*被开，页面每次
   加载默认是关的（隐私考虑）。点一次之后会记住，下次自动恢复。
2. **麦克风没采到声音。** 开常听后输入框下方显示「待机 · 喊名字唤醒」，
   说话时这行字变亮并出现 ●。一直不亮就是没收到声音——系统权限、选错设备、
   静音键，或者页面开在局域网 IP 上（浏览器禁用麦克风）。

按 F12，Console 里每次状态变化都有一行 `[voice]`，能看出走到哪一步。

## 页内语音状态面板

舞台页底部「Debug · 语音状态」展开就是实时状态机，不用开控制台：

```
[standby]  · 已开 12s
▓▓▓▓▓░░░░░░░░░░░░░░
待机 3 · 唤醒 1 · 录音 2 · 识别 1 · 出文本 1 · 12/秒帧 · 峰值 0.412
15:56:57  检测到人声，开始录音
15:56:57  唤醒命中「你好小哈」，开始听你说话
15:56:53  常听已开启：16000Hz 单声道 PCM
15:56:53  麦克风就绪：Default Audio Input · 48000Hz · 回声消除 开
```

关键看三样：

| 现象 | 含义 |
|---|---|
| **帧/秒 = 0** | 页面根本没收到音频：麦克风没开、选错设备、系统静音 |
| **帧/秒正常但峰值 ≈ 0** | 收到的是静音：麦克风被静音、离太远、驱动问题 |
| **帧/秒、峰值都正常，但「唤醒」一直是 0** | 音频到了服务端，是唤醒词或灵敏度问题 |

日志按时间倒序（最新在上），彩色行表示命中或错误。同一个面板也存在于
`tools/check_voice.py` 的服务端视角——两者一起看就能定位断在采集、传输还是识别。

## 独立自检页 `/wake-test.html`

唤醒判定**只由 sherpa-onnx 的 KWS 完成，不经过 ASR**。舞台页的音量条是**浏览器
自己算的**：它跳动只能证明麦克风有声音，不能证明音频到了服务端，更不能证明唤醒
模型听成了什么。自检页把链路拆成三段，每段单独显示：

| 段 | 显示 | 证明什么 |
|---|---|---|
| 1 · 浏览器音量 | 前端峰值 | 麦克风有声音 |
| 2 · 服务端收到 | 帧数 / 秒数 / 峰值 | 音频真的经 WebSocket 到了服务端 |
| 3 · 唤醒模型听到的 | 命中时给拼音 token；另有「说话 N 次 · 命中 M 次」 | 模型把这段音频听成了什么 |

两个容易误读的地方：

- **KWS 只在命中那一步才给 token，没命中时永远是空的**。所以拼音栏空着不代表
  没听到，要看「说话次数」——它按每次「有声音→安静」算一次。
- 唤醒词下面直接标出模型期望的拼音（如 `n ǐ h ǎo x iǎo h ā`）。照这个读；
  词表里没有读音的唤醒词会标红，那种词永远不会命中。

「说话次数 > 0 但命中 0」= 音频到了、模型听到了、但没匹配上：照着拼音读，或到
管理台把阈值调低（默认 0.25，越低越灵敏也越容易误唤醒）。「说话次数一直是 0」
= 根本没采到有效声音，看第 1、2 段。

入口：舞台页 → Debug · 语音状态 → 「打开唤醒自检」，或直接访问
`/wake-test.html?stage=<舞台id>`。它走独立的 `/ws/wake` 通道，和舞台的对话状态机
完全隔离，喊多少次都不会触发回合。

## 唤醒跑在哪：浏览器优先，服务端兜底

ROADMAP 要求「常听本地、识别可配」：唤醒、VAD 必须本地跑（延迟、隐私、断网），
ASR 才上云。这里的「本地」指**用户这台机器**——浏览器也算，而且对网页形态是最优解。

**默认：唤醒在浏览器**（`web/wake-local.js`，sherpa-onnx WASM + 独立 Worker）

- **待机期间零上传。** 只有本地命中后才开始送 PCM。旧路径待机要持续推 ~32KB/s。
- 命中不用等网络往返，喊完立刻响应。
- 服务端不再为每个挂机页面跑 KWS 推理。
- 命中时带 0.5s pre-roll 一起上传，避免「你好小哈，现在几点」被切掉开头。

**兜底：唤醒在服务端**（`server/wake.py`，Python sherpa-onnx）

- WASM 资源没构建、浏览器不支持、或引擎加载失败时自动退回，不会变哑巴。
- **桌宠壳 / 终端麦克风阵列本来就走这条**——它们跑不了浏览器 WASM。

两条路径用的是**同一份 int8 权重**（`tools/pack_wake_wasm.py` 直接从本地 ONNX
打包，不下载额外模型），判定一致；命中后的流程也完全一样：都是发一个 wake 事件，
之后 VAD / ASR / 打断 / 回合都由服务端负责。所以这不是两套唤醒逻辑，而是
ROADMAP 里「采集端 + 舞台服务」那套架构的两个采集端实现。

### 为什么这里曾经比参考页迟钝：帧粒度

AudioWorklet 一帧只有 128 样本（8ms）。把每帧直接丢给 `processAudio`，等于每秒
125 次 Worker 往返 + ONNX 推理；推理跟不上时后到的帧被丢弃，模型听到的音频是
**有空洞**的——没有报错、音量条照常跳动，只是召回率腰斩。参考实现
（`F:\web端唤醒词测试`）先把音频攒成 **1600 样本（100ms）** 再送。

现在 `web/wake-local.js` 同样按 100ms 分块，并留 4 块（500ms）队列吸收抖动。
本机实测每块解码约 26ms（实时率 0.26），掉帧 0。排查现场可用控制台：

```js
window.__voiceDebug()
// {mode:'pcm', local:true, uploading:false, dropped:0, blocks:214,
//  backlog:0, decodeMs:26.4}
```

`dropped` 不是 0 就说明这台机器跟不上——要么 CPU 太弱，要么页面被别的重活拖住。
舞台页 Debug 面板的 `· 掉帧 N` 也是这个数。

构建浏览器资源（一次性，产物是静态文件，不是服务）：

```powershell
.\.venv\Scripts\python.exe tools\build_wake.py
```

它内部跑 `renderer` 的 esbuild 打包和 `tools/pack_wake_wasm.py` 的模型打包。
已构建会跳过，`--force` 重建。

产物在 `assets/wake/`（约 17MB，gitignore，不入库）。`/api/config` 的
`voiceInput.wake.local` 告诉页面资源是否就绪。

A2 回声消除走浏览器 `getUserMedia({echoCancellation:true})`——她的声音从同一台机器
外放出来，不消回声的话识别到的是她自己。这是 ROADMAP 里「软件优先」的那一档。

## 状态机

```
off ──开常听──► standby ──唤醒词──► listening ──VAD开口──► capturing
                  ▲                    │  ▲                  │
                  │                    │  └──识别完，继续听──┘
                  └──静默超时───────────┘        （transcribing 中转）
```

- **standby**：只跑唤醒词，不做识别，不上传任何音频。
- **listening**：已唤醒，等你开口。`conversationSeconds`（默认 20 秒）内可以直接
  接着说，不用再喊名字；超时回 standby。
- **capturing**：VAD 判定你在说话。**累计语音超过 260ms 就打断她**——按音频时长算，
  不是墙上时钟，所以无论客户端是逐帧送还是一次性送，行为一致。
- **transcribing**：这一段送 ASR。期间的音频丢弃，不排队第二个问题。

按住说话是另一条路径：`start` → 音频 → `commit`，不经过 VAD。它和常听可以并存——
常听开着时按住按钮，那一段走按钮自己的缓冲，不会被 VAD 抢走。

## 配置

管理台 →「舞台」→ 语音输入 / 语音唤醒 / 断句。存在 `stage.voice`：

```json
{
  "enabled": true,
  "language": "zh",
  "hotwords": ["产品名"],
  "bargeIn": true,
  "contextTurns": 3,
  "wake": {
    "enabled": true,
    "keywords": ["你好小哈", "小哈小哈"],
    "threshold": 0.25,
    "score": 1.5,
    "conversationSeconds": 20
  },
  "vad": {
    "threshold": 0.5,
    "minSpeechMs": 200,
    "minSilenceMs": 600,
    "maxSpeechMs": 15000
  },
  "filler": {
    "enabled": true,
    "delayMs": 800,
    "phrases": ["让我想想哈", "我查一下哈", "稍等一下哦"],
    "thinkingAction": "tilt",
    "cooldownMs": 8000
  },
  "emotion": {
    "enabled": false,
    "mapping": { "happy": "smile", "sad": "sad", "angry": "neutral", "anxious": "smile", "neutral": "" }
  },
  "speaker": { "enabled": false, "ownerOnly": false, "threshold": 0.6 },
  "translate": { "enabled": false, "autoDetect": true, "targetLanguage": "zh", "providerId": null }
}
```

### A 层其余功能的配置（接口已就位，运行时接线中）

管理台已能配置下列功能，配置会存进 `stage.voice` / 音色记录 / 独立段；
**运行时逻辑（垫场播放、热词合并、情绪标注、声纹比对、翻译播报）是下一步接线**，
开关现在只保存配置，不改变对话行为。声纹注册在模型缺失时返回 503 与提示。

| 功能 | 管理台位置 | 存储 |
|---|---|---|
| A8 垫场响应 | 舞台 →「垫场响应」 | `stage.voice.filler` |
| A7 情绪感知 | 舞台 →「情绪感知」 | `stage.voice.emotion` |
| A5 说话人区分 | 舞台 →「说话人区分」+「声纹」页 | `stage.voice.speaker` + `speakers` 段 |
| A6 情感 TTS | 音色 →「情感风格」 | `voice.emotion.styles`（情感词→厂商 style） |
| A10 多语翻译 | 舞台 →「多语翻译」 | `stage.voice.translate` |
| A11 术语表 | 「术语表」页 | `glossary` 段（词条/别名/外译） |

术语表一份数据两处用：`GET /admin/api/glossary/hotwords` 派生 ASR 热词（词条+别名），
外译字段供翻译约束。运行时把它合并进 `stage.voice.hotwords` 是 A11 的接线点。

声纹是生物特征，**不出机**：`speakers` 段本地存 embedding，管理台只看到维度与样本数
（`GET /admin/api/speakers` 不下发原始向量）。模型放 `var/models/speaker/`，
`server/speaker.py` 的 `available()` 是就绪探针。

接口自检：`tests/admin_iface.py`（先起 8012 服务，见文件头）。

调参经验：

| 症状 | 调哪个 |
|---|---|
| 老是被环境声唤醒 | `wake.threshold` 调高（0.25 → 0.35）；唤醒词换成四字 |
| 喊了没反应 | `wake.threshold` 调低；确认词里的字都在模型词表内 |
| 一句话被切成两半 | `vad.minSilenceMs` 调大（600 → 900） |
| 说完等太久才回答 | `vad.minSilenceMs` 调小（600 → 400） |
| 她自己的声音打断自己 | 确认浏览器给了麦克风权限且 AEC 生效；必要时关 `bargeIn` |

`score`（关键词 boost）不是越大越灵敏。在本项目用的 int8 wenetspeech-3.3M 上实测：
1.5 时 9/10，2.0 时反而降到 7/10（boost 过高会让 beam search 提前/错误触发）。
参考项目的 2.0 是配它自己的 fp32 zh-en 模型，别照抄。`threshold` 对难样本的影响
也很有限——真正的召回瓶颈是模型和上面那条「帧粒度」。

唤醒词是中文短语，运行时用 pypinyin 转成模型的声母/韵母 token（和官方 `keywords.txt`
同格式，已逐词对照官方 `text2token(ppinyin)` 验证一致）。词表里没有的字会被丢弃——
**不会静默误识别**，管理台会提示唤醒不可用。

关键词文件每行是 `tokens :score #threshold @词`。两个分隔符不能混：

- `:score` 是关键词的 boost，越大越容易在 beam search 里活下来；
- `#threshold` 才是触发概率阈值，越大越难触发。

写成 `:0.25` 会被读成**第二个 score**，把 boost 覆盖成 0.25，唤醒几乎永远不触发
（实测同一个难样本：`:0.25` 0/1，改成 `#0.25` 后 1/1）。这一条踩过，别再改回去。

## `/ws/voice` 协议

文本帧是控制，二进制帧是音频。

| 客户端 → 服务端 | 说明 |
|---|---|
| `{"type":"mode","mode":"pcm","wake":"client"\|"server"}` | 常听。`client`=采集端自己检测唤醒（默认，待机不送音频）；省略或 `server`=服务端跑 KWS，需持续送 16k 单声道 16bit PCM |
| `{"type":"wake","text":"你好小哈"}` | 采集端本地命中唤醒词，开对话 |
| `{"type":"start","mime":…}` | 按住说话开始（常听开着时也可用） |
| `{"type":"commit"}` | 松开，提交这一段 |
| `{"type":"cancel"}` | 放弃这一段 |
| `{"type":"close"}` | 关常听 |
| `{"type":"barge_in"}` | 显式打断 |
| `{"type":"blob","audio":"<base64>"}` | 不便送二进制的传输 |
| 二进制帧 | PCM（常听）或整段录音（按住说话） |

| 服务端 → 客户端 | 说明 |
|---|---|
| `state:"ready"` | 连上了，带 `wakeReady` / `vadReady` |
| `state:"standby"` | 待机，等唤醒词 |
| `state:"listening", wake:"你好小哈"` | 唤醒成功；`by:"client"` 表示采集端本地命中 |
| `state:"capturing"` | 正在听 |
| `state:"capturing", level:0.42` | 音量（约 10 次/秒，画麦克风音量条） |
| `state:"transcribing"` | 识别中 |
| `state:"heard", text:"…"` | 识别结果，随后进入正常回合 |
| `bargeIn:"vad"\|"ptt"\|"client"` | 打断已触发 |
| `error:"…"` | 可直接给运营看的消息 |

## `/ws/wake` 协议（自检页专用）

只做一件事：音频进，解码细节出。没有舞台、没有回合，喊多少次都不会触发对话。

| 客户端 → 服务端 | 说明 |
|---|---|
| 二进制帧 | 16k 单声道 PCM |
| `{"type":"reset"}` | 清零计数与解码器 |
| `{"type":"ping"}` | 心跳 |

| 服务端 → 客户端 | 说明 |
|---|---|
| `event:"ready"` | `ready` / `error` / `keywords` / `expected` / `threshold` / `score` / `vadReady` |
| `event:"meter"` | `level` / `peak` / `frames` / `seconds` / `hits` / `attempts`（约 8 次/秒） |
| `event:"tokens"` | `tokens` / `pinyin`——**只在命中那一步**有值 |
| `event:"hit"` | `text` / `count` / `attempts` / `pinyin` |
| `event:"miss"` | `attempts` / `hits`——说了但没命中 |
| `event:"reset"` | 已清零 |

`expected` 是每个唤醒词对应的模型拼音 token，页面用它告诉运营「照着这个读」。

## 测试

```powershell
# 先起一个服务（测试用 8011，不动你 8000 上那个）
.\.venv\Scripts\python.exe -m uvicorn server.app:app --port 8011

.\.venv\Scripts\python.exe -X utf8 tests\voice_e2e.py      # 协议 + 状态机 + 真 ASR
.\.venv\Scripts\python.exe -X utf8 tests\voice_browser.py  # 真浏览器 + 假麦克风
.\.venv\Scripts\python.exe -X utf8 tests\voice_local_wake.py  # 浏览器唤醒：待机零上传
```

三个测试都用**真语音**（Edge TTS 合成、ffmpeg 转 16k 单声道 WAV，首次运行自动生成到
`var/tmp/voice-fixtures`）、**真本地模型**、**真百炼 ASR**，只有 LLM 留在本地规则上，
所以不需要 LLM key。浏览器测试用 Chromium 的 `--use-file-for-fake-audio-capture`
把 WAV 当麦克风输入，跑的是真的 AudioWorklet 和真的 socket 分帧。

依赖：`pip install httpx websockets playwright edge-tts` + `playwright install chromium`，
以及 PATH 上的 ffmpeg（仅用于生成样本）。

覆盖：唤醒命中、VAD 断句、识别文本、回答上屏、三种入口各自的打断、常听开关、
按住说话与常听并存、无控制台报错。自检页本身也在这套假麦克风下跑通：拼音、命中、
说话次数三段都有输出。

`voice_local_wake.py` 专门盯浏览器唤醒的两条保证，用**静音 WAV** 当麦克风证明
待机 12 秒上传 0 帧，再用语音 WAV 证明命中事件带 `by:"client"` 且后续对话正常。
它还检查**检测器跟得上音频**（丢帧比例、每块解码耗时），把「唤醒忽然变迟钝」
变成一条会红的断言。这两条是客户端唤醒的全部意义所在，改采集路径时别把它们弄丢。

## 已知边界

- 浏览器麦克风只在 **localhost 或 HTTPS** 下可用。局域网 IP 直连不行。
- 唤醒词只支持中文（模型是拼音建模）。英文唤醒要换 zh-en 模型。
- 说话人区分（A5）、情绪感知（A7）、垫场响应（A8）、情感 TTS（A6）、多语翻译（A10）、
  术语表（A11）的**管理台接口已就位**，运行时逻辑接线中（见上表）。
- 常听是「点开才听」，不是开机常驻；关页面即停。
- 单进程单机。多舞台同时开常听会各自加载一份 KWS（按唤醒词缓存，同词共用）。