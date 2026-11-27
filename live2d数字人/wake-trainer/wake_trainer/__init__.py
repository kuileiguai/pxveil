"""唤醒词训练服务。

输入「唤醒词文本 + 录音压缩包」，输出一份能直接替换进 avatar-chat 的
sherpa-onnx KWS 模型，以及一份评测报告。

流水线是分阶段的，每段产物落盘、可单独重跑：

    ingest → assess → validate → negatives → augment → manifests
           → train → export → evaluate → package

`evaluate` 不需要 GPU 也不需要训练，用现有基座模型就能回答
「我这点录音，现在的模型能唤醒多少次」。
"""

__version__ = "0.1.0"

STAGES = (
    "ingest",
    "assess",
    "validate",
    "negatives",
    "augment",
    "manifests",
    "train",
    "export",
    "evaluate",
    "package",
)