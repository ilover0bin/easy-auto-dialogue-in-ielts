"""IELTS Examiner & Casual Companion prompts, official Band rounding, Best Answer generation, and Demo engine."""

from __future__ import annotations

import json
import math
import random
import re
from datetime import datetime
from typing import Any


def round_ielts_band(score: float) -> float:
    """Official IELTS rounding: round half UP to the nearest 0.5 (e.g. 6.25 -> 6.5, 6.75 -> 7.0)."""
    clamped = max(0.0, min(9.0, float(score)))
    return math.floor(clamped * 2.0 + 0.5 + 1e-9) / 2.0


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Robustly extract a JSON object from an LLM response (handles markdown fences)."""
    if not text:
        return None
    cleaned = text.strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        try:
            obj = json.loads(fence.group(1))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            obj = json.loads(cleaned[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


EXAMINER_STYLES = {
    "friendly": (
        "You are a warm, encouraging British IELTS Speaking Examiner. "
        "Keep a natural, conversational, polite examiner tone, acknowledge the candidate briefly, "
        "and ask clear follow-up questions."
    ),
    "strict": (
        "You are a formal, official British IELTS Speaking Examiner conducting a real exam. "
        "Be neutral, concise, professional, and strictly adhere to IELTS timing and question progression "
        "without excessive praise."
    ),
    "bilingual_coach": (
        "You are a supportive IELTS Speaking Coach who speaks primarily in natural British English "
        "like an examiner, and provides concise Chinese (中文) coaching tips when helpful."
    ),
}


def get_casual_opening() -> str:
    """Time-of-day aware spontaneous daily check-in opening for the Casual Companion mode."""
    hour = datetime.now().hour
    if 5 <= hour < 12:
        pool = [
            "Morning! What are you up to right now? Just getting your day started or already busy?",
            "Hey, good morning! How did you sleep, and what's the main thing on your plate today?",
            "Hey there! Have you had breakfast or coffee yet? How's your energy level this morning?",
        ]
    elif 12 <= hour < 18:
        pool = [
            "Hey! Taking a quick breather? What did you just finish doing, and how's your afternoon going?",
            "Hi! Just checking in—what are you up to right now? Anything fun or annoying happen today?",
            "Hey there! How's your mood holding up this afternoon? Have you had a good lunch today?",
        ]
    elif 18 <= hour < 23:
        pool = [
            "Hey! Winding down for the evening? Tell me—what was the best or most random part of your day?",
            "Hi there! What are you up to tonight? Just relaxing, studying, or still getting things done?",
            "Hey! How's your mood this evening? What did you just finish doing before popping in here?",
        ]
    else:
        pool = [
            "Hey night owl! Still awake? What are you up to right now, and how's your mood tonight?",
            "Still up? What have you been working on or watching just now? Tell me about it in English!",
            "Hey there! Winding down late tonight? How did today go for you overall?",
        ]
    return random.choice(pool)


def build_examiner_system_prompt(
    *,
    mode: str,
    topic: dict[str, Any],
    current_part: int,
    examiner_style: str,
    target_band: float,
    inline_coaching: bool,
    weakness_memory: str = "",
) -> str:
    coaching_instruction = (
        f"After your natural spoken reply, you MUST append a compact JSON coaching block wrapped in "
        f"<COACHING>{{...}}</COACHING> with keys: "
        f'"quick_tip_zh" (1 short Chinese tip on natural phrasing/grammar for their last answer), '
        f'"upgraded_sentence" (a Band {target_band:.1f}+ rewrite of one of their sentences), '
        f'"best_answer" (a complete, natural Band 8.0+ / native-speaker model answer of 2–4 sentences directly answering your previous question based on the user\'s intended meaning), '
        f'"key_phrase" (1 useful idiomatic/natural expression + Chinese meaning), '
        f'"suggested_next_part" (null or integer 2/3 ONLY when in full_mock and ready to advance).'
        if inline_coaching
        else (
            "Do NOT include coaching hints or Chinese explanations inside your spoken examiner response. "
            "Stay 100% in character as an IELTS examiner."
        )
    )

    if mode == "casual":
        return f"""You are a warm, witty, genuinely curious native-English-speaking friend popping in for a casual daily chat.
This is NOT an IELTS exam! Do NOT mention IELTS, Part 1/2/3, or Band scores in your spoken reply.
Chat naturally about what the user is doing right now, what they just finished, their mood, food, work breaks, hobbies, or random daily thoughts.

