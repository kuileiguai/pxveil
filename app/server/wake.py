"""A0 语音唤醒：sherpa-onnx KWS，本地常驻。

Roadmap A0 明确要求唤醒不上云——延迟、隐私、断网可用性都要求本地跑。
这里用 sherpa-onnx 的 zipformer KWS（中文 wenetspeech，int8 约 5MB），
CPU 上实时，常驻内存几十 MB。

唤醒词是运营在管理台里填的中文短语，运行时用 pypinyin 转成模型要求的
声母/韵母 token 序列（与官方 keywords.txt 的格式一致）。

许可提醒（ROADMAP「许可证红线备忘」）：sherpa-onnx 代码 Apache-2.0，但
KWS 模型来自上游、许可需逐个确认。商用发布前要么取得书面许可，要么用
自训管线训自己的唤醒词。模型缺失时 `available()` 为假，舞台退回按住说话。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SAMPLE_RATE = 16000
MODEL_DIR_NAME = "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"
DEFAULT_KEYWORDS = ["你好小哈", "小哈小哈"]

_LOCK = threading.Lock()
_CACHE: dict[tuple, Any] = {}


def models_root() -> Path:
    return Path(__file__).resolve().parent.parent / "var" / "models"


def model_dir() -> Path:
    return models_root() / MODEL_DIR_NAME


def available() -> bool:
    base = model_dir()
    return (base / "tokens.txt").is_file() and bool(_pick(base, "encoder"))


def _pick(base: Path, kind: str) -> Path | None:
    """Prefer int8: same accuracy class, a third of the memory and load time."""
    files = sorted(base.glob(f"{kind}-*.int8.onnx")) or sorted(base.glob(f"{kind}-*.onnx"))
    return files[0] if files else None


def _vocabulary() -> set[str]:
    tokens_file = model_dir() / "tokens.txt"
    if not tokens_file.is_file():
        return set()
    return {
        line.split()[0]
        for line in tokens_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def word_tokens(word: str) -> list[str]:
    """The initial/final pinyin the KWS model matches for a Chinese phrase.

    The tester shows this so an operator can see exactly what to say; empty
    means the model's vocabulary has no reading for the phrase, which is why
    it would never fire.
    """
    word = str(word).strip()
    if not word:
        return []
    try:
        from pypinyin import Style, pinyin
    except Exception:
        return []
    vocabulary = _vocabulary()
    if not vocabulary:
        return []
    parts: list[str] = []
    initials = pinyin(word, style=Style.INITIALS, strict=False)
    finals = pinyin(word, style=Style.FINALS_TONE, strict=False)
    for initial, final in zip(initials, finals):
        if initial[0]:
            parts.append(initial[0])
        if final[0]:
            parts.append(final[0])
    if not parts or any(part not in vocabulary for part in parts):
        return []
    return parts


def keywords_file(words: list[str], threshold: float, score: float) -> Path | None:
    """Write a KWS keywords file for these phrases.

    Chinese phrases become initial/final pinyin tokens with tone marks, which
    is exactly the format the shipped keywords.txt uses. A phrase whose tokens
    are not all in the model's vocabulary is dropped rather than silently
    mis-spotted.
    """
    if not (model_dir() / "tokens.txt").is_file():
        return None
    lines: list[str] = []
    seen: set[str] = set()
    for word in words:
        word = str(word).strip()
        if not word or word in seen:
            continue
        parts = word_tokens(word)
        if not parts:
            continue
        seen.add(word)
        # Per-keyword overrides: `:score` boosts the keyword, `#threshold` is
        # the trigger probability. The separator matters — `:0.25` is read as a
        # *second score*, silently overwriting the boost and making the keyword
        # almost impossible to fire (measured: a marginal clip went 0/1 → 1/1
        # just by switching `:0.25` to `#0.25`). Only `#` is the threshold.
        lines.append(f"{' '.join(parts)} :{score} #{threshold} @{word}")
    if not lines:
        return None
    target = models_root() / "keywords.generated.txt"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


@dataclass
class Spotter:
    """One wake-word stream. Feed PCM, get the phrase that fired."""

    keywords: list[str] = field(default_factory=lambda: list(DEFAULT_KEYWORDS))
    threshold: float = 0.25
    score: float = 1.5
    _spotter: Any = field(default=None, init=False, repr=False)
    _stream: Any = field(default=None, init=False, repr=False)
    _error: str = field(default="", init=False)

    def __post_init__(self) -> None:
        words = tuple(self.keywords)
        key = (words, round(self.threshold, 3), round(self.score, 3))
        with _LOCK:
            spotter = _CACHE.get(key)
            if spotter is None:
                spotter = self._build()
                if spotter is not None:
                    _CACHE[key] = spotter
        self._spotter = spotter
        if spotter is not None:
            self._stream = spotter.create_stream()

    def _build(self) -> Any:
        base = model_dir()
        encoder, decoder, joiner = (_pick(base, kind) for kind in ("encoder", "decoder", "joiner"))
        if not (encoder and decoder and joiner):
            self._error = "唤醒模型没装：var/models 下缺 KWS 模型"
            return None
        path = keywords_file(self.keywords, self.threshold, self.score)
        if path is None:
            self._error = "唤醒词无效：模型词表里没有这些字的读音"
            return None
        try:
            import sherpa_onnx

            return sherpa_onnx.KeywordSpotter(
                tokens=str(base / "tokens.txt"),
                encoder=str(encoder),
                decoder=str(decoder),
                joiner=str(joiner),
                keywords_file=str(path),
                num_threads=1,
                provider="cpu",
                keywords_score=self.score,
                keywords_threshold=self.threshold,
            )
        except Exception as error:
            self._error = str(error)
            return None

    @property
    def ready(self) -> bool:
        return self._spotter is not None and self._stream is not None

    @property
    def error(self) -> str:
        return self._error

    def accept(self, pcm: bytes) -> str | None:
        """Feed 16-bit mono PCM; return the detected phrase, if any."""
        return self.accept_detail(pcm)[0]

    def accept_detail(self, pcm: bytes) -> tuple[str | None, list[str]]:
        """Like `accept`, but also returns the decode tokens.

        For the console's wake tester: seeing `['n','ǐ','h','ǎo']` next to a
        miss tells an operator the audio reached the model and how it heard it,
        which is the difference between "mic is dead" and "wrong word / too
        quiet".

        Note the model only exposes tokens on the step that fires — there is no
        partial hypothesis between keywords — so `tokens` is usually empty and
        means "nothing matched yet", not "no audio".
        """
        if not self.ready:
            return None, []
        import numpy as np

        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        self._stream.accept_waveform(SAMPLE_RATE, samples)
        return self._advance()

    def _advance(self) -> tuple[str | None, list[str]]:
        hit: str | None = None
        tokens: list[str] = []
        while self._spotter.is_ready(self._stream):
            self._spotter.decode_stream(self._stream)
            result, current = self._read()
            if current:
                tokens = current
            if result:
                hit = result
                # Reset so the same phrase can fire again on the next call.
                self._spotter.reset_stream(self._stream)
        return hit, tokens

    def _read(self) -> tuple[str, list[str]]:
        """Keyword and decode tokens from **one** decoder read.

        sherpa's Python wrapper exposes `get_result()` and `tokens()` as two
        calls, but both are `keyword_spotter.get_result(s)` on the C++ side —
        and that call *moves the result out*. Calling one first makes the other
        always empty, which is why reading tokens and then the result never
        reported a hit and vice versa. The underlying object carries both
        fields, so read it once.
        """
        inner = getattr(self._spotter, "keyword_spotter", None)
        if inner is not None:
            try:
                result = inner.get_result(self._stream)
                keyword = str(getattr(result, "keyword", "") or "").strip()
                tokens = [str(t) for t in (getattr(result, "tokens", None) or [])]
                return keyword, tokens
            except Exception:
                pass
        return str(self._spotter.get_result(self._stream) or "").strip(), []

    def flush(self) -> str | None:
        """Close the phrase with a little silence and report a pending hit.

        The KWS decoder only emits a result after it has seen frames *past* the
        last syllable. A speaker who stops dead on the final word can leave a
        perfect match sitting in the decoder forever — measured: truncating the
        clip within 100 ms of the last syllable never reports. Feeding silence
        is free (it can only ever complete a phrase), so the session calls this
        once the user has gone quiet.
        """
        return self.flush_detail()[0]

    def flush_detail(self) -> tuple[str | None, list[str]]:
        if not self.ready:
            return None, []
        import numpy as np

        self._stream.accept_waveform(SAMPLE_RATE, np.zeros(int(SAMPLE_RATE * 0.3), dtype=np.float32))
        return self._advance()

    def reset(self) -> None:
        if self.ready:
            self._spotter.reset_stream(self._stream)


__all__ = ["Spotter", "available", "model_dir", "models_root", "word_tokens", "DEFAULT_KEYWORDS", "SAMPLE_RATE"]