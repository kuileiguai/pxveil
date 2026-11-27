"""管理台 A 层接口自检：术语表 / 声纹 / 舞台语音新分区 / 音色情感。

先起一个服务（默认 8012，不动你 8000 上那个）：

    .\\.venv\\Scripts\\python.exe -m uvicorn server.app:app --port 8012
    .\\.venv\\Scripts\\python.exe -X utf8 tests\\admin_iface.py [port]

只走标准库 + 真 HTTP，不需要 LLM key。覆盖：
- 术语表 CRUD 与热词派生（A11）
- 舞台 voice 新分区 filler/emotion/speaker/translate 的局部合并（A8/A7/A5/A10），
  且 wake/vad 不被局部编辑丢掉
- 音色情感风格映射的建/改（A6）
- 声纹就绪探针；模型缺失时注册返回 503 + 可操作提示（A5）
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

PORT = sys.argv[1] if len(sys.argv) > 1 else "8012"
BASE = f"http://127.0.0.1:{PORT}"


def call(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


def main() -> None:
    # glossary CRUD + hotwords derivation (A11)
    s, g = call("POST", "/admin/api/glossary", {
        "term": "大肥鱼", "aliases": ["肥鱼"], "translations": {"en": "Big Fat Fish"}, "note": "品牌名"})
    assert s == 200 and g["term"] == "大肥鱼", (s, g)
    tid = g["id"]
    s, gh = call("GET", "/admin/api/glossary/hotwords")
    assert gh["hotwords"] == ["大肥鱼", "肥鱼"], gh
    s, g2 = call("PATCH", f"/admin/api/glossary/{tid}", {
        "term": "大肥鱼", "aliases": ["肥鱼", "胖鱼"],
        "translations": {"en": "Big Fat Fish", "ja": "大肥魚"}, "note": "", "enabled": True})
    assert g2["translations"]["ja"] == "大肥魚", g2
    s, gh2 = call("GET", "/admin/api/glossary/hotwords")
    assert gh2["hotwords"] == ["大肥鱼", "肥鱼", "胖鱼"], gh2

    # stage PATCH merges new subtrees, keeps wake/vad (A8/A7/A5/A10)
    s, st = call("PATCH", "/admin/api/stages/default", {
        "voice": {"filler": {"enabled": True, "delayMs": 500},
                  "emotion": {"enabled": True, "mapping": {"happy": "smile", "sad": "sad", "angry": "neutral", "anxious": "smile", "neutral": ""}},
                  "speaker": {"enabled": True, "ownerOnly": True, "threshold": 0.7},
                  "translate": {"enabled": True, "autoDetect": True, "targetLanguage": "en", "providerId": None}}})
    v = st["voice"]
    assert v["filler"]["delayMs"] == 500 and v["filler"]["phrases"], v["filler"]
    assert v["emotion"]["mapping"]["happy"] == "smile"
    assert v["speaker"]["ownerOnly"] is True and v["speaker"]["threshold"] == 0.7
    assert v["translate"]["targetLanguage"] == "en"
    assert v["wake"]["keywords"], "wake must survive partial edit"
    assert v["vad"]["minSilenceMs"], "vad must survive partial edit"

    # voice emotion styles create + patch (A6)
    s, vo = call("POST", "/admin/api/voices", {
        "name": "测试音色", "providerId": "tts-edge", "voice": "zh-CN-XiaoxiaoNeural",
        "emotion": {"styles": {"happy": "cheerful", "sad": "sad"}}})
    assert s == 200 and vo["emotion"]["styles"]["happy"] == "cheerful", (s, vo)
    vid = vo["id"]
    s, vo2 = call("PATCH", f"/admin/api/voices/{vid}", {
        "name": "测试音色改", "providerId": "tts-edge", "emotion": {"styles": {"happy": "excited"}}})
    assert vo2["name"] == "测试音色改" and vo2["emotion"]["styles"]["happy"] == "excited", vo2

    # speakers readiness + enroll rejected without model (A5)
    s, sp = call("GET", "/admin/api/speakers")
    assert sp["ready"] is False and sp["error"], sp
    boundary = "----ifaceboundary"
    mp = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
        f'Content-Type: audio/wav\r\n\r\n'.encode() + b"RIFFxxxx" + b"\r\n"
        + f"--{boundary}--\r\n".encode()
    )
    req = urllib.request.Request(
        BASE + "/admin/api/speakers/enroll?name=%E4%B8%BB%E4%BA%BA&role=owner",
        data=mp, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    try:
        with urllib.request.urlopen(req) as resp:
            en_status, en_body = resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        en_status, en_body = e.code, e.read().decode()
    assert en_status == 503 and "声纹" in en_body, (en_status, en_body)

    # cleanup
    call("DELETE", f"/admin/api/glossary/{tid}")
    call("DELETE", f"/admin/api/voices/{vid}")
    call("PATCH", "/admin/api/stages/default", {"voice": {
        "filler": {"enabled": True, "delayMs": 800}, "emotion": {"enabled": False},
        "speaker": {"enabled": False, "ownerOnly": False, "threshold": 0.6},
        "translate": {"enabled": False, "targetLanguage": "zh"}}})

    print("ALL INTERFACE CHECKS PASSED")


if __name__ == "__main__":
    main()