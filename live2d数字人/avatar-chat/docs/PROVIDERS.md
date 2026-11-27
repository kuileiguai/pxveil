# 供应商层（Providers）

识别（ASR）、语音合成（TTS）、大模型（LLM）三类外部服务，全部走同一套
「供应商记录 + 适配器」结构。**换服务商只改管理台里的一张卡片，业务代码、舞台、
渲染层都不动。**

## 1. 数据结构

`var/config.json` 里的 `providers` 是一张表，一个外部服务一条记录：

```json
{
  "providers": {
    "asr-3f2a1c": {
      "id": "asr-3f2a1c",
      "kind": "asr",
      "vendor": "bailian",
      "name": "百炼 · 主账号",
      "baseUrl": "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
      "apiKey": "sk-…",
      "model": "qwen-audio-3.1-asr-flash",
      "options": {},
      "enabled": true
    }
  }
}
```

| 字段 | 作用 |
|---|---|
| `kind` | `asr` / `tts` / `llm`，决定它出现在哪一类下拉里 |
| `vendor` | 用哪个适配器（见下表），其余字段由适配器解释 |
| `name` | 给人看的名字，可以有多条同 vendor 的记录（主账号/备用账号） |
| `baseUrl` / `apiKey` / `model` | 各适配器通用字段 |
| `options` | 适配器专属：热词权重、language_hints、说话人分离等 |
| `enabled` | 停用后 `usable()` 为假，舞台自动跳过 |

引用关系：

```
stage.voiceId ──► voices[id].providerId ──► providers[id] (kind=tts)
stage.asrProviderId ─────────────────────► providers[id] (kind=asr)
stage.llmProviderId ─────────────────────► providers[id] (kind=llm)
```

旧的 `llms` 段和 voice 上的 `engine` 字段在启动时自动迁移（`store._migrate`），
老配置不需要手改。

## 2. 目录

```
server/providers/
  __init__.py      注册表 VENDORS、三类入口 transcribe/synthesize/chat_stream/probe
  base.py          AsrResult / Clip / ProviderError / Unavailable
  asr/             语音识别：一家一个文件
    bailian.py     阿里云百炼 Qwen-Audio-ASR（DashScope 多模态接口）
    openai.py      OpenAI 兼容 /audio/transcriptions（whisper、FunASR 网关、中转）
  tts/             语音合成：一家一个文件
    edge.py        Edge TTS
    sapi.py        Windows SAPI
    bailian.py     阿里云百炼 Qwen-Audio / CosyVoice / Qwen3-TTS / MiniMax（四族，两条端点）
    bailian_voices.py  各模型的内置系统音色表
    volc.py        火山引擎 豆包语音合成
    minimax.py     MiniMax t2a_v2（含 7 种情绪）
  llm/             大模型：一家一个文件
    openai.py      OpenAI 兼容 /chat/completions（流式）
server/audio.py    WAV 解析/封装、webm→wav 转码、格式判定
server/voice.py    /ws/voice 的会话状态机（与传输无关）
```

目录按能力分（`asr` / `tts` / `llm`），文件名只留厂商名。注册表里仍用
`asr_bailian` 这样的别名指代模块，调用方看到的 vendor id 不变。

## 3. 适配器契约

每个适配器模块只需要这些模块级函数，注册表按 `vendor` 找到它：

```python
# ASR
def available(record) -> bool: ...
def transcribe(record, audio: bytes, mime: str|None, *,
               language=None, hotwords=None, context=None, name="") -> AsrResult: ...
def probe(record) -> str: ...          # 测试按钮，失败抛 ProviderError

# TTS
def available(record) -> bool: ...
def voices(record) -> list[dict]: ...  # [{id, name, lang}]
def synth(record, text, *, voice=None, rate=None, emotion=None,
          speed=None, pitch=None, volume=None, language=None) -> Clip | None: ...

# LLM
def available(record) -> bool: ...
def stream(record, messages, *, temperature, max_tokens): ...  # yield 文本增量
def complete(record, messages, *, ...) -> str: ...             # 非流式，测试用
def probe(record) -> str: ...
```

**适配器不许把厂商格式往上漏**：成功统一成 `AsrResult` / `Clip` / 文本，
失败统一抛 `ProviderError`（消息要能直接给运营看，例如「百炼鉴权失败（401）：…」）。

### 能力声明：`test=TestSchema(...)`

测试台长什么样，由厂商自己声明，前端不写任何 `if (vendor === 'xxx')`：

```python
test=TestSchema(
    voices=True,                 # 出音色下拉（去 /voices 拉这家的列表）
    language=True, hotwords=True, context=True,   # ASR：出语种 / 热词 / 上下文
    chat=True,                   # LLM：出流式对话框
    params=[
        Param("speed", "语速", "ratio", 0.5, 2.0, 0.05, 1.0),
        Param("volume", "音量", "ratio", 0.1, 3.0, 0.1, 1.0),
        Param("emotion", "情绪", "enum", 0, 0, 1, 0, "", TTS_EMOTIONS),
    ],
    hint="一句话说明这家能调什么。",
)
```

