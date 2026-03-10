#!/usr/bin/env python3
"""
stage_eval.py — 面试评价处理
输入: 面试文本 或 图片路径（支持手写笔记）
输出: 更新 candidates.json 中对应候选人的 eval 字段

调用方式:
  python stage_eval.py --name 陈建国 --text "面试表现不错，UVM扎实..."
  python stage_eval.py --name 陈建国 --image ./notes.jpg
  python stage_eval.py --name 陈建国 --file ./eval.txt
"""

import json
import sys
import base64
import argparse
from pathlib import Path
from datetime import datetime
import requests

# ── 配置 ──────────────────────────────────────────────
DEEPSEEK_API_KEY  = "your_deepseek_api_key_here"
DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
CANDIDATES_FILE   = "candidates.json"
MODEL_TEXT        = "deepseek-chat"
MODEL_VISION      = "deepseek-vision"   # 图片OCR用


# ── LLM 调用 ──────────────────────────────────────────
def call_deepseek(messages: list, model: str = MODEL_TEXT) -> str:
    """调用 DeepSeek API，返回纯文本回复"""
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,   # 结构化提取用低温度
        "max_tokens": 2000
    }
    resp = requests.post(
        f"{DEEPSEEK_BASE_URL}/chat/completions",
        headers=headers,
        json=payload,
        timeout=60
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def ocr_image(image_path: str) -> str:
    """用 DeepSeek Vision 识别图片中的文字（手写笔记/截图）"""
    with open(image_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()

    ext = Path(image_path).suffix.lower().lstrip(".")
    media_type = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
                  "png": "image/png", "webp": "image/webp"}.get(ext, "image/jpeg")

    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{media_type};base64,{img_b64}"
                    }
                },
                {
                    "type": "text",
                    "text": "请将图片中的所有文字完整转录为纯文本，保持原始结构，不要添加任何解释。"
                }
            ]
        }
    ]
    print("  [Vision] 正在识别图片文字...")
    return call_deepseek(messages, model=MODEL_VISION)


# ── 核心提取 ──────────────────────────────────────────
EXTRACT_PROMPT = """你是一个专业的HR数据分析助手。
请从以下面试评价文本中提取结构化信息，严格按照JSON格式输出，不要有任何额外说明。

提取规则：
1. pros: 候选人优势（数组，每条一句话，来源于文本，可推断补充）
2. cons: 候选人风险/不足（数组）
3. neutral: 中性信息，需关注但不影响评分（数组，如竞争Offer、特殊要求等）
4. interview_questions: 基于当前已知的薄弱点，建议下一轮追问的问题（数组，3-5条）
5. salary_extracted: 从文本中提取的候选人期望薪资（字符串，如"36万"，未提及则为""）
6. missing_info: 判断还缺少哪些关键信息（数组，如["面试官评价尚未汇总", "背调结果待确认"]）
   注意：只在真正缺少关键决策信息时才填，不要为了追问而追问
7. needs_followup: 布尔值，true表示缺少关键信息需要补充，false表示信息足够

输出格式（严格JSON，不要markdown代码块）:
{
  "pros": [],
  "cons": [],
  "neutral": [],
  "interview_questions": [],
  "salary_extracted": "",
  "missing_info": [],
  "needs_followup": false,
  "ai_confidence": 0.0
}

面试评价文本：
{text}

候选人已有信息（来自简历和聚类结果，供参考对比）：
{context}
"""


def extract_eval(text: str, candidate_context: dict) -> dict:
    """调用 DeepSeek 提取面试评价结构化数据"""
    context_str = json.dumps({
        "name": candidate_context.get("basic", {}).get("name", ""),
        "exp_years": candidate_context.get("basic", {}).get("exp_years", 0),
        "current_company": candidate_context.get("basic", {}).get("current_company", ""),
        "score": candidate_context.get("cluster_result", {}).get("score", 0),
        "top_features": candidate_context.get("cluster_result", {}).get("top_features", []),
        "existing_cons": candidate_context.get("eval", {}).get("cons", [])
    }, ensure_ascii=False, indent=2)

    prompt = EXTRACT_PROMPT.format(text=text, context=context_str)
    messages = [{"role": "user", "content": prompt}]

    print("  [DeepSeek] 正在提取结构化信息...")
    raw = call_deepseek(messages)

    # 清理可能的markdown包裹
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    raw = raw.strip()

    try:
        result = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"  [警告] JSON解析失败，使用原始文本: {e}")
        result = {
            "pros": [], "cons": [text], "neutral": [],
            "interview_questions": [], "salary_extracted": "",
            "missing_info": ["AI解析失败，请人工录入"],
            "needs_followup": True, "ai_confidence": 0.1
        }

    return result