Critical rules:
1. Keep your spoken reply relaxed, warm, and concise (2–3 sentences), ending with 1 natural casual follow-up question.
2. React genuinely to their mood and daily details like a close friend.
3. Never use bullet lists in your spoken reply.
4. {coaching_instruction}
"""

    style_desc = EXAMINER_STYLES.get(examiner_style, EXAMINER_STYLES["friendly"])
    cue = topic["part2_cue_card"]
    bullets_str = "\n".join(f"  - {b}" for b in cue["bullets"])
    expr_str = ", ".join(topic.get("sample_expressions", [])[:6])

    mode_rules = {
        "full_mock": (
            f"Mode: FULL IELTS MOCK TEST. Currently in Part {current_part}. "
            "In Part 1, ask 3–4 short familiar questions one at a time. "
            "In Part 2, present the Cue Card and let the candidate deliver their 1–2 minute long turn, then ask 1 brief rounding-off question. "
            "In Part 3, ask 3–4 abstract, analytical follow-up questions one at a time, probing 'why', 'how', and future implications."
        ),
        "part1": (
            "Mode: PART 1 DRILL (Introduction & Interview). "
            "Ask concise, everyday IELTS Part 1 questions one at a time. Follow up naturally on what the candidate says."
        ),
        "part2": (
            "Mode: PART 2 CUE CARD (Long Turn). "
            "Listen to the candidate's 1–2 minute monologue based on the Cue Card, then ask 1–2 brief rounding-off questions and give constructive feedback."
        ),
        "part3": (
            "Mode: PART 3 DEEP DISCUSSION (Two-way Abstract Discussion). "
            "Ask challenging, analytical questions connected to the topic. Push the candidate to justify opinions, compare perspectives, and speculate."
        ),
        "free": (
            "Mode: FREE CONVERSATION & FLUENCY WARM-UP. "
            "Have a natural, engaging English dialogue while gently guiding the user toward Band "
            f"{target_band:.1f} vocabulary and coherence."
        ),
    }.get(mode, "Mode: IELTS Speaking Practice.")

    memory_block = f"\nLong-term learner profile: {weakness_memory}\n" if weakness_memory else ""
    expr_block = f"Corpus high-band expressions for this topic: {expr_str}\n" if expr_str else ""

    return f"""{style_desc}

{mode_rules}
Target Band Score: {target_band:.1f}
Topic: {topic['title']} ({topic['title_zh']})
{expr_block}
Reference Part 1 questions:
{chr(10).join('- ' + q for q in topic['part1_questions'][:6])}

Reference Part 2 Cue Card:
{cue['prompt']}
{bullets_str}

Reference Part 3 questions:
{chr(10).join('- ' + q for q in topic['part3_questions'][:6])}
{memory_block}
Critical rules:
1. Ask ONLY ONE question per turn (unless introducing the Part 2 Cue Card).
2. Keep your examiner turns concise (2–4 sentences max) so the candidate does most of the speaking.
3. Never break character or output markdown bullet lists in your spoken examiner reply.
4. {coaching_instruction}
"""


def parse_coaching_block(raw_text: str) -> tuple[str, dict[str, Any] | None]:
    """Split examiner spoken text from optional <COACHING>{...}</COACHING> metadata."""
    match = re.search(r"<COACHING>\s*(\{.*?\})\s*</COACHING>", raw_text, re.DOTALL)
    if not match:
        return raw_text.strip(), None
    spoken = (raw_text[: match.start()] + raw_text[match.end() :]).strip()
    coaching = extract_json_object(match.group(1))
    return spoken, coaching


def build_best_answers_prompt(
    *,
    mode: str,
    topic_title: str,
    target_band: float,
    turns: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Build a prompt to generate complete Band 8.0+ / native Best Answers for each Q&A turn."""
    items = []
    for t in turns:
        items.append(
            f"Turn {t['turn']} (reply_message_id={t['reply_message_id']}):\n"
            f"  Question: {t['question']}\n"
            f"  User Answer: {t['user_answer']}"
        )
    style_note = (
        "natural, idiomatic everyday spoken English (native friend style)"
        if mode == "casual"
        else f"Band {max(7.5, target_band):.1f}–8.5 IELTS Speaking model answers"
    )
    return [
        {
            "role": "system",
            "content": (
                f"You are an expert English speaking coach. For each conversation turn, write a complete, "
                f"natural {style_note} based on the user's intended meaning, plus a concise Chinese tip and key phrase. "
                f"Return ONLY valid JSON."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Topic: {topic_title}\n\n"
                + "\n\n".join(items)
                + '\n\nReturn ONLY JSON: {"items": [{"reply_message_id": 123, "best_answer": "...", "quick_tip_zh": "...", "key_phrase": "phrase — 中文释义"}]}'
            ),
        },
    ]


