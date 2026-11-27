"""Turns a user's question into a reply with expression / action tags.

The model call itself lives in `providers` (any OpenAI-compatible vendor); this
module owns the persona prompt and the offline rule engine, so a deployment with
no provider configured still answers.

Replies are plain text that may carry [smile] [nod] style tags; `text.split`
turns those into per-sentence instructions.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

PERSONA = "鲸鱼娘"
GREETING = "你好呀，我是鲸鱼娘。"

SYSTEM_PROMPT = f"""你是「{PERSONA}」，一个住在深海、好奇心很重的虚拟主播。
说话自然、亲切、口语化，句子短，适合朗读。每次回答 2 到 4 句，不要用列表和 Markdown。

你可以用方括号标签控制自己的表情和动作，标签会从台词里移除：
表情： [smile] [shy] [angry] [sad] [surprised] [neutral]
动作： [nod] [shake] [tilt] [hop]
标签写在对应句子前面，例如：
[smile]这个我知道！[nod]不过我想先听听你的想法。
不要解释标签，也不要输出别的方括号内容。"""


@dataclass
class Reply:
    text: str
    source: str = "rules"
    extra: dict = field(default_factory=dict)


def _pick(options: list[str], seed: str) -> str:
    return options[int(hashlib.sha1(seed.encode("utf-8")).hexdigest(), 16) % len(options)]


def _rules(question: str, persona: str | None = None) -> Reply:
    q = question.strip()
    low = q.lower()
    # The local rule engine is a canned demo, but it should at least introduce
    # itself with the persona the stage configured instead of always "鲸鱼娘".
    me = (persona or PERSONA).strip()

    def has(*words: str) -> bool:
        return any(word in low for word in words)

    if not q:
        return Reply(f"[smile]{_pick(['我在呢。', '嗯？我听着。', '你还没说话呢。'], q)}想聊点什么？")

    if has("你是谁", "你叫什么", "介绍一下", "自我介绍", "名字", "你是什么"):
        # The persona is free text: it can be a name ("Haru") or a full
        # description ("Haru 是一个…。"). Only add "我是" to the name form.
        intro = me.rstrip("。.！!？?")
        if len(intro) <= 12 and not intro.endswith(("的", "人")):
            intro = f"我是{intro}"
        return Reply(
            f"[smile]{intro}。[nod]"
            "有什么想聊的，或者想让我念点什么，都可以直接告诉我。你呢，怎么称呼？"
        )

    # longer, more specific intents first: "讲个笑话" must beat "笑"
    if has("笑话", "好笑", "幽默", "逗我", "逗逗"):
        joke = _pick(
            [
                "[smile]为什么鲸鱼不上网？[tilt]因为它们怕被「网」住呀。",
                "[smile]海底最吵的是谁？[nod]是海螺，它总在回音。",
                "[smile]鱼为什么不上学？[tilt]因为它们已经在「流」里了。",
            ],
            q,
        )
        return Reply(joke + "[shy]是不是有点冷？")

    if has("故事", "讲讲", "说个", "讲故事"):
        return Reply(
            "[smile]那我讲一个短的。[nod]很久以前，有一盏灯沉到了海底，"
            "一条小鱼每天绕着它游一圈，后来那里长出了一整片会发光的珊瑚。"
            "[tilt]你说，那盏灯是不是也在等谁？"
        )

    if has("能做什么", "会什么", "功能", "帮助", "help"):
        return Reply(
            "[nod]我能陪你聊天，也能做表情和动作。[smile]"
            "你可以让我笑、让我害羞、让我生气，或者让我点点头、摇摇头、歪歪头。"
        )

    if has("你好", "您好", "hi", "hello", "嗨", "在吗", "早上好", "晚上好"):
        return Reply(f"[smile]{_pick(['你好呀。', '嗨，你来啦。', '在的在的。'], q)}今天想聊点什么？")

    if has("几点", "时间", "日期", "今天几号", "星期"):
        import datetime

        now = datetime.datetime.now()
        week = "一二三四五六日"[now.weekday()]
        return Reply(
            f"[smile]现在是{now.hour}点{now.minute:02d}分，{now.month}月{now.day}日，星期{week}。"
            "[tilt]深海里的时间感很淡，还好有你在提醒我。"
        )

    if has("害羞", "不好意思", "脸红"):
        return Reply("[shy]诶……突然这样说我，会有点不好意思的。[tilt]不过，谢谢你。")

    if has("生气", "气死", "愤怒"):
        return Reply("[angry]哼，我可是会生气的。[shake]不过……过一会儿就好了。")

    if has("难过", "伤心", "哭"):
        return Reply("[sad]听你这么说，我也有点低落。[nod]不过别担心，我陪着你。")

    if has("摇头", "不同意"):
        return Reply("[shake]我摇摇头。[tilt]这件事，我可能得再想想。")

    if has("点头", "同意", "好的"):
        return Reply("[nod]嗯，我点头了。[smile]那就这么说定啦。")

    if has("歪头", "疑惑", "不懂", "不明白"):
        return Reply("[tilt]嗯？我歪歪头。[smile]你能再讲详细一点吗？")

    if has("跳", "蹦"):
        return Reply("[hop]看，我跳一下！[smile]海底的水花可好看了。")

    if has("笑", "开心", "高兴"):
        return Reply("[smile][hop]好呀，我笑给你看。这样是不是看起来心情很好？")

    if has("谢谢", "感谢", "thanks"):
        return Reply("[smile]不客气呀。[nod]能帮上忙我很开心。")

    if has("再见", "拜拜", "bye"):
        return Reply("[smile]那先这样啦。[nod]下次记得回来找我聊天。")

    if has("天气", "下雨", "冷", "热"):
        return Reply(
            "[tilt]我这里看不到天空，只能感觉到水温的变化。"
            "[smile]你那边天气怎么样？说给我听听。"
        )

    opener = _pick(["嗯……", "我想想。", "这个问题有意思。"], q)
    closer = _pick(
        [
            "你是怎么想的？",
            "能再多说一点吗？",
            "我很好奇你的答案。",
            "你觉得呢？",
        ],
        q + "c",
    )
    echo = q if len(q) <= 18 else q[:18] + "…"
    return Reply(f"[tilt]{opener}关于「{echo}」，我还没有特别确定的答案。[smile]{closer}")


def _system_prompt(persona: str | None) -> str:
    if not persona:
        return SYSTEM_PROMPT
    return SYSTEM_PROMPT.replace(
        f"你是「{PERSONA}」，一个住在深海、好奇心很重的虚拟主播。",
        f"你是「{persona}」。",
    )


def messages_for(
    question: str,
    history: list[dict] | None = None,
    persona: str | None = None,
) -> list[dict[str, str]]:
    """The exact message list any chat provider receives.

    Persona first, then the recent turns, then the new question. Exposed so the
    provider layer stays free of prompt policy.
    """
    out: list[dict[str, str]] = [{"role": "system", "content": _system_prompt(persona)}]
    out.extend((history or [])[-8:])
    out.append({"role": "user", "content": question})
    return out


def reply(
    question: str,
    history: list[dict] | None = None,
    source: str = "rules",
    persona: str | None = None,
    provider: dict | None = None,
) -> Reply:
    """`source` decides the path: rules | llm | script (script is the caller's job).

    The rule engine is the offline floor: if the provider is missing or fails,
    the stage still answers instead of going silent.
    """
    if source == "llm" and provider:
        from . import providers

        try:
            text = "".join(providers.chat_stream(provider, messages_for(question, history, persona)))
            if text.strip():
                return Reply(text.strip(), "llm")
        except Exception as error:
            return Reply(_rules(question, persona).text, "rules", {"llm_error": str(error)})
    return _rules(question, persona)


def stream_reply(
    question: str,
    history: list[dict] | None = None,
    persona: str | None = None,
    provider: dict | None = None,
):
    """Yield text deltas as the model produces them.

    A streaming reply lets the stage start speaking the first sentence while the
    rest is still being generated, which is the difference between a two second
    wait and a two hundred millisecond one. A provider that fails before its
    first delta falls back to the rule engine so the stage is never silent.
    """
    if not provider:
        yield _rules(question, persona).text
        return
    from . import providers

    emitted = False
    try:
        for piece in providers.chat_stream(provider, messages_for(question, history, persona)):
            emitted = True
            yield piece
    except Exception:
        if not emitted:
            yield _rules(question, persona).text
        return
    if not emitted:
        yield _rules(question, persona).text


def probe(provider: dict) -> str:
    """One tiny round trip, for the console's 'test' button."""
    from . import providers

    return providers.probe(provider, "llm")