`unit` 决定控件形态，也决定**谁来施加这个参数**：

| unit | 控件 | 含义 |
|---|---|---|
| `ratio` | 滑块 | 倍率，1.0 为不变 |
| `percent` | 滑块 | 相对偏移百分比（Edge SSML） |
| `percent0to100` | 滑块 | 绝对百分比（SAPI Volume） |
| `volume50` | 滑块 | 0–100 的绝对音量，50 为原音量（百炼 volume） |
| `hz` | 滑块 | 赫兹偏移（Edge pitch） |
| `semitone` | 滑块 | 半音（MiniMax pitch） |
| `sapi` | 滑块 | SAPI 的 -10..10 档位 |
| `enum` | 下拉 | 用 `options: [[value, label], …]` |
| `float` / `int` | 滑块 | LLM 的 temperature / maxTokens |

**没有声明的参数不会出现在界面上**，服务端 `_knobs()` 也会丢弃它，并把数值
夹进 `min..max`。所以「这家不支持音高」不需要在前端写判断——不声明即可。

一张卡片可能装多个模型族（百炼就是四族），各族的参数并不相同。适配器可以多实现
一个 `test_schema(record)`，按记录里的 `model` 返回裁剪后的 `TestSchema`；
`providers.schema_for(record)` 优先用它，没有就退回厂商级 `test`。测试台、
`_knobs()` 和 `native_variation()` 都走这条路径，所以同一张卡片换模型后，
面板与 ffmpeg 分流会一起变。

### 谁来施加变化：`native_variation()`

数据集统一用一套方言：`speed` 倍率、`pitch` 半音、`volume` dB。厂商各说各话，
`providers.native_variation(record, speed=…, pitch=…, volume=…)` 把它拆成两半：

```
native   → 换算成这家接口认的单位，放进合成请求
residual → 这家做不到的，写回 ClipPlan.residual，交给 ffmpeg 补
```

`dataset._enhance_filters` 只处理 `residual`。**没有这一步，火山 / MiniMax 的
片段会被变速两次**（请求里一次、ffmpeg 又一次）。Edge 的音高是 Hz 不是半音，
所以它的 pitch 也走 residual。

### 厂商专属字段

火山要 AppID、MiniMax 要 GroupId，这类字段不属于 `ProviderIn` 的公共列。
管理台把它们平铺成表单字段提交，`_provider_record` 统一收进 `options`，
适配器用 `base.option(record, "appId")` 读——顶层和 `options` 两处都认，
手改配置文件也能用。

## 4. 加一家供应商（以新的 ASR 为例）

1. 在对应能力的目录里新建 `server/providers/asr/foo.py`（合成放 `tts/`，
   大模型放 `llm/`），实现 `available / transcribe / probe`。文件名只用厂商名，
   目录名说明能力。
2. 在 `server/providers/__init__.py` 里加一行导入，再在 `VENDORS` 登记：

   ```python
   from .asr import foo as asr_foo
   ```

   ```python
   "foo": Vendor(
       id="foo", kind="asr", label="Foo 语音识别", module=asr_foo,
       fields=[
           VendorField("baseUrl", "接口地址", required=True, default="https://…"),
           VendorField("apiKey", "API Key", kind="password", required=True),
           VendorField("model", "模型", default="foo-asr-v1"),
       ],
       test=TestSchema(
           language=True, hotwords=True,
           params=[Param("language", "语种", "enum", 0, 0, 1, 0, "", ASR_LANGUAGES)],
       ),
   ),
   ```

3. 重启服务。管理台对应子页（识别 / 合成 / 大模型）会自动出现这个选项：
   配置表单按 `fields` 渲染，测试台按 `test` 渲染，`POST /admin/api/providers`
   自动校验 `required`。

不需要改的：三个子页的视图代码、测试台模块、舞台表单、`/ws/voice`、
`_chat_turn`、任何业务代码。

`fields[].kind` 支持 `text / password / number / select / textarea`；`select`
用 `options: [[value, label], …]`。

## 5. 百炼 ASR 说明（首个落地供应商）

接口：`POST {baseUrl}`，`Authorization: Bearer <key>`，JSON 请求体。要点：

- **音频内联上传**：`input_audio.data` 填 base64 data URI。没有流式上传，
  所以先在端点上按 VAD/按键切段，单段建议 < 55 秒（适配器会拦超长音频）。
- **格式**：`wav / mp3 / opus` 直接收；浏览器 `MediaRecorder` 的 webm 需要
  ffmpeg 转 wav（`server/audio.py` 自动处理，机器没装 ffmpeg 时给出明确报错）。
- **热词**：`parameters.vocabulary = {词: 权重}`，权重 1–5 微调、50 为超级热词
  （最多 50 个）。舞台的「热词」列表会合并进来。