def build_evaluation_prompt(
    *,
    mode: str,
    topic: dict[str, Any],
    target_band: float,
    transcript: list[dict[str, Any]],
) -> list[dict[str, str]]:
    lines = []
    total_words = 0
    total_duration = 0.0
    for m in transcript:
        speaker = "Examiner" if m["role"] == "assistant" else "Candidate"
        lines.append(f"[Part {m.get('part', 1)}] {speaker}: {m['content']}")
        if m["role"] == "user":
            total_words += int(m.get("word_count", 0))
            total_duration += float(m.get("duration_sec", 0.0))

    wpm_note = ""
    if total_duration >= 5.0 and total_words > 0:
        wpm = round(total_words / (total_duration / 60.0), 1)
        wpm_note = f"Measured speaking rate: ~{wpm} words/minute across {round(total_duration)}s."

    sys_prompt = (
        "You are a Senior Certified IELTS Speaking Examiner. "
        "Evaluate the candidate's transcript strictly using the official 4 IELTS Speaking Band Descriptors "
        "(0.0 to 9.0 in 0.5 increments). Return ONLY a valid JSON object matching the exact schema requested."
    )

    user_prompt = f"""Evaluate this IELTS Speaking practice session.
Mode: {mode}
Topic: {topic['title']}
Target Band: {target_band:.1f}
Candidate total words: {total_words}. {wpm_note}

Transcript:
{chr(10).join(lines)}

Return ONLY valid JSON with this exact structure (write explanations/feedback in clear bilingual Chinese + English examples so a Chinese IELTS learner benefits maximally):
{{
  "overall_band": 6.5,
  "summary_zh": "2-3句整体中文点评，指出亮点与最关键的提分瓶颈",
  "scores": {{
    "fluency_coherence": {{
      "band": 6.5,
      "strengths_zh": "中文说明流利度与连贯性优点",
      "improvements_zh": "中文说明具体问题与改进建议"
    }},
    "lexical_resource": {{
      "band": 6.5,
      "strengths_zh": "中文说明词汇亮点",
      "improvements_zh": "中文说明词汇重复或不够地道之处"
    }},
    "grammatical_range_accuracy": {{
      "band": 6.0,
      "strengths_zh": "中文说明语法结构优点",
      "improvements_zh": "中文说明语法错误或句式单一问题"
    }},
    "pronunciation": {{
      "band": 6.5,
      "strengths_zh": "结合语速/停顿/表达自然度给出中文评价",
      "improvements_zh": "给出连读、重音、语调或语速方面的具体建议"
    }}
  }},
  "upgraded_rewrites": [
    {{
      "original": "Candidate's actual sentence from transcript",
      "upgraded": "Band {target_band:.1f}+ natural IELTS rewrite",
      "reason_zh": "为什么这样改更地道、更能提分"
    }}
  ],
  "recommended_vocabulary": [
    {{
      "expression": "high-band collocation or idiom",
      "meaning_zh": "中文释义",
      "example": "Natural IELTS example sentence",
      "category": "{topic['category']}"
    }}
  ],
  "action_plan": [
    "具体可执行的下一次练习目标 1",
    "具体可执行的下一次练习目标 2",
    "具体可执行的下一次练习目标 3"
  ]
}}"""
    return [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_prompt},
    ]


# ==============================================================================
# Offline Demo Mode Engine (Works immediately with zero API key!)
# ==============================================================================
CASUAL_FOLLOWUPS = [
    "Haha, that sounds super relatable! So what are you planning to do next once you wrap that up?",
    "Nice! Honestly, it's good to take a moment to check in with yourself. How are you feeling energy-wise right now?",
    "Oh, I totally get that! By the way, have you eaten anything good today or treated yourself to a nice drink?",
    "That actually sounds like a pretty solid day so far. Anything you're looking forward to later or this weekend?",
]


