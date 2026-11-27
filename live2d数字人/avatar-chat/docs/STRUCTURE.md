# 项目代码结构

这份文档回答一个问题：**要改某个功能，该打开哪个文件。**

整理前有两个 2000+ 行、3000+ 行的单文件（`server/app.py`、`admin/admin.js`），
改一处得先翻半天。现在按"受众"和"视图"切开，每个文件只做一件事。

## 顶层：三个子项目

```
F:\easy_live2d\
├── live2d数字人\
│   ├── avatar-chat\     本项目主体：数字人舞台 + 管理台 + 训练数据生成
│   ├── wake-trainer\    唤醒词微调服务（独立 Python 包，产物喂给 avatar-chat）
│   └── player\          第三方开源播放器（@livliv-dev/player），只读，不在这里改
├── tools\psd\           PSD 分层/补图脚本（离线一次性工具，不参与运行时）
└── psd_work, psd_inspect, l2d-models-main, *.psd   美术中间产物
```

| 目录 | 是不是本项目代码 | 说明 |
|---|---|---|
| `avatar-chat/` | 是 | 唯一在运行的 Web 服务 |
| `wake-trainer/` | 是 | 独立包，`python -m wake_trainer` 跑，产出模型 |
| `player/` | **不是** | 有自己 git 历史和版本号，`dist/` 被拷进 `avatar-chat/assets/player/` |
| `tools/psd/` | 是（离线） | 处理 PSD 出分层图，手动运行 |

## avatar-chat 的骨架

```
avatar-chat/
├── run.py              启动器（推荐）：自动切 venv、转发 Ctrl+C、管进程树
├── run.ps1             老入口，等价，保留兼容
├── server/             后端
│   ├── app.py          装配：建 app、挂路由、挂静态目录（50 行）
│   ├── runtime.py      进程级共享状态：store / hub / life 引擎 / 合成
│   └── routes/         路由，按受众分
├── admin/              管理台前端
│   ├── admin.js        入口：启动导航、装图标、拉第一份数据（33 行）
│   ├── js/             各视图模块
│   ├── admin.css       全部样式
│   └── index.html      骨架 + 导航结构
├── web/                舞台页（观众看的那个页面）
├── assets/             角色模型、Live2D 运行时、唤醒 WASM
├── renderer/           前端资源构建（Vite，产物进 assets/）
├── tests/              自检脚本
├── tools/              运维脚本（下模型、打包唤醒资源）
├── docs/               本目录
└── var/                运行时数据：config.json、音频缓存、模型、数据集
```

## 后端：三条导入线

拆分后有一条硬规则：**导入方向单向，路由之间不互相引用。**

```
                    ┌─────────────┐
                    │  app.py     │  只做装配
                    └──────┬──────┘
                           │ include_router
        ┌──────────────┬───┴────┬──────────────┐
        ▼              ▼        ▼              ▼
   routes/stage  routes/pages  routes/admin  routes/probe  routes/training
        │             │             │             │             │
        └─────────────┴─────────────┴─────────────┴─────────────┘
                           │ import
                           ▼
                    ┌─────────────┐
                    │ runtime.py  │  store / hub / life / synth
                    └─────────────┘
```

唯一的例外是 `routes/admin.py` 导入 `routes/stage.py` 的 `post_utterance`：
管理台的"调试台"刻意走和业务流程完全相同的路径，重复实现反而会走偏。

### server/ 文件职责

| 文件 | 行数 | 管什么 |
|---|---|---|
| `app.py` | 52 | 建 FastAPI、挂五个路由、挂 `/assets` `/admin` `/` |
| `runtime.py` | 538 | 全局单例：`store`、`hub`、`life_engine`、`speech_pool`、合成与记忆 |
| `routes/stage.py` | 212 | `/v1/stage/{id}/...`：发言、取消、打断、SSE 事件 |
| `routes/pages.py` | 528 | `/api/config`、`/ws`、`/ws/voice`、一轮对话的状态机 |
| `routes/admin.py` | 814 | `/admin/api/...`：模型/舞台/音色/供应商/知识/规则/术语/声纹/生命感 |
| `routes/probe.py` | 200 | `/admin/api/providers/{id}/synth\|transcribe\|chat`：三个测试台，参数按厂商声明夹取 |
| `routes/training.py` | 246 | `/admin/api/dataset/...`：训练语料生成任务 |

### 业务能力模块（与路由分离）