- **上下文增强**：把最近几轮对话作为 `input_text` / `text` 消息放在音频之前，
  最多各 5 条、共 400 字。舞台的 `voice.contextTurns` 控制带几轮。
- **语种**：`parameters.language_hints`，最多 4 个；留空由模型自动判断。
- **流式**：`X-DashScope-SSE: enable` 只对 `qwen-audio-3.0-asr-flash` 且音频 ≥1 分钟
  生效，不适合逐句对话，所以适配器走非流式。
- **说话人分离**：`options.speakerDiarization = true`（仅 3.1），开启后返回
  `output.sentences`，且 `keep_dialect` / `language_hints` 失效。

端点地址三种写法都认，适配器会补全路径：

| 填什么 | 实际请求 |
|---|---|
| 完整 generation URL | 原样使用 |
| `https://dashscope.aliyuncs.com` | 补 `/api/v1/services/aigc/multimodal-generation/generation` |
| `https://dashscope.aliyuncs.com/api/v1` | 补 `/services/aigc/multimodal-generation/generation` |

**不要填 OpenAI 兼容地址** `https://dashscope.aliyuncs.com/compatible-mode/v1` —— 那是
另一套接口，对 ASR 会 404。适配器会把它改写成原生地址，但配置里最好写对。
官方建议迁到业务空间专属域名 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/…`。

测试按钮发一段 0.2 秒静音：能拿到 `ASR_RESPONSE_HAVE_NO_WORDS`（400，表示鉴权通过
但没识别出文字）就算通了，控制台显示「鉴权通过（静音测试没有文本，属正常）」。

## 6. 管理台与接口

管理台「接入」下分三个子页，各自只列本类供应商：

| 子页 | 内容 |
|---|---|
| 语音识别 | 供应商卡片 + 识别台（上传音频、选语种/热词，看转写） |
| 语音合成 | 供应商卡片 + 合成台（文本、音色、这家支持的语速/音量/音高/情绪，直接试听）+ 音色管理 |
| 大模型 | 供应商卡片 + 对话台（流式，直连厂商，不过舞台人设与知识库） |

每张卡片可 **测试 / 编辑 / 删除**（在用中的会被拒绝删除并提示先解绑），
「测试」是冒烟连通性，旁边的「识别台 / 合成台 / 对话台」才是带参数的真实试用。

测试台的控件由 `vendor.test` 下发，所以加一家供应商不需要动前端。

| 接口 | 作用 |
|---|---|
| `GET /admin/api/providers?kind=` | 列表 + 注册表目录 |
| `POST /admin/api/providers` | 新建（按 `kind`+`vendor` 校验） |
| `PATCH /admin/api/providers/{id}` | 编辑（`apiKey` 留空表示不修改） |
| `DELETE /admin/api/providers/{id}` | 删除（被舞台/音色引用时 409） |
| `POST /admin/api/providers/{id}/test` | 冒烟测试 |
| `GET /admin/api/providers/{id}/voices` | TTS 供应商的音色列表 |
| `POST /admin/api/providers/{id}/synth` | 合成台：`{text, voice, params}` → 音频 URL + 时长 |
| `POST /admin/api/providers/{id}/transcribe?language=&hotwords=&context=` | 识别台：multipart 传 `file`，其余走 query |
| `POST /admin/api/providers/{id}/chat` | 对话台：`{messages, system, params}` → SSE 流 |
| `POST /admin/api/asr/transcribe?stage=` | 按舞台绑定识别（调试台用） |

三个测试接口都在 `server/routes/probe.py`：只认厂商声明过的参数，越界自动夹取，
类型不符返回 422，厂商报错原样透传成 502。

## 7. 语音输入链路

```
页面按住麦克风 ──MediaRecorder──► /ws/voice (binary)
                                     │
                          server/voice.VoiceSession
                                     ├─ start / append / commit
                                     ├─ providers.transcribe(...)   ← 供应商层
                                     └─ 文本 → _start_turn() → 现有对话与 TTS
```

- 浏览器负责端点检测（松手即一段），服务端暂无 VAD/唤醒词——这是刻意的第一步，
  先把「说话→识别→回答」跑通。
- `barge_in`：她说话时按麦克风，先 `clear()` 队列并取消正在生成的回合，
  再提交新语音。
- 识别结果作为 `voice:heard` 事件回推，页面以用户气泡显示，随后正常进入
  `turn_start → reply → utterance` 流程。

### 已知约束

- `getUserMedia` 只在 **localhost 或 HTTPS** 下可用。局域网 IP 直连（如
  `http://192.168.x.x:8000`）麦克风会被浏览器禁用。
- 舞台页的 `voice.enabled` 打开且 `asrProviderId` 指向可用供应商时，
  `/api/config` 才会下发 `voiceInput.enabled=true`，麦克风按钮才出现。
