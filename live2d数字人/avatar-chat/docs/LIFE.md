# 角色生命感（B 组）实现方案

> 对应 [ROADMAP.md](../ROADMAP.md) 的「B. 角色生命感（P1，桌宠灵魂）」。
> 本文是工程实施方案，尚未落地；建议先做 B1 + B2 的最小组合。
> 版本：2026-11

## 0. 一句话

不是让她「随机乱动」，而是让她在不打扰的前提下，表现出「注意到你、有自己的状态、
过一会儿会做点小事」的生命感。所有主动行为都必须可配置、可静音、可解释。

## 1. 目标与非目标

**目标**

- 无人说话时不像静止海报：有呼吸之外的节拍（张望、换姿势、表情变化、打瞌睡）。
- 有事件时能主动开口：任务完成、久坐提醒、回到电脑前、到点提醒。
- 终端能感知「有人来了 / 人走了」，桌宠能感知「用户在不在电脑前」。
- 长期相处有连续状态：心情、精力、亲近感；重启后不丢。
- 视线有注意力：说话时看人，思考时看旁边，没人时回到待机。

**非目标**

- 不做通用情感大模型，不根据情绪改变事实答案、权限判断或安全策略。
- 不做云端人脸识别、不保存摄像头画面、不上传视频帧。
- 不做无授权自动操作电脑；那是 C 组任务与权限的范畴。
- 不追求拟人到恐怖谷；默认行为要克制，宁可少动，不要多动。

## 2. 现有地基与缺口

| 能力 | 位置 | 可复用什么 | 缺口 |
|---|---|---|---|
| 呼吸 / 眨眼 / 摇摆 / 自动张望 | LivLiv `Player` 的 `idle` | B1 不用从零写待机 | 没有有意义的节拍和运营配置 |
| 指针跟随、`lookAt`、`setAway`、`blink` | `player/src/base.ts`、`renderer/src/stage.js` | B3/B5 的注视和打瞌睡 | 已补齐，两端都有 |
| 动作 / 表情 / 业务词映射 | `server/library.py` | B1 节拍目标直接复用 | 缺待机节拍的数据结构 |
| 模型 idle 动作组识别 | `library.py` 的 `IDLE_GROUP` | 可做长时间待机动作 | 现在只标了列表，没有调度 |
| utterance 队列 / WS / SSE | `server/stage.py`、`server/app.py` | B2 直接走现有播报链路 | 没有主动事件源和低优先级 |
| 每舞台连接数 | `server/app.py` 的 `Hub` | 服务端可判断有没有页面在看 | 没有活动心跳和节流 |
| 动作调试 / 手动注视 | `admin/admin.js` | B1 试播、B5 校准 | 没有「生命感」配置页 |
| 情绪配置 / 声纹 / ASR | `voice.*`、`providers` | B4 输入、B5 说话人线索 | 情绪状态还没有持久化 |

两个必须提前知道的代码事实：

1. LivLiv 的 idle 已经包含呼吸、眨眼、轻微摇摆、左右看和小动作。B1 要做「节拍导演」，
   不要再写一套每帧随机动画，否则会和内置 idle 打架。
2. Cubism 的 `CubismStage` 早已实现 `lookAt` / `setPointerTracking`（驱动
   `ParamAngleX/Y`、`ParamEyeBallX/Y`、`ParamBodyAngleX`），本次只补了 `blink()`、
   `setAway()` 和统一的 `applyLife()` 叠加层，`assets/cubism/*` 已重建。

## 3. 总体架构

分两层，职责不要混：

- **服务端 LifeEngine（权威层）**：时间、任务事件、存在状态、情绪、主动说话节流。
  保证多标签页不会各说各话，重启后状态还在。
- **客户端 LifeDirector（表现层）**：待机节拍、视线、眨眼、打瞌睡、摄像头本地检测。
  负责「看起来自然」，不负责「今天要不要提醒用户喝水」。

```
时间 / 任务完成 / 外部事件 ─┐
存在感知（摄像头 / 传感器） ─┼─► server/life.py ─► 策略闸门 ─► utterance 队列
页面活动心跳（WS）          ─┘        │                         │
                                     ▼                         ▼
                              var/life-state.json          /ws 事件流
                                     │                         │
                                     └──────────────► web/life.js
                                                            │
                                           idle 节拍 / 视线 / 打瞌睡
                                                            ▼
                                                    Player / CubismStage
```