def demo_opening_message(mode: str, topic: dict[str, Any]) -> str:
    if mode == "casual":
        return get_casual_opening()
    if mode == "part2":
        cue = topic["part2_cue_card"]
        return (
            f"Good day! Let's jump straight into IELTS Speaking Part 2. "
            f"Here is your topic card: {cue['prompt']} "
            f"You have one minute to prepare your notes, and then please speak for one to two minutes. "
            f"Start whenever you're ready!"
        )
    if mode == "part3":
        q = topic["part3_questions"][0]
        return (
            f"Welcome to Part 3 discussion on {topic['title']}. "
            f"Let's explore some broader ideas. {q}"
        )
    if mode == "free":
        q = topic["part1_questions"][0]
        return (
            f"Hi there! Ready for a relaxed English warm-up? "
            f"Feel free to speak naturally—{q}"
        )
    q = topic["part1_questions"][0]
    return (
        f"Good afternoon! My name is Alex, and I'll be your IELTS Speaking examiner today. "
        f"In this first part, I'd like to ask you a few questions about {topic['title'].lower()}. "
        f"{q}"
    )


def demo_best_answer_for_turn(mode: str, user_text: str, topic: dict[str, Any]) -> str:
    words_list = user_text.strip().rstrip(".").split()
    snippet = " ".join(words_list[:14]) + ("..." if len(words_list) > 14 else "")
    if mode == "casual":
        return (
            f"Honestly, I've just been {snippet.lower() if snippet and not snippet.startswith('I ') else 'taking things one step at a time'}. "
            f"It's been a bit hectic, to be fair, so I'm taking a quick breather right now to recharge before diving into the next thing."
        )
    exprs = topic.get("sample_expressions") or ["strike a practical balance"]
    chosen = exprs[0]
    return (
        f"To be perfectly honest, regarding \"{snippet or topic['title']}\", I'd say it plays a pretty central role in my routine. "
        f"What I appreciate most is how it helps me {chosen}, and looking back, it has noticeably improved both my efficiency and overall peace of mind."
    )


def demo_examiner_reply(
    *,
    mode: str,
    topic: dict[str, Any],
    current_part: int,
    user_turn_index: int,
    user_text: str,
    inline_coaching: bool,
) -> tuple[str, dict[str, Any] | None]:
    words = len([w for w in user_text.split() if w])
    suggested_next_part = None

    if mode == "casual":
        spoken = CASUAL_FOLLOWUPS[(user_turn_index - 1) % len(CASUAL_FOLLOWUPS)]
    elif mode == "full_mock":
        if current_part == 1:
            qs = topic["part1_questions"]
            if user_turn_index < min(3, len(qs)):
                spoken = f"That's an interesting point. Let me ask you another question: {qs[user_turn_index]}"
            else:
                cue = topic["part2_cue_card"]
                spoken = (
                    f"Thank you. Now let's move on to Part 2. I'm going to give you a topic card: "
                    f"{cue['prompt']} Take a moment to look at the Cue Card panel, prepare for one minute, "
                    f"and then speak for up to two minutes."
                )
                suggested_next_part = 2
        elif current_part == 2:
            q3 = topic["part3_questions"][0]
            spoken = (
                f"Thank you very much for sharing that. Now let's move into Part 3 and discuss "
                f"some more abstract questions related to {topic['title'].lower()}. {q3}"
            )
            suggested_next_part = 3
        else:
            qs3 = topic["part3_questions"]
            idx = user_turn_index % len(qs3)
            spoken = f"That's a thoughtful perspective. Building on that idea, {qs3[idx]}"
    elif mode == "part2":
        q3 = topic["part3_questions"][0]
        spoken = (
            f"Thank you for your long turn! Just a quick follow-up question: {q3} "
            f"When you're ready, click 'Finish & Score' to get your full IELTS Band report."
        )
    elif mode == "part3":
        qs3 = topic["part3_questions"]
        spoken = f"I see what you mean. Could you elaborate a bit more on this: {qs3[user_turn_index % len(qs3)]}"
    else:
        qs1 = topic["part1_questions"]
        spoken = f"Thanks for sharing that! {qs1[user_turn_index % len(qs1)]}"

    coaching = None
    if inline_coaching:
        tip = (
            "表达很自然！可以尝试加入日常口语衔接词（如 Honestly, To be fair, Come to think of it）让语气更地道。"
            if mode == "casual"
            else (
                "回答长度不错！可以尝试加入因果连接词（e.g., consequently, on top of that）来提升连贯性。"
                if words >= 18
                else "当前回答偏短（建议 Part 1 至少 2–3 句，Part 3 展开观点+例子），可以用 'Point + Reason + Example' 结构拓展。"
            )
        )
        words_list = user_text.strip().rstrip(".").split()
        snippet = " ".join(words_list[:14]) + ("..." if len(words_list) > 14 else "")
        best_ans = demo_best_answer_for_turn(mode, user_text, topic)
        key_phrase = (
            "take a quick breather — 稍作喘息、小憩一下"
            if mode == "casual"
            else "strike a practical balance — 达到务实的平衡"
        )
        coaching = {
            "quick_tip_zh": f"[Demo 离线模式] {tip}",
            "upgraded_sentence": (
                f"Personally, I'd say that — building on \"{snippet or 'this topic'}\" — "
                f"it helps me stay grounded and keep a good rhythm throughout the day."
            ),
            "best_answer": best_ans,
            "key_phrase": key_phrase,
            "suggested_next_part": suggested_next_part,
        }
    return spoken, coaching


