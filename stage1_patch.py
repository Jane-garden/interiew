#!/usr/bin/env python3
"""
stage1_patch.py — stage1_cluster.py 的 DeepSeek 迁移补丁

【改动说明】
原 stage1_cluster.py 中的 llm() 函数直接调用 Ollama，
只需做两处修改即可切换到 DeepSeek：

① 文件顶部 import 改为：
    from llm_client import llm_extract as llm_call

② 原来所有调用 llm(prompt, text) 的地方改为 llm_call(prompt, text)
   （函数签名完全一致，直接替换函数名即可）

【具体改动位置 in stage1_cluster.py】

Line 13:  def llm(prompt, text, provider='ollama'):
  →  删除整个函数（约76行），替换为：
     from llm_client import llm_extract

Line 118: result = llm(prompt, resume_text)
  →  result = llm_extract(prompt, resume_text)

Line 143: basic = llm(basic_prompt, resume_text)
  →  basic = llm_extract(basic_prompt, resume_text)

Line 176-181: Ollama连通性检测代码
  →  替换为 llm_client 的连通性检测（见下方）

【改动后的 extract_features_from_resume 函数 prompt也需优化】
原来的prompt是为Ollama/Llama3写的，DeepSeek理解能力更强，
可以用更简洁清晰的指令（见下方优化版）。
"""

# ══════════════════════════════════════════════════════
# 粘贴到 stage1_cluster.py 顶部替换原 llm() 函数
# ══════════════════════════════════════════════════════

IMPORT_REPLACEMENT = """
# ── LLM调用：统一用llm_client，换模型只改llm_client.py ──
from llm_client import LLMClient, llm_extract
_llm = LLMClient()
"""

# ══════════════════════════════════════════════════════
# 优化后的特征提取prompt（针对DeepSeek）
# ══════════════════════════════════════════════════════

SKILL_EXTRACT_PROMPT = """分析以下简历，从给定技能列表中找出候选人具备的技能。

技能列表：
{skill_list}

规则：
1. 明确提到的技能标记为1
2. 有直接相关经验的（如"Verilog验证"包含verilog）标记为1
3. 未提及或完全不相关的标记为0
4. 如发现列表外的重要技能，放入new_skills数组

只输出JSON，格式：
{{"技能名": 1, "技能名2": 1, "new_skills": ["额外技能1"]}}
"""

BASIC_EXTRACT_PROMPT = """从简历中提取以下基础信息，只输出JSON：

{{
  "education": "本科|硕士|博士",
  "project_count": "1个以内|2-5个|5个以上",
  "stability": "3年内跳槽|3年稳定",
  "exp_years": 数字,
  "current_company": "公司名"
}}
"""

# ══════════════════════════════════════════════════════
# stage0 改动说明
# ══════════════════════════════════════════════════════

STAGE0_NOTE = """
【stage0_comprehensive.py 改动说明】

stage0 目前是硬编码特征库，没有LLM调用。
将来可扩展为：LLM + 网络搜索 → 自动生成行业特征库。

扩展方向（可选，非必须）：
  输入：职位名称（如"芯片验证工程师"）
  LLM调用：搜索市场JD → 提取高频技能 → 生成 feature_library_init.json
  
  from llm_client import LLMClient
  llm = LLMClient()
  result = llm.extract_json(
      f"搜索'{position}'职位的市场JD，提取高频技能，输出JSON特征库",
      ""
  )

当前阶段 stage0 保持硬编码不变，待UI稳定后再接入。
"""

# ══════════════════════════════════════════════════════
# 连通性检测替换代码（替换 stage1 中的 Ollama 检测）
# ══════════════════════════════════════════════════════

CONNECTIVITY_CHECK = """
    # 检测LLM连通性
    from llm_client import LLMClient
    _client = LLMClient()
    if not _client.test_connection():
        print("❌ LLM连接失败，请检查 .env 中的 DEEPSEEK_API_KEY")
        print("   或设置 LLM_PROVIDER=ollama 使用本地模型")
        sys.exit(1)
"""

# ══════════════════════════════════════════════════════
# 一键应用补丁（自动修改 stage1_cluster.py）
# ══════════════════════════════════════════════════════
import re
from pathlib import Path

def apply_patch(stage1_path: str = "stage1_cluster.py"):
    path = Path(stage1_path)
    if not path.exists():
        print(f"❌ 找不到 {stage1_path}")
        return False

    code = path.read_text(encoding="utf-8")

    # 1. 删除原 llm() 函数（从def llm到return {}）
    code = re.sub(
        r'def llm\(prompt, text, provider=.ollama.\):.*?return \{\}',
        '# llm() 已迁移到 llm_client.py\nfrom llm_client import llm_extract',
        code, flags=re.DOTALL
    )

    # 2. 替换调用点
    code = code.replace("result = llm(prompt, resume_text)", "result = llm_extract(prompt, resume_text)")
    code = code.replace("basic = llm(basic_prompt, resume_text)", "basic = llm_extract(basic_prompt, resume_text)")

    # 3. 替换Ollama连通性检测
    code = re.sub(
        r"try:\s*requests\.get\('http://localhost:11434.*?print\(\"✓ Ollama运行中\\n\"\)",
        CONNECTIVITY_CHECK.strip(),
        code, flags=re.DOTALL
    )

    # 4. 备份原文件
    backup = path.with_suffix(".py.bak")
    backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"  ✓ 已备份原文件：{backup}")

    # 5. 写入修改后的文件
    path.write_text(code, encoding="utf-8")
    print(f"  ✓ 已应用补丁：{stage1_path}")
    return True


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "stage1_cluster.py"
    print(f"应用 DeepSeek 迁移补丁到 {path}...")
    apply_patch(path)
    print("\n完成。接下来：")
    print("  1. 在项目根目录创建 .env 文件，填入 DEEPSEEK_API_KEY=your_key")
    print("  2. 运行 python llm_client.py 测试连接")
    print("  3. 运行 python stage1_cluster.py 开始聚类")