关键原则：

- 服务端只发「该说话了」，不直接操作模型。模型动作仍由页面执行，换渲染器不影响 B2。
- 主动说话永远不抢话，只能进队列尾部，不能打断当前 utterance。
- 待机节拍是本地行为。断网、服务端重启时角色仍应有呼吸和眨眼。
- 所有主动行为有全局开关。关闭 `life` 后，系统表现和现在完全一样。

## 4. 配置模型

配置放在舞台记录的 `life` 子树，和现有 `voice` 同级。`store.stage()` 需要像 `voice`
一样做递归默认值合并；`StageIn` 需要加 `life` 字段，并在 `PATCH /admin/api/stages/{id}`
里做同样的深合并。

建议默认值（新舞台）：

```json
{
  "life": {
    "enabled": true,
    "idle": {
      "enabled": true,
      "meanGapMs": 26000,
      "minGapMs": 9000,
      "quietAfterSpeechMs": 6000,
      "awayAfterMs": 300000,
      "beats": [
        {
          "id": "glance-left",
          "kind": "gaze",
          "target": [-0.55, 0.15],
          "weight": 3,
          "holdMs": 1400,
          "minGapMs": 18000,
          "enabled": true
        },
        {
          "id": "small-smile",
          "kind": "expression",
          "target": "smile",
          "weight": 2,
          "holdMs": 2200,
          "minGapMs": 45000,
          "enabled": true
        }
      ]
    },
    "proactive": {
      "enabled": false,
      "quietHours": { "start": "22:30", "end": "08:00" },
      "hourlyCap": 4,
      "minGapMs": 60000,
      "maxWaitMs": 8000,
      "activities": []
    },
    "presence": {
      "enabled": false,
      "source": "off",
      "enterDelayMs": 1200,
      "leaveDelayMs": 30000,
      "dozeAfterMs": 300000,
      "greetAfterMs": 600000,
      "camera": { "deviceId": null, "minConfidence": 0.55 },
      "sensor": { "url": "", "token": "" }
    },
    "attention": {
      "enabled": true,
      "source": "pointer",
      "gain": 0.85,
      "deadZone": 0.08,
      "holdMs": 2200,
      "lookAwayMs": 12000,
      "maxYaw": 0.9
    },
    "mood": {
      "enabled": false,
      "baseline": { "valence": 0.15, "energy": 0.6, "affinity": 0.2 },
      "decayHours": 12
    }
  }
}
```

默认 `proactive.enabled=false`：主动说话要运营打开。默认 `presence.enabled=false`：
摄像头和传感器必须显式授权。`idle` 默认开启，但受 `life.enabled` 和页面可见性约束。

## 5. B1 闲置行为库

### 5.1 节拍类型

统一成 `beats[]`，不要给每种动作写专用字段：

| `kind` | `target` | 执行方式 | 用途 |
|---|---|---|---|
| `gaze` | `[x, y]`，各 -1..1 | `player.lookAt(x, y)`，到时释放 | 张望、看窗外、看用户 |
| `expression` | 业务词或模型表情 id | `setExpression(id)`，到时恢复 | 微笑、害羞、困倦 |
| `motion` | 模型动作 id 或业务词 | `act(id)` | 伸懒腰、换姿势、打哈欠 |
| `blink` | 无 | `player.blink()` | 轻量节拍，不占动作层 |
| `away` | `true/false` | `player.setAway()` | 长时间无人打瞌睡 / 有人回来醒 |

每个节拍要有能力检查：模型没有该表情或动作时，管理台标黄，运行时跳过而不是报错。
`idle` 动作组可作为特殊 `motion` 优先播放，避免把 TapBody 当待机。

### 5.2 运行算法

`web/life.js` 的 `IdleDirector` 负责，不塞进 `app.js` 的渲染循环：

1. 维护 `lastActivityAt`：按键、点击、发消息、麦克风活动、页面可见性恢复都刷新。
2. 每 1 秒 tick 一次，状态为 `awake | idle | dozing`。
3. 只有满足以下条件才允许节拍：页面可见；没有 utterance 在播；没有显式动作在播；
   距上次说话 / 操作超过 `quietAfterSpeechMs`；距该节拍上次触发超过 `minGapMs`。
4. 用指数分布安排下一次节拍，避免机械间隔：

   ```text
   gap = clamp(-ln(U) * meanGapMs, minGapMs, meanGapMs * 4)
   ```

   `U` 是 0..1 均匀随机数。大多数间隔接近平均值，偶尔会有更长的安静期。
