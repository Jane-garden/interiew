#!/usr/bin/env python3
"""
review.py — 年度人才复盘
输入:
  candidates.json        — 候选人档案（唯一数据源）
  company_settings.json  — 企业内部数据（团队技能、预算、明年项目）
  models/feature_library.json — 市场聚类权重

输出:
  outputs/review/review_data.json — 前端直接读取的复盘数据

调用方式:
  python review.py
  python review.py --output outputs/review/review_data.json
"""

import json
import argparse
from pathlib import Path
from datetime import datetime, date
from dateutil.relativedelta import relativedelta   # pip install python-dateutil


# ── 读取数据 ──────────────────────────────────────────
def load_json(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        print(f"❌ 找不到 {path}")
        return {}
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


# ── 1. KPI汇总 ────────────────────────────────────────
def calc_kpis(candidates: list, settings: dict) -> dict:
    active = [c for c in candidates if not c["archive"]["archived"]]
    offer_stage = [c for c in active if c["status"]["stage"] in ("offer", "hired")]
    hired = [c for c in active if c["status"]["stage"] == "hired"]
    in_progress = [c for c in active if c["status"]["stage"] not in ("hired", "archived", "new")]

    budget = settings.get("budget", {})
    used = budget.get("used", 0)
    total = budget.get("total", 1)
    market = settings.get("market_baseline", {})

    return {
        "active_candidates": len(active),
        "in_progress": len(in_progress),
        "offer_stage": len(offer_stage),
        "hired": len(hired),
        "budget_total": total,
        "budget_used": used,
        "budget_rate": round(used / total * 100, 1),
        "budget_remaining": total - used,
        "salary_market_median": market.get("salary_median_5yr", 0),
        "salary_yoy_increase": market.get("salary_yoy_increase", 0),
        "avg_score": round(
            sum(c["cluster_result"]["score"] for c in active) / len(active), 1
        ) if active else 0
    }


# ── 2. 技能缺口分析 ───────────────────────────────────
def calc_skill_gap(feature_library: dict, settings: dict) -> list:
    """
    对比：企业团队现有技能覆盖率 vs 市场基准（来自聚类频率）
    输出每个技能的缺口程度
    """
    features = feature_library.get("features", {})
    team_coverage = settings.get("current_team", {}).get("skill_coverage", {})
    weak_skills = settings.get("current_team", {}).get("weak_skills", [])

    gaps = []
    for key, feat in features.items():
        if feat.get("priority", 3) > 2:
            continue   # 只分析P1/P2技能
        market_pct = feat.get("count", 0)   # 聚类样本中出现次数，后续可转为百分比
        team_pct = team_coverage.get(key, None)
        if team_pct is None:
            continue

        # market_base 用权重反推（或直接用 count/total）
        # 这里简化：weight * 75 作为市场基准百分比（可替换为真实count/sample_count）
        market_base = round(feat.get("weight", 0) * 7500, 0)
        market_base = min(market_base, 100)

        gap = market_base * 0.01 - team_pct   # 正值=不足，负值=超出
        gaps.append({
            "skill": key,
            "display_name": feat.get("desc", key),
            "category": feat.get("category", ""),
            "priority": feat.get("priority", 2),
            "team_pct": round(team_pct * 100),
            "market_base_pct": int(market_base),
            "gap": round(gap * 100),   # 负=充足，正=不足
            "is_weak": key in weak_skills
        })

    # 按缺口从大到小排序
    gaps.sort(key=lambda x: -x["gap"])
    return gaps[:12]   # 取缺口最大的12个


# ── 3. 复盘提醒卡片 ───────────────────────────────────
def calc_reminders(candidates: list, settings: dict, skill_gaps: list) -> list:
    reminders = []
    today = date.today()

    # 3a. 入职满N个月提醒（需要能力复盘）
    for c in candidates:
        if c["status"]["stage"] != "hired":
            continue
        hired_ts = c["timestamps"].get("offer_updated_at", "")
        if not hired_ts:
            continue
        try:
            hired_date = datetime.fromisoformat(hired_ts).date()
            months = relativedelta(today, hired_date).months + relativedelta(today, hired_date).years * 12
            if 6 <= months <= 7:   # 满6个月窗口期
                reminders.append({
                    "type": "review",
                    "priority": "推荐",
                    "badge_color": "gold",
                    "title": f"{c['basic']['name']} · 入职满{months}个月复盘",
                    "desc": f"建议安排能力再评估，确认岗位匹配度与成长轨迹，为年终晋升提供数据支撑。",
                    "meta": f"入职时评分：{c['cluster_result']['score']}",
                    "action": "open_profile",
                    "candidate_id": c["id"]
                })
        except Exception:
            pass

    # 3b. 超前储备人才（归档但有价值的候选人 + 明年项目需求）
    next_projects = settings.get("next_year_projects", [])
    archived = [c for c in candidates if c["archive"]["archived"]]
    for proj in next_projects:
        required = set(proj.get("required_skills", []))
        for c in archived:
            cand_skills = set(c["cluster_result"].get("feature_vector", {}).keys())
            cand_skills = {k for k, v in c["cluster_result"].get("feature_vector", {}).items() if v}
            overlap = required & cand_skills
            if len(overlap) >= 2 and c["cluster_result"]["score"] >= 75:
                reminders.append({
                    "type": "recall",
                    "priority": "推荐",
                    "badge_color": "gold",
                    "title": f"超前储备：{c['basic']['name']} · {proj['name']}",
                    "desc": f"{proj['quarter']}启动{proj['name']}，{c['basic']['name']}（评分{c['cluster_result']['score']}）技能匹配度高，建议提前沟通意向。",
                    "meta": f"匹配技能：{', '.join(overlap)} · 归档候选人",
                    "action": "open_profile",
                    "candidate_id": c["id"]
                })

    # 3c. 预算预警
    budget = settings.get("budget", {})
    used_rate = budget.get("used", 0) / max(budget.get("total", 1), 1)
    market_yoy = settings.get("market_baseline", {}).get("salary_yoy_increase", 0)
    pending_hc = sum(p["hc"] for p in settings.get("hiring_plan", []) if p["status"] == "pending")
    if pending_hc > 0 and market_yoy > 0.05:
        budget_gap = pending_hc * settings.get("market_baseline", {}).get("salary_median_5yr", 0) * market_yoy
        reminders.append({
            "type": "budget",
            "priority": "紧急",
            "badge_color": "red",
            "title": "招聘预算预警",
            "desc": f"待启动HC×{pending_hc}，按市场薪资涨幅+{int(market_yoy*100)}%估算，缺口约¥{int(budget_gap/10000)}万。建议本周内提交追加申请。",
            "meta": f"已用预算：{round(used_rate*100)}%",
            "action": "open_settings"
        })

    # 3d. 技能缺口引进建议
    critical_gaps = [g for g in skill_gaps if g["gap"] > 25 and g["priority"] == 1]
    if critical_gaps:
        skill_names = "、".join([g["display_name"] for g in critical_gaps[:3]])
        reminders.append({
            "type": "skill_gap",
            "priority": "待规划",
            "badge_color": "gray",
            "title": f"技能缺口·需引进专项人才",
            "desc": f"{skill_names} 团队覆盖率低于市场均值25%以上，建议Q3专项引进或内部培训。",
            "meta": f"影响项目：{', '.join([p['name'] for p in next_projects[:2]])}",
            "action": "open_cluster"
        })

    # 3e. 候选人信息不完整提醒
    incomplete = [c for c in candidates
                  if not c["eval"].get("submitted_at") and c["status"]["stage"] not in ("new", "archived")]
    for c in incomplete[:3]:
        reminders.append({
            "type": "incomplete",
            "priority": "待补充",
            "badge_color": "gray",
            "title": f"{c['basic']['name']} · 面试评价未录入",
            "desc": f"当前阶段：{c['status']['stage']}，尚未提交面试评价，档案不完整，将影响复盘准确性。",
            "meta": "请面试官补充评价",
            "action": "open_profile",
            "candidate_id": c["id"]
        })

    # 按优先级排序
    priority_order = {"紧急": 0, "推荐": 1, "待规划": 2, "待补充": 3}
    reminders.sort(key=lambda x: priority_order.get(x["priority"], 9))
    return reminders


# ── 4. 人才库统计（用于仪表盘上方KPI） ───────────────
def calc_talent_pool(candidates: list) -> dict:
    stages = {}
    for c in candidates:
        s = c["status"]["stage"]
        stages[s] = stages.get(s, 0) + 1

    scores = [c["cluster_result"]["score"] for c in candidates if not c["archive"]["archived"]]
    top_candidate = max(candidates, key=lambda c: c["cluster_result"]["score"], default=None)

    return {
        "stage_distribution": stages,
        "score_avg": round(sum(scores) / len(scores), 1) if scores else 0,
        "score_max": max(scores) if scores else 0,
        "score_min": min(scores) if scores else 0,
        "top_candidate": {
            "name": top_candidate["basic"]["name"],
            "score": top_candidate["cluster_result"]["score"],
            "stage": top_candidate["status"]["stage"]
        } if top_candidate else None
    }


# ── 主流程 ────────────────────────────────────────────
def run_review(
    candidates_path: str = "candidates.json",
    settings_path: str = "company_settings.json",
    feature_lib_path: str = "models/feature_library.json",
    output_path: str = "outputs/review/review_data.json"
):
    print("\n【review.py】生成年度人才复盘数据")

    # 读取三个数据源
    cands_data = load_json(candidates_path)
    settings   = load_json(settings_path)
    feat_lib   = load_json(feature_lib_path)

    candidates = cands_data.get("candidates", [])
    print(f"  候选人档案：{len(candidates)} 条")
    print(f"  企业设置：已加载")
    print(f"  特征库：{feat_lib.get('total_features', 0)} 个特征")

    # 计算各模块
    kpis       = calc_kpis(candidates, settings)
    skill_gaps = calc_skill_gap(feat_lib, settings)
    reminders  = calc_reminders(candidates, settings, skill_gaps)
    pool_stats = calc_talent_pool(candidates)

    # 汇总输出
    review_data = {
        "generated_at": datetime.now().isoformat(),
        "position": cands_data.get("position", ""),
        "kpis": kpis,
        "skill_gaps": skill_gaps,
        "reminders": reminders,
        "talent_pool": pool_stats,
        "next_year_projects": settings.get("next_year_projects", []),
        "company": settings.get("company", ""),
        "department": settings.get("department", "")
    }

    # 保存
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(review_data, f, ensure_ascii=False, indent=2)

    print(f"\n  ✓ 复盘数据已生成：{output_path}")
    print(f"  提醒事项：{len(reminders)} 条")
    print(f"  技能缺口：{len(skill_gaps)} 项")
    print(f"  预算使用率：{kpis['budget_rate']}%")

    return review_data


# ── CLI ───────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="生成年度人才复盘数据")
    parser.add_argument("--candidates", default="candidates.json")
    parser.add_argument("--settings",   default="company_settings.json")
    parser.add_argument("--features",   default="models/feature_library.json")
    parser.add_argument("--output",     default="outputs/review/review_data.json")
    args = parser.parse_args()

    run_review(args.candidates, args.settings, args.features, args.output)


if __name__ == "__main__":
    main()
