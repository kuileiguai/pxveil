"""A5 说话人区分：本地声纹注册与比对（sherpa-onnx speaker identification）。

Roadmap A5。声纹是生物特征，**不出机**：注册与比对全部本地完成。
本模块目前只落地「就绪探针」——管理台据此提示模型是否安装、声纹页能否注册。
推理（embedding 提取 / 余弦比对）是下一步运行时接线，接口与配置已就位。

模型放在 var/models/speaker/（3D-Speaker 系 ONNX，脚本下载，不入库）。
模型缺失时 `available()` 为假：舞台的说话人开关会提示，声纹注册返回明确错误，
按住说话 / 打字 / 唤醒照常可用。
"""

from __future__ import annotations

from pathlib import Path


def model_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "var" / "models" / "speaker"


def available() -> bool:
    """Whether a speaker-identification model is installed locally."""
    directory = model_dir()
    if not directory.is_dir():
        return False
    return any(directory.glob("*.onnx"))


def error() -> str:
    if available():
        return ""
    return "本机还没装声纹模型（var/models/speaker/）。装法见 docs/VOICE.md。"