| 文件 | 行数 | 管什么 |
|---|---|---|
| `store.py` | 360 | `var/config.json` 的读写与校验 |
| `stage.py` | 263 | 单个舞台的队列、播放状态、订阅 |
| `voice.py` | 442 | 语音会话：唤醒 → VAD → ASR → 打断 |
| `wake.py` / `vad.py` | 260 / 183 | 本地唤醒词、静音检测（sherpa-onnx） |
| `brain.py` | 234 | 回复生成：本地规则 / 大模型流式 |
| `life.py` | 689 | B 组生命感：待机节拍、主动说话、情绪、注意 |
| `dataset.py` | 977 | 训练语料：规划、近音词、增强、质检、打包 |
| `library.py` | 381 | 扫描角色目录，读出模型能力（动作/表情/口型） |
| `knowledge.py` | 223 | 知识库切块与检索 |
| `rules.py` | 88 | 关键词规则引擎 |
| `text.py` | 138 | `[smile]` 标签解析与断句 |
| `tts.py` / `audio.py` | 367 / 131 | 合成结果缓存与音频处理 |
| `speaker.py` | 26 | 声纹可用性探针 |
| `wake_probe.py` | 227 | 唤醒自检通道（音频进、解码细节出） |
| `providers/` | ~1400 | 每家供应商一个文件：百炼、火山、MiniMax、Edge、SAPI、OpenAI |

`providers/base.py` 的 `TestSchema` / `Param` 声明「这家能调什么」，
`providers/__init__.py` 的 `native_variation()` 决定「谁来施加」——
厂商原生支持的进请求，剩下的交给数据集的 ffmpeg，避免同一条音频被变速两次。
详见 [PROVIDERS.md](PROVIDERS.md)。

## 前端：一个视图一个模块

```
admin/
├── admin.js            入口（33 行）
├── index.html          骨架 + 导航（rail）结构
├── admin.css           全部样式
└── js/
    ├── state.js        共享状态 + setter
    ├── core.js         $ / el / api / toast / 图标 / decorate
    ├── background.js   背景层：渐变 / 图片 / 视频 + 模糊、压暗（localStorage + IndexedDB）
    ├── labels.js       所有中文词表、导航分组
    ├── modal.js        唯一的弹窗 + 表单控件
    ├── lookups.js      id → 记录
    ├── nav.js          导航折叠（localStorage）
    ├── views.js        setView / render / renderTopbar / refresh
    ├── stages.js       舞台
    ├── models.js       模型库
    ├── providers.js    供应商共用件：卡片 / 表单 / 增删改
    ├── provider-test.js 测试台：控件由 vendor.test 下发
    ├── asr.js          语音识别子页
    ├── tts.js          语音合成子页（含音色）
    ├── llm.js          大模型子页
    ├── voices.js       音色（被 tts.js 嵌入）
    ├── knowledge.js    知识库
    ├── rules.js        互动规则
    ├── glossary.js     术语表
    ├── speakers.js     声纹
    ├── motionlab.js    动作调试
    ├── paramlab.js     参数调试
    ├── console.js      调试台
    ├── life.js         生命感
    └── dataset.js      训练数据
```

### 背景层（`background.js`）

管理台整屏的背景是一个独立图层，所有面板都浮在它上面。所以「换背景」只换
这一层画什么，不动任何面板：

| 类型 | 数据来源 | 存在哪 |
|---|---|---|
| 渐变 | 四组内置暖色预设 | `localStorage`（几十字节） |
| 图片 | 本地文件或外链 URL | 文件进 IndexedDB，URL 进 `localStorage` |
| 视频 | 本地文件或外链 URL（静音循环） | 同上 |

模糊与压暗写成 `--bg-blur` / `--bg-dim-alpha` 两个 CSS 变量，只作用在
`.bg-layer` 上——面板保持清晰，照片退成环境光，这是玻璃面板可读的前提。
选中的媒体打不开时（地址失效、清过站点数据）自动退回渐变，不会留白屏。

`localStorage` 键：`avatar-admin.background`；文件库：
IndexedDB `avatar-admin-media` / `files`。两者都是**每台浏览器各存各的**，
不进 `var/config.json`，也不影响舞台页。

抽屉在 ≥900px 时从右侧滑入，<900px 时改成从底部升起——导航轨已经变成顶部
横条，右侧抽屉会正好盖住打开它的按钮。`B` 键与右上角图标按钮走同一个
`toggleDrawer()`，两边同步 `aria-expanded`。

`decorate()` 还会把每个原生 `input[type=file]` 换成一个「选择文件」按钮 +
文件名读数（input 本身只做视觉隐藏）。上传逻辑照旧读 `input.files`，所以
新增上传表单不需要为样式写任何额外代码。