5. 从可用节拍里按 `weight` 加权随机；执行后记录 `lastFiredAt`，再排下一次。
6. 超过 `awayAfterMs` 无活动：`setAway(true)` 进入 `dozing`。任何用户活动立即
   `setAway(false)` + `blink()` 回到 `awake`。
7. `prefers-reduced-motion` 下只保留眨眼和必要状态切换，不做位移/动作节拍。

节拍执行期间不要强行打断：`motion` 有播放时长，`expression` 有 hold 时间。
到时间后恢复 neutral / 默认视线。如果用户在这期间说话，立即取消恢复计时并回到对话状态。

### 5.3 管理台

新增「生命感」页，放在「角色」分组下，不和已经很长的新建舞台弹窗混在一起。
页面分 5 个 tab：`待机 / 主动 / 存在 / 情绪 / 视线`。B1 先做「待机」：

- 开关：启用待机行为。
- 节奏：平均间隔、最短间隔、说话后安静时间、多久后打瞌睡。
- 节拍表：类型、目标（下拉框来自当前舞台模型的动作/表情）、权重、最短间隔、启用。
- 「使用推荐配置」：按模型能力生成安全默认值（gaze + 轻表情；没有动作时不生成 motion）。
- 「试跑 30 秒 / 2 分钟」：用同一个 `Player` 预览，显示当前状态和下一次节拍倒计时。
- 无效目标标黄，并给「去动作调试里映射」的链接。

### 5.4 验收

- 5 分钟无交互，至少出现 3 次不同节拍，且没有一次在说话中触发。
- 说话 / 播报时节拍完全停止；结束后至少安静 `quietAfterSpeechMs` 再恢复。
- 切换模型后，不存在的表情/动作不会导致控制台报错。
- `prefers-reduced-motion` 下无位移类节拍。
- 关闭 `life.idle.enabled` 后，行为和当前版本一致。

## 6. B2 主动交互

### 6.1 事件源

先做模板化、低风险的事件，不急着接 LLM：

| 事件 | 触发 | 默认行为 | 依赖 |
|---|---|---|---|
| `presence.enter` | 人回到电脑前/门店 | 可选问候；离开超过 `greetAfterMs` 才说话 | B3 |
| `presence.leave` | 人离开 | 不播报，只进入待机/打瞌睡 | B3 |
| `task.completed` | C3 任务中心完成 | 「{title} 已经完成啦」+ 表情/点头 | C3 |
| `task.failed` | C3 任务失败 | 「{title} 卡住了，我停在 {step}」 | C3 |
| `idle.nudge` | 30–45 分钟无对话 | 久坐/喝水提醒，最多每小时一次 | B1 |
| `clock.reminder` | 固定时刻 | 每日提醒、会议前提醒 | 无 |
| `custom` | 外部 API | 业务自定义事件 | 无 |

### 6.2 策略闸门

任何主动事件都必须经过 `LifePolicy`：

1. 舞台没有在线页面 → 丢弃。
2. 正在说话或队列非空 → 等待最多 `maxWaitMs`；仍忙则丢弃，绝不插队。
3. 用户最近 15 秒有活动 → 抑制 `idle.nudge` / `clock.reminder`，避免刚打完字就被提醒喝水。
4. 勿扰时段（`quietHours`）→ 默认完全静音；F3 落地后可改为只弹文字。
5. 单条规则冷却 + 全局每小时上限（默认 4 次）→ 丢弃并记录原因。
6. 同一事件去重：同一 `eventId` 只处理一次；服务端单实例保证多标签页只播一次。
7. 语气检查：主动句最多一句、不超过 40 字、不使用命令式。

策略闸门要返回「为什么没播」的原因，管理台事件流里能看到 `suppressed: quiet_hours`
之类的记录，方便运营调参，而不是猜。

### 6.3 服务端实现

新增 `server/life.py`：

```python
class LifeEngine:
    def start(self) -> None: ...          # 应用启动时拉起 5s tick
    def stop(self) -> None: ...
    def notify(self, stage_id: str, event: str, payload: dict) -> None: ...
    def state(self, stage_id: str) -> dict: ...
    def reset(self, stage_id: str) -> None: ...
```

