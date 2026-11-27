# wake-trainer

把「唤醒词 + 录音」微调成一份 sherpa-onnx KWS 模型，直接替换进
`avatar-chat`（服务端 Python 和浏览器 WASM 共用同一份权重）。

在 icefall 官方 KWS 结果里，同一个 3.3M 基座模型在真实产品场景下召回
56.8%，**用目标唤醒词微调后 95.9%**，误唤醒 0.3 → 0.04 次/小时；只用目标词
微调时召回 97.7%。这个服务就是把那条路径自动化。

## 输入是什么

一个唤醒词，一个压缩包：

```
wake.zip
├── positives/          # 必需：念唤醒词的录音（wav/flac/mp3/m4a 都行）
│   ├── zhang_01.wav
│   └── li_02.m4a
├── negatives/          # 可选：容易误唤醒的日常语音
├── noise/              # 可选：环境噪声 / 音乐 / 电视
├── rir/                # 可选：房间冲激响应，有就做混响
└── metadata.csv        # 可选：file,speaker,text
```

- 顶层散放的音频全部当正样本。
- `speaker` 取 `metadata.csv`，没有就取文件名第一个 `_`/`-` 前的部分。
- **负样本不用录**：不给也会用近音词 + 日常句 + TTS 自动生成；给了就优先用你的。

> 正样本必须来自**多人**。只有一个人念一百遍，服务会在数据体检里判为
> `weak`，并且报告会明确写：dev 分数不可信、换人大概率唤不醒。TTS 补充能
> 拓宽声学分布，但替代不了真实用户的音色、麦克风和房间。

## 速查

```bash
pip install -e .                       # 核心依赖
python -m wake_trainer doctor          # 检查 ffmpeg / 模型依赖

# 只做数据 + 评测（不需要 GPU，几分钟）：看现有基座模型在你的录音上能唤醒多少
python -m wake_trainer run --text 你好小哈 --zip wake.zip \
    --skip-train --base-model ../avatar-chat/var/models/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01

# 完整训练（需要下面"训练依赖"）
python -m wake_trainer run --text 你好小哈 --zip wake.zip --epochs 10

# 查看
python -m wake_trainer status work/<job>
python -m wake_trainer report work/<job>
python -m wake_trainer artifacts work/<job> -o model.zip
```

## 依赖

**核心**（数据、评测、打包；Windows/macOS/Ubuntu 都行）

```
python >= 3.10
ffmpeg / ffprobe（PATH 上；评测和增强都要）
numpy sherpa-onnx pypinyin edge-tts
onnx onnxruntime                      # 打包时的 int8 量化
fastapi uvicorn python-multipart      # 只有 serve 需要
```

**训练 + 导出**（Ubuntu + NVIDIA）

```
torch（按 CUDA 版本选 index-url）
k2（必须用官方 wheel 源，见 requirements-train.txt）
lhotse sentencepiece
icefall（git clone，服务会自动拉，也可以用 --icefall-dir 指定）
```

`requirements-train.txt` 里有逐条命令；也可以直接用 `Dockerfile`：

```bash
docker build -t wake-trainer .
docker run --gpus all -p 8090:8090 -v $PWD/work:/app/work wake-trainer
```

基座权重从 GitHub Release 下载（`pkufool/keyword-spotting-models`），**不需要
HuggingFace**，国内机器只要 GitHub 可达即可；不通时用 `--checkpoint` 指定本地
的 `.pt` 或 tar.gz。

## 阶段

| 阶段 | 做什么 | 需要 GPU |
|---|---|---|
| `ingest` | 安全解压、ffmpeg 归一到 16k 单声道 | 否 |
| `assess` | 说话人/条数/削波体检，给出 `ok / supplement / weak` 判词 | 否 |
| `validate` | 去重、时长/音量过滤、**按说话人**切 train/dev | 否 |
| `negatives` | 近音词 + 日常句 TTS 合成负样本 | 否 |
| `augment` | 语速/音高/增益/噪声/混响/Opus 往返 | 否 |
| `manifests` | 生成 icefall 要的 lhotse cuts | 否（要 lhotse） |
| `train` | icefall 微调 | 是 |
| `export` | 导出 ONNX | 是（要 torch） |
| `evaluate` | score × threshold 扫描，算召回与误唤醒/小时 | 否 |
| `package` | 生成模型目录 + keywords，可 `--install` | 否 |