### 两条约定

**状态只从 `state.js` 读写。** 值用 `export let` 导出（模块间是实时绑定，
读到的一定是最新值），赋值必须走 setter：

```js
import { data, setData } from './state.js'
console.log(data.openPages)      // 读：直接用
setData(await api('/admin/api/overview'))   // 写：必须用 setter
```

原因很实际：ESM 的导入绑定是只读的，`data = ...` 会直接抛
`TypeError`。集中到 setter 也让"谁改了这个值"一句 grep 就能查。

**`views.js` 和各视图互相导入。** 这是刻意的：`views.js` 要调度所有
`renderXxx()`，各视图要调 `setView()`。函数声明会被提升，双方只在启动之后
互相调用，模块求值阶段不会碰对方，所以循环是安全的。

### 加一个新视图要动几个地方

1. `admin/js/<name>.js` — 写 `render<Name>()`，末尾 `export`
2. `admin/js/labels.js` — 加 `TITLES` 条目、`NAV_GROUPS` 分组
3. `admin/js/core.js` — `ICON_PATHS` 加图标
4. `admin/js/views.js` — import 进来，在 `render()` 里加一行分支
5. `admin/index.html` — 加 `<section id="view-<name>" class="view hidden">` 和导航按钮

## 舞台页（web/）

观众看到的页面，和管理台完全独立。

| 文件 | 管什么 |
|---|---|
| `app.js` | 主流程：连 `/ws`、播放队列、口型、字幕 |
| `life.js` | 生命感的前端部分：待机动作、视线、情绪表现 |
| `mic.js` | 麦克风采集、AudioWorklet 推 PCM |
| `wake-local.js` | 浏览器本地唤醒（WASM），命中后才上传音频 |
| `pcm-worklet.js` | 采集线程 |
| `wake-test.html/js` | 唤醒自检页 |

## 数据与配置

```
var/
├── config.json         全部配置（供应商、舞台、音色、规则…）
├── life-state.json     生命感的持久状态（情绪、上次活动）
├── audio/              合成缓存（按内容哈希命名，可安全删除）
├── models/             本地唤醒/VAD 模型（脚本下载，不入库）
└── datasets/<job>/     训练语料任务产物 + <job>.zip
```

`assets/` 里哪些是生成物：

| 路径 | 来源 | 能否重建 |
|---|---|---|
| `assets/cubism/` | `renderer/` 的 Vite 构建 | 能，`npm run build` |
| `assets/wake/` | `renderer/build-wake.mjs` + `tools/pack_wake_wasm.py` | 能 |
| `assets/player/` | `player/dist/` 拷贝 | 能，从 player 项目构建 |
| `assets/characters/` | 美术资源 | 不能，需保留 |
| `assets/core/` | Live2D 官方运行时 | 不能，需保留 |

## 测试怎么跑

```powershell
cd F:\easy_live2d\live2d数字人\avatar-chat

# 不需要服务
.\.venv\Scripts\python.exe tests\dataset_pipeline.py    # 训练语料管线
.\.venv\Scripts\python.exe tests\life_policy.py         # 生命感策略

# 需要先起服务
python run.py --port 8012 --no-browser
.\.venv\Scripts\python.exe -X utf8 tests\admin_iface.py 8012   # 管理台接口
.\.venv\Scripts\python.exe -X utf8 tests\admin_browser.py 8012 # 管理台每个视图能渲染

# 需要真浏览器 + 假麦克风
.\.venv\Scripts\python.exe -X utf8 tests\voice_browser.py
```

`admin_browser.py` 是这次拆分时加的：它逐个点开 13 个视图，任何
`pageerror` 或 `console.error` 都算失败，还会打印每个视图渲染出的节点数。
前端模块化改坏了东西，这个测试会立刻红。

## 这次整理改了什么

| 项目 | 之前 | 之后 |
|---|---|---|
| `server/app.py` | 2202 行，120+ 路由 | 50 行装配 + 4 个路由模块 |
| `admin/admin.js` | 3687 行，单文件 | 33 行入口 + 19 个模块 |
| `assets/cubism/` | 28 个 js（4 份重复构建） | 16 个（只留被引用的） |
| 根目录 PSD 脚本 | 散在根目录 | `tools/psd/` |
| 前端回归 | 无 | `tests/admin_browser.py` |

行为没有变化：所有接口测试、策略测试、浏览器测试的通过状态和节点数与整理前一致。