- 一个进程只跑一个 tick，不按舞台起线程。
- tick 只处理「有时钟事件且该舞台有在线页面」的舞台；没有页面时只更新状态，不播报。
- 状态写 `var/life-state.json`，用 `tmp + os.replace` 原子写（复用 `store._write` 的做法）。
- 状态至少包含：`lastActivityAt`、`lastSpokenAt`、`lastFired`（按规则 id）、
  `lastPresence`、`mood`、`revision`。
- `notify()` 是 C3 的接入点，不依赖 HTTP；C3 完成后直接调用。
- 额外提供 `POST /admin/api/life/test`，只做「渲染文本 + 策略检查」，可选择 `dryRun`
  不真正入队，供管理台预览。

页面活动心跳：

- `/ws` 新增客户端消息 `{"type":"activity","kind":"pointer|keyboard|voice|visible|hidden"}`。
- 客户端最多每 15 秒发一次，`visibilitychange` 立即发；不要在每个 mousemove 上发。
- 服务端在 `Hub` 旁维护 `lastActivity`，只用于策略判断，不高频落盘。

### 6.4 文本与语音

- 第一版只用模板：`{title}`、`{step}` 等占位符；模板可预合成，延迟接近 0。
- 需要变化时再用 LLM，走独立的「主动一句」prompt，限制 40 字、最多 1 句、不调用工具。
- TTS 缓存按 `sha1(text + voiceId + rate + emotion)` 存到 `var/audio/cache/`；
  模板保存时预热，测试按钮复用缓存。
- 主动 utterance 的 `source="life"`，页面上用更轻的气泡样式区分，不要伪装成用户提问的回复。

### 6.5 验收

- 一个 `task.completed` 事件只产生一条播报；开三个标签页也只播一次。
- 她正在说话时事件到达：等她说完再播，或按 `maxWaitMs` 丢弃，不打断。
- 勿扰时段、冷却、全局上限都生效，且管理台能看到被抑制的原因。
- 用户刚输入文字后 15 秒内，不触发久坐提醒。
- 关闭 `proactive.enabled` 后没有任何主动播报。

## 7. B3 存在感知

### 7.1 PresenceSource

不要把摄像头写死在页面里。定义统一事件：

```text
presence.enter  { source, x?, confidence? }
presence.leave  { source }
presence.update { x?, confidence? }   // 可选，低频
```

三种实现：

| source | 形态 | 实现 | 隐私 |
|---|---|---|---|
| `camera` | 终端 / 桌宠可选 | 浏览器本地人脸检测，只输出有人/无人与粗略 x | 帧不出机，不录制，不传服务端 |
| `sensor` | 终端 | 本地毫米波/PIR 网桥 POST/WS 到舞台服务 | 只传存在布尔和距离，不传图像 |
| `system` | 桌宠 | Tauri/Electron 读取系统 idle time、锁屏、前台窗口 | 不需要摄像头 |

摄像头优先选可商用的本地检测模型（如 MediaPipe Face Detection / BlazeFace 一类），
落地前按项目惯例核对模型许可；不引入需要上传人脸的云 API。

### 7.2 状态机与动作

```text
unknown ──检测到人 1.2s──► present ──持续交互 8s──► engaged
   ▲                         │                         │
   └──── 30s 无人 ───────────┴─────────────────────────┘
                              │
                        5 分钟无人
                              ▼
                           dozing
```

- `present`：唤醒 `setAway(false)`，可选问候；视线转向人。
- `engaged`：有人说话/操作，保持清醒，暂停主动久坐提醒。
- `dozing`：`setAway(true)`；停止待机动作节拍，降低渲染频率（F2 再做）。
- 回来后先 `blink()` + 抬头，再决定要不要说话；不要一检测到人就大声欢迎。
- 问候只在离开超过 `greetAfterMs` 时触发，且受 B2 策略闸门约束。

### 7.3 隐私与降级

- 摄像头默认关闭，开启时页面显示持续可见的「摄像头检测中」指示。
- 只处理 `present` 和粗略坐标；不保存截图、不写视频文件、不发服务端图像。
- 页面隐藏 / 切后台立即停止摄像头轨道；关闭开关立即 `track.stop()`。
- 权限被拒绝、设备被占用、HTTPS 不满足时：显示明确提示，回退到 `off`，舞台仍可用。
- 终端传感器需要 token；没有 token 的请求一律拒绝。

### 7.4 验收

- 人进入 1.5 秒内从 dozing 醒来；离开 30 秒后 present=false，5 分钟后 dozing。
- 关闭开关后摄像头指示灯熄灭，无视频轨道残留。
- 摄像头权限拒绝时无控制台异常，角色仍能对话。
- 多个标签页同时开摄像头时，只有一个页面负责检测，或明确提示「另一个页面正在使用」。

## 8. B4 情绪状态持久化

### 8.1 状态模型

第一版只用三个连续值：

```json
{
  "valence": 0.15,
  "energy": 0.6,
  "affinity": 0.2,
  "updatedAt": 1760000000
}
```

- `valence`：心情好坏，-1..1，影响表情和语气。
- `energy`：精力，0..1，低时更容易打哈欠/放慢节拍，高时更活泼。
- `affinity`：亲近感，0..1，变化很慢、正向为主，不把单次负面情绪当惩罚；影响主动交互的称呼和频率，不影响权限。

### 8.2 更新与衰减

| 输入 | valence | energy | affinity |
|---|---|---|---|
| 用户表达开心（A7） | +0.04 | +0.01 | +0.003 |
| 用户表达难过 | -0.01 | -0.02 | +0.005（陪伴） |
| 用户生气/指责 | -0.05 | -0.02 | -0.001 |
| 完成任务 | +0.03 | -0.01 | +0.002 |
| 任务失败 | -0.02 | -0.02 | 0 |
| 长时间无交互 | 向 baseline 衰减 | 向 baseline 衰减 | 不衰减或极慢 |

衰减用指数：`next = baseline + (current - baseline) * exp(-dt / decayHours)`。
每次对话最多更新一次，不要按每个 token 更新；写入节流到 30 秒或回合结束时。

### 8.3 使用方式

- LLM system prompt 加一行短状态，例如「你现在心情不错，精力一般；保持自然，不要提数值」。
- 默认表情：高 valence 偏 smile，低 energy 偏 neutral / 困倦（有对应表情时）。
- B1 节拍权重：低 energy 提高 gaze/blink、降低 motion/hop；高 valence 提高 smile。
- A6 情感 TTS 就绪后，按 valence/energy 映射 emotion；Edge TTS 不支持时只影响文本和动作。
- 硬约束：情绪不能改变事实、知识库引用、权限判断和安全拒绝；它只是一层表达。

### 8.4 管理台

「生命感 → 情绪」：

- 当前状态仪表（心情 / 精力 / 亲近感），显示最后更新时间。
- 「重置为基线」按钮。
- 「模拟一次情绪事件」用于预览 prompt/表情，不写入长期状态（或明确标注测试）。
- 数据位置和隐私说明：`var/life-state.json`，只在本地；D1 的「她记得我什么」以后接管展示。

### 8.5 验收

- 重启服务后心情/精力恢复；24 小时后自然衰减到接近基线。
- 重置按钮立即生效，且不删除对话历史。
- 情绪变化不改变事实回答的正确性；同一问题在不同 mood 下答案事实一致。
- 关闭 `mood.enabled` 后不写状态、不注入 prompt。

## 9. B5 视线注意

### 9.1 注意力优先级

从高到低：

1. 正在说话 / 正在回复：看向用户（桌宠看屏幕中心或摄像头）。
2. 存在感知到的人：看向最近/最大的脸；多人时优先说话人（A5）或主人（声纹）。
3. 鼠标指针：没有摄像头时的默认跟随。
4. 待机漫游：低频看旁边、看下、看回镜头。
5. 打瞌睡：闭眼低头，停止注视。

### 9.2 目标选择

- 摄像头给多个脸框时，评分 = 面积 × 中心权重 × 持续时间；避免在两张脸之间来回跳。
- 目标保持至少 `holdMs`（默认 2.2 秒），除非新目标明显更大/更近。
- 说话时如果 A5 能判断主人在说话，优先主人；否则用当前最大脸。
- 没有摄像头时退回指针；指针离开画布后回到正面。

### 9.3 自然感

- 死区：目标变化小于 `deadZone` 不移动，避免微抖。
- 平滑：视线用缓动，不要每帧直接赋值。
- 每 `lookAwayMs` 允许一次短暂移开（看旁边/低头），再回来看人；不要持续死盯。
- 说话结束后 1–2 秒再恢复指针跟随，避免刚说完就扭头。
- `prefers-reduced-motion` 下减少扫视，只做平滑转向。