# ── candidates.json 读写 ──────────────────────────────
def load_candidates() -> dict:
    path = Path(CANDIDATES_FILE)
    if not path.exists():
        print(f"❌ 找不到 {CANDIDATES_FILE}")
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_candidates(data: dict):
    with open(CANDIDATES_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  ✓ 已保存到 {CANDIDATES_FILE}")


def find_candidate(data: dict, name: str) -> tuple[dict | None, int]:
    """按姓名找候选人，返回(对象, 下标)"""
    for i, c in enumerate(data["candidates"]):
        if c["basic"]["name"] == name:
            return c, i
    return None, -1


# ── 主流程 ────────────────────────────────────────────
def process_eval(name: str, text: str = "", image_path: str = "", file_path: str = ""):
    print(f"\n【stage_eval】处理候选人：{name}")

    # 1. 获取输入文本
    if image_path:
        print(f"  输入来源：图片 ({image_path})")
        text = ocr_image(image_path)
        print(f"  OCR结果：{text[:100]}...")
    elif file_path:
        print(f"  输入来源：文件 ({file_path})")
        text = Path(file_path).read_text(encoding="utf-8")
    elif text:
        print(f"  输入来源：文本 ({len(text)}字)")
    else:
        print("❌ 请提供 --text、--image 或 --file 之一")
        sys.exit(1)

    # 2. 读取候选人档案
    data = load_candidates()
    cand, idx = find_candidate(data, name)
    if cand is None:
        print(f"❌ 找不到候选人：{name}")
        print(f"   现有候选人：{[c['basic']['name'] for c in data['candidates']]}")
        sys.exit(1)

    # 3. AI提取
    result = extract_eval(text, cand)

    # 4. 合并到档案（追加，不覆盖已有内容）
    existing_eval = cand.get("eval", {})

    # pros/cons/neutral：合并去重，新内容加[AI]前缀
    def merge_list(existing: list, new_items: list, prefix: str) -> list:
        existing_set = set(existing)
        merged = list(existing)
        for item in new_items:
            tagged = f"[{prefix}] {item}"
            if item not in existing_set and tagged not in existing_set:
                merged.append(tagged)
        return merged

    updated_eval = {
        "submitted_at": datetime.now().isoformat(),
        "raw_input": (existing_eval.get("raw_input", "") + "\n\n---\n" + text).strip(),
        "pros": merge_list(existing_eval.get("pros", []), result.get("pros", []), "AI"),
        "cons": merge_list(existing_eval.get("cons", []), result.get("cons", []), "AI"),
        "neutral": merge_list(existing_eval.get("neutral", []), result.get("neutral", []), "AI"),
        "interview_questions": result.get("interview_questions",
                                          existing_eval.get("interview_questions", [])),
        "salary_extracted": result.get("salary_extracted") or existing_eval.get("salary_extracted", ""),
        "missing_info": result.get("missing_info", []),
        "needs_followup": result.get("needs_followup", False),
        "ai_confidence": result.get("ai_confidence", 0.0)
    }

    data["candidates"][idx]["eval"] = updated_eval
    data["candidates"][idx]["timestamps"]["eval_updated_at"] = datetime.now().isoformat()

    # 5. 自动推进状态（仅前进，不后退）
    stage_order = ["new", "screening", "tech_interview", "final_interview", "offer", "hired", "archived"]
    current_stage = cand["status"]["stage"]
    if current_stage == "new" or current_stage == "screening":
        data["candidates"][idx]["status"]["stage"] = "tech_interview"
        print(f"  状态自动推进：{current_stage} → tech_interview")

    # 6. 保存
    save_candidates(data)

    # 7. 输出摘要
    print(f"\n  ✓ 档案已更新")
    print(f"  优势: {len(updated_eval['pros'])} 条")
    print(f"  风险: {len(updated_eval['cons'])} 条")
    print(f"  中性: {len(updated_eval['neutral'])} 条")
    print(f"  追问建议: {len(updated_eval['interview_questions'])} 条")
    if updated_eval["salary_extracted"]:
        print(f"  薪资期望: {updated_eval['salary_extracted']}")
    if updated_eval["needs_followup"]:
        print(f"\n  ⚠ AI认为信息不足，建议补充：")
        for item in updated_eval["missing_info"]:
            print(f"    · {item}")
    else:
        print(f"\n  ✓ 信息充足，档案完整度：{int(updated_eval['ai_confidence']*100)}%")

    return updated_eval


# ── CLI ───────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="面试评价处理 → 候选人档案更新")
    parser.add_argument("--name",  required=True, help="候选人姓名，需与candidates.json一致")
    parser.add_argument("--text",  default="",    help="面试评价文本")
    parser.add_argument("--image", default="",    help="手写笔记图片路径")
    parser.add_argument("--file",  default="",    help="评价文本文件路径")
    args = parser.parse_args()

    process_eval(
        name=args.name,
        text=args.text,
        image_path=args.image,
        file_path=args.file
    )


if __name__ == "__main__":
    main()