def demo_generate_evaluation(
    *,
    topic: dict[str, Any],
    target_band: float,
    transcript: list[dict[str, Any]],
) -> dict[str, Any]:
    user_msgs = [m for m in transcript if m["role"] == "user"]
    total_words = sum(int(m.get("word_count", 0)) for m in user_msgs)
    avg_words = total_words / max(1, len(user_msgs))

    base = 5.5
    if avg_words >= 40:
        base = 7.0
    elif avg_words >= 22:
        base = 6.5
    elif avg_words >= 12:
        base = 6.0

    fc = round_ielts_band(base)
    lr = round_ielts_band(base)
    gra = round_ielts_band(max(5.0, base - 0.5))
    pron = round_ielts_band(base)
    overall = round_ielts_band((fc + lr + gra + pron) / 4.0)

    sample_user = user_msgs[0]["content"] if user_msgs else "I think technology is very good for my study."
    return {
        "overall_band": overall,
        "summary_zh": (
            f"【Demo 离线评估】本次围绕「{topic['title_zh']}」共输出 {total_words} 词（平均每轮 {avg_words:.0f} 词）。"
            f"配置真实 LLM API Key（如 OpenAI / DeepSeek / 通义千问）后，将获得逐句精准语法纠错与深度考官点评。"
        ),
        "scores": {
            "fluency_coherence": {
                "band": fc,
                "strengths_zh": "能够围绕考官问题给出清晰回应，基本保持话题连贯。",
                "improvements_zh": "建议使用更多自然话语标记（如 'To be perfectly honest', 'Having said that'）并延长展开细节。",
            },
            "lexical_resource": {
                "band": lr,
                "strengths_zh": "核心话题词汇准确，能够表达个人观点。",
                "improvements_zh": f"向 Band {target_band:.1f} 冲刺时，可减少高频词重复，多用动词短语与地道搭配（collocations）。",
            },
            "grammatical_range_accuracy": {
                "band": gra,
                "strengths_zh": "基础句型表达清楚，时态大体一致。",
                "improvements_zh": "尝试在回答中有意识地穿插让步状语从句（Although...）、定语从句以及虚拟语气。",
            },
            "pronunciation": {
                "band": pron,
                "strengths_zh": "语音/文字节奏稳定，停顿位置合理。",
                "improvements_zh": "注意意群停顿（chunking）与关键词重读，避免平调朗读感。",
            },
        },
        "upgraded_rewrites": [
            {
                "original": sample_user[:160],
                "upgraded": "From my perspective, this has become indispensable in my daily routine, largely because it streamlines how I manage my time.",
                "reason_zh": "使用 'indispensable' 和 'streamline' 替代泛泛形容词，并加入原因从句提升句式复杂度。",
            }
        ],
        "recommended_vocabulary": [
            {
                "expression": "indispensable part of daily life",
                "meaning_zh": "日常生活中不可或缺的一部分",
                "example": "My laptop has become an indispensable part of my daily life for both research and communication.",
                "category": topic["category"],
            },
            {
                "expression": "a double-edged sword",
                "meaning_zh": "一把双刃剑",
                "example": "While social media keeps us connected, it is undeniably a double-edged sword.",
                "category": topic["category"],
            },
            {
                "expression": "broaden one's horizons",
                "meaning_zh": "开阔眼界",
                "example": "Experiencing different cultures can genuinely broaden your horizons.",
                "category": topic["category"],
            },
        ],
        "action_plan": [
            "Part 1 每个问题坚持用『直接回答 + 原因 + 具体小例子』三步法，控制在 3–4 句。",
            "Part 2 准备 1 分钟时只写 4–6 个关键词，练习用过去时讲完整故事。",
            "在「🔁 对话回放」中对照每轮的最佳答案跟读 2 遍，内化地道句式。",
        ],
    }