### 9.4 渲染器补齐（已完成）

`lookAt` / `setPointerTracking` 原本就在 `renderer/src/stage.js` 里，本次补的是待机表现：

- 新增 `blink()`：一次 70ms 闭合 / 60ms 保持 / 110ms 张开的眨眼，可重复触发。
- 新增 `setAway(on)`：打瞌睡时把眼睛开合与头部角度做缓动叠加，不碰 motion manager。
- 新增 `applyLife()`：统一在 `beforeModelUpdate` 里叠加眨眼与 away 偏移，写在引擎自带
  眨眼驱动之后，保证画出来的值就是最终值。
- `assets/cubism/cubism.js` / `cubism2.js` 已重建，动作调试的「手动注视」在 Cubism 上有效。

仍可继续做的（可选）：用 Haru 和至少一个 LivLiv 模型做对照，把增益、死区、最大角度分开配置。

### 9.5 验收

- LivLiv 与 Cubism 都能在说话时看向用户；不再出现「Cubism 手动注视没反应」。
- 鼠标在画布外时回到正面；多人时 5 秒内不来回切换超过 2 次。
- 关闭 `attention.enabled` 后回到现有鼠标跟随行为。
- 低端机/后台标签页不产生明显额外 CPU（检测频率 ≤ 10fps，渲染层不加新每帧循环）。

## 10. 管理台信息架构

当前左侧导航已从 11 个平铺项改成「舞台 + 4 个分组」，共 12 个页面：

| 分组 | 页面 |
|---|---|
| （固定） | 舞台 |
| 角色 | 模型库、动作调试、参数调试（后续加「生命感」） |
| 对话 | 知识库、互动规则、术语表 |
| 接入 | 供应商、音色、声纹 |
| 工具 | 调试台 |

实现约定：

- 组头是 10px 等宽丝印标签，不是第二个按钮；带条数、展开箭头和当前页高亮。
- 首次访问全部折叠；之后记住每个组的展开/收起状态（`localStorage`）。
- 切换到组内页面时自动展开该组；移动端（≤900px）自动摊平成横向导航。
- 「生命感」不塞进「舞台」编辑弹窗，单独一页 + 5 个 tab，避免舞台表单继续膨胀。

## 11. 文件与接口清单

| 文件 / 接口 | 改动 |
|---|---|
| `server/store.py` | `DEFAULT_STAGE["life"]`；`stage()` 对 `life` 做递归默认值合并 |
| `server/app.py` | `StageIn.life`；PATCH 深合并；`/api/config` 下发 `life`；`/ws` 接收 `activity`；`/admin/api/life*` |
| `server/life.py` | 新增：LifeEngine、策略闸门、时钟/事件、状态持久化 |
| `server/life.py` | 存在状态机与传感器网桥入口（摄像头检测留在浏览器，只上报布尔值） |
| `web/life.js` | 新增：IdleDirector、AttentionController、PresenceReporter、心跳节流 |
| `web/app.js` | 启动 `life`；把 utterance/说话/用户活动接入 director；处理主动事件 |
| `admin/admin.js` | 新增 `life` 视图与 5 个 tab；模型目标下拉；测试/试跑 |
| `admin/index.html` | 导航分组（已做）；新增 `view-life` 容器 |
| `renderer/` | Cubism 新增 `blink` / `setAway` / `applyLife`（`lookAt`、`setPointerTracking` 原有） |
| `docs/LIFE.md` | 本文 |

建议接口：

```text
GET   /admin/api/life?stage=default        # 配置 + 当前状态 + 最近事件
PATCH /admin/api/life?stage=default        # 只更新 life 子树
POST  /admin/api/life/test                 # dryRun 预览主动话术/策略
POST  /admin/api/life/reset                # 重置 mood / 冷却（需确认）
POST  /admin/api/life/events               # 外部事件入口
POST  /v1/stage/{id}/life/events           # 业务侧事件入口（带 token 时）
```

## 12. 里程碑与工作量

按「一个人、熟悉现有代码」估算，含自测，不含硬件采购和真机联调：