每段产物落盘、可单独重跑：

```bash
python -m wake_trainer resume work/<job> --stages evaluate --force
```

## 输出

```
work/<job>/package/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01/
├── encoder-epoch-10-avg-2-chunk-16-left-64.int8.onnx
├── decoder-…  joiner-…
├── tokens.txt
├── keywords.generated.txt      # 评测推荐出来的 score / threshold
└── TRAINER.json                # 数据、指标、参数快照
```

装进产品：

```bash
python -m wake_trainer run ... --install ../avatar-chat --install-force
cd ../avatar-chat && python tools/build_wake.py --force   # 重新打包浏览器资源
```

`--install` 会先把旧的模型目录改名成 `.bak-<时间戳>` 再写入，不会静默覆盖。

## 验收标准

报告 `work/<job>/report/report.md` 里看三个数：

- **holdout 召回 ≥ 90%**（dev 是没参与训练的说话人）
- **误唤醒 ≤ 0.5 次/小时**（只用日常语句语音算）
- **近音词触发率**：`妮好小哈`、`你好小虾` 这类刻意的近音词触发多少。它不进
  误唤醒率——真实房间里没人这么说，混进去会把任何还有判别力的模型都算成每小时
  几十次误唤醒——但微调后它应该明显低于基座模型，否则等于没学到边界。

达不到时报告会直接说下一步该做什么，通常是「补多个新说话人的录音」而不是
「再训久一点」。

## 常见问题

**`ffmpeg` 没有 rubberband**
不装也能跑，增强会降级成 `atempo`（只变速不提降音高，且局限在 ±2 半音）。
装上效果更好：`apt install ffmpeg` 的发行版版通常带。

**训练 OOM**
降 `--set max_duration=...`（默认 500）或 `--epochs`。3.3M 模型在 4GB 显存上
可以训，但 batch 要小。

**edge-tts 连不上**
`negatives` 阶段会失败。两条路：压缩包里自带 `negatives/`，或在能联网的机器
上先生成。负样本为空时服务拒绝继续，因为那样训出来的模型会什么都唤醒。

**eval 很慢**
一次评测要跑 `score × threshold` 个组合，每个组合都要过一遍负样本。
`--eval-negative-seconds` 控制负样本时长（默认 600 秒）；生产验收建议调到
1800–3600，误唤醒率才稳定。

**只有一个人录的音**
能出模型，但报告会标 `weak`。真要上线，至少补到 8 个不同说话人、80 条。

## HTTP

```bash
python -m wake_trainer serve --port 8090
```

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 版本与阶段 |
| POST | `/v1/jobs` | multipart：`wake_word`、`audio`（zip）、可选 `negatives`、`options`(JSON) |
| GET | `/v1/jobs` | 任务列表 |
| GET | `/v1/jobs/{id}` | 状态、阶段、进度、日志尾 |
| GET | `/v1/jobs/{id}/report` | Markdown 报告 |
| GET | `/v1/jobs/{id}/artifacts` | 模型 + 报告打包 |
| POST | `/v1/jobs/{id}/cancel` | 取消（在下一个检查点生效） |

设 `WAKE_TRAINER_TOKEN` 后所有接口（除 `/health`）要求
`Authorization: Bearer <token>`。

## 设计边界

- 一个任务一个唤醒词。多词联合微调没有做。
- 不自动上线：`--install` 只负责拷贝，灰度在 `avatar-chat` 管理台做。
- `_corpus.py` 是从 `avatar-chat/server/dataset.py` 原样移植的（文件头有源哈希），
  改音频逻辑时两边都要改，`tests/test_corpus.py` 会提示漂移。
- TTS 只补音色多样性，不当真实用户数据用；报告里所有分数都来自真实录音的
  holdout。