| 阶段 | 内容 | 工作量 | 依赖 |
|---|---|---|---|
| M0 | `life` 配置 schema + 管理台「生命感」壳 + 预览入口 | 0.5–1 天 | 无 |
| M1 | B1 IdleDirector + 节拍编辑器 + 模型能力检查 | 1–1.5 天 | M0 |
| M2 | B2 活动心跳 + LifeEngine + 模板/冷却/勿扰 + 测试事件 | 1.5–2.5 天 | M1、C3 事件接口（可先用假事件） |
| M3 | B3 摄像头本地存在检测 + 打瞌睡/唤醒 + 传感器适配 | 1–2 天 | M2 |
| M4 | B4 mood 状态 + prompt/表情/节拍权重 + 持久化 | 0.5–1 天 | M2 |
| M5 | B5 Cubism 注视补齐 + 目标选择 + 管理台校准 | 1.5–2 天 | M0、B3/A5 可选 |

总计约 **6–9 人天**。P1 的最小可用组合是 **M0 + M1 + M2**（B1 + 模板主动交互），
约 3–4 天；B3/B5 的摄像头/多脸部分可以按真机情况拆开。

建议拆 PR：

1. `life` 配置 + 管理台壳（不改变线上行为）。
2. IdleDirector + 待机节拍编辑器。
3. 活动心跳 + LifeEngine + 一条 `task.completed` 模板。
4. 存在感知（先摄像头，后传感器）。
5. mood + prompt/行为接线。
6. Cubism 注意力 + 多脸目标选择。

## 13. 测试与验收

**单元 / 集成**

- `LifePolicy`：勿扰、冷却、全局上限、忙时丢弃、用户刚活动时抑制。
- `IdleDirector`：节拍过滤、指数间隔范围、说话时暂停、reduced-motion。
- mood：增减、clamp、指数衰减、重启恢复、reset。
- presence：enter/leave 去抖、超时、权限失败降级。
- 多标签页：只有服务端一个引擎；一次事件只产生一个 utterance。

**浏览器手测**

1. 打开舞台，静置 5 分钟：有节拍、无报错、说话时不打断。
2. 开两个标签页，触发测试事件：只播一次。
3. 进入勿扰时段：主动事件被抑制，管理台能看到原因。
4. 摄像头允许/拒绝/切后台：状态正确，轨道能停。
5. 说话时移动鼠标/离开画面：视线优先级正确，不抽搐。
6. LivLiv 与 Cubism 各跑一遍；动作调试里的手动注视都要有效。
7. 关闭 `life.enabled`：所有页面和当前版本行为一致。

## 14. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| 太吵、像骚扰 | 频繁主动说话 | 默认关闭主动；全局每小时上限；勿扰时段；用户刚活动时抑制 |
| 太诡异 | 一直死盯、突然转头、随机抖动 | 死区 + 平滑 + 每 12 秒允许移开 + 说话后延迟恢复 |
| 多标签页重复播报 | 三个页面同时说话 | 服务端 LifeEngine 单实例；事件去重 |
| 摄像头隐私 | 用户不信任 | 默认关闭、本地推理、只传布尔/粗坐标、可见指示灯、随时停轨 |
| 模型能力不一 | 没有表情/动作导致报错 | 能力检查；无效目标标黄；运行时跳过 |
| Cubism / LivLiv 不一致 | 一端会看人、另一端不动 | 两端都已实现 `lookAt` / `blink` / `setAway`；换模型时先跑一遍动作调试核对 |
| 主动话术像客服 | 模板生硬 | 短句 + 人设变量；需要变化时再小模型生成，限制 40 字 |
| 性能 | 低端机发热 | idle tick 1s、检测 ≤10fps、后台暂停、F2 再做降帧 |
| 状态写坏 | 重启后 mood 丢失 | tmp + os.replace 原子写；损坏时回基线并记日志 |

## 15. 建议的第一刀

先做「B1 + 一条主动模板」，不要一上来接摄像头和情绪：

1. 加 `life` schema 和「生命感 → 待机」页；默认只开 gaze + 轻表情节拍。
2. 在 `web/life.js` 做 IdleDirector，接入现有 `Player` 的 `lookAt` / `act` / `setExpression`。
3. 加 `/ws` 活动心跳和 `LifeEngine`，只支持 `task.completed` 与 `idle.nudge` 两个事件。
4. 用假事件在管理台跑通「事件 → 策略 → 播报 → 事件流」，再接 C3。
5. 摄像头存在感知和 mood 作为下一轮；Cubism 的 `blink` / `setAway` 已随本次一起进 `renderer/`，
   多脸目标选择留到后面。

这样第一版就能明显「活起来」，但不会因为主动说话太多或视线失控而变成负担。
