#!/usr/bin/env python3
"""
llm_client.py — 统一LLM调用层
所有 stage 都从这里调用，换模型只改这一个文件。

支持：
  - DeepSeek API（默认，推荐）
  - Ollama 本地（备用）

用法：
  from llm_client import LLMClient
  llm = LLMClient()
  result = llm.extract_json("提取技能", resume_text)
  text   = llm.chat("你好")
  ocr    = llm.ocr_image("notes.jpg")
"""

import os
import json
import re
import base64
import requests
from pathlib import Path


# ══════════════════════════════════════════════════════
# 配置：优先读环境变量，其次读 .env 文件，最后用默认值
# ══════════════════════════════════════════════════════
def _load_env():
    env_path = Path(__file__).parent / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

_load_env()

DEEPSEEK_API_KEY  = os.getenv("DEEPSEEK_API_KEY", "your_key_here")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
DEEPSEEK_MODEL    = os.getenv("DEEPSEEK_MODEL",    "deepseek-chat")
DEEPSEEK_VISION   = os.getenv("DEEPSEEK_VISION",   "deepseek-chat")   # 目前chat支持图片

OLLAMA_URL        = os.getenv("OLLAMA_URL",  "http://localhost:11434")
OLLAMA_MODEL      = os.getenv("OLLAMA_MODEL", "llama3")

# 选择provider：deepseek（默认）或 ollama
PROVIDER = os.getenv("LLM_PROVIDER", "deepseek")


# ══════════════════════════════════════════════════════
class LLMClient:
    """
    统一接口：
      .chat(prompt)                  → str
      .extract_json(prompt, text)    → dict
      .ocr_image(image_path)         → str
    """

    def __init__(self, provider: str = PROVIDER):
        self.provider = provider
        if provider == "deepseek" and DEEPSEEK_API_KEY == "your_key_here":
            print("⚠  DEEPSEEK_API_KEY 未设置，请在 .env 文件中配置：")
            print("   DEEPSEEK_API_KEY=your_actual_key")

    # ── 基础 chat ──────────────────────────────────────
    def chat(self, prompt: str, system: str = "", temperature: float = 0.3,
             max_tokens: int = 3000) -> str:
        """单轮对话，返回纯文本"""
        if self.provider == "deepseek":
            return self._deepseek_chat(prompt, system, temperature, max_tokens)
        elif self.provider == "ollama":
            return self._ollama_chat(prompt, system)
        else:
            raise ValueError(f"未知provider: {self.provider}")

    # ── JSON提取（所有stage的核心操作） ────────────────
    def extract_json(self, prompt: str, text: str = "",
                     temperature: float = 0.1) -> dict:
        """
        要求LLM返回JSON，自动清理markdown包裹，解析失败时返回{}
        temperature默认0.1（结构化提取用低温度）
        """
        full_prompt = prompt
        if text:
            full_prompt += f"\n\n内容：\n{text}"

        system = (
            "你是数据提取助手。只输出合法的JSON对象，"
            "不要有任何解释、不要有markdown代码块、不要有额外文字。"
        )
        raw = self.chat(full_prompt, system=system, temperature=temperature)
        return self._parse_json(raw)

    # ── OCR（图片识别，用于手写笔记） ──────────────────
    def ocr_image(self, image_path: str) -> str:
        """识别图片中的文字，返回纯文本"""
        path = Path(image_path)
        if not path.exists():
            raise FileNotFoundError(f"图片不存在: {image_path}")

        ext = path.suffix.lower().lstrip(".")
        media_map = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
                     "png": "image/png", "webp": "image/webp", "gif": "image/gif"}
        media_type = media_map.get(ext, "image/jpeg")

        with open(path, "rb") as f:
            img_b64 = base64.b64encode(f.read()).decode()

        if self.provider == "deepseek":
            return self._deepseek_vision(img_b64, media_type)
        else:
            # Ollama没有视觉能力，降级提示
            print("  ⚠ Ollama不支持图片，请切换到DeepSeek")
            return ""

    # ══════════════════════════════════════════════════
    # DeepSeek 实现
    # ══════════════════════════════════════════════════
    def _deepseek_chat(self, prompt: str, system: str,
                       temperature: float, max_tokens: int) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        headers = {
            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": DEEPSEEK_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens
        }

        try:
            resp = requests.post(
                f"{DEEPSEEK_BASE_URL}/chat/completions",
                headers=headers, json=payload, timeout=60
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]
        except requests.HTTPError as e:
            print(f"  ❌ DeepSeek HTTP错误: {e.response.status_code} {e.response.text[:200]}")
            return ""
        except Exception as e:
            print(f"  ❌ DeepSeek调用失败: {e}")
            return ""

    def _deepseek_vision(self, img_b64: str, media_type: str) -> str:
        """DeepSeek Vision OCR"""
        messages = [{
            "role": "user",
            "content": [
                {"type": "image_url",
                 "image_url": {"url": f"data:{media_type};base64,{img_b64}"}},
                {"type": "text",
                 "text": "请将图片中的所有文字完整转录为纯文本，保持原始结构，不要添加任何解释。"}
            ]
        }]
        headers = {
            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": DEEPSEEK_VISION,
            "messages": messages,
            "max_tokens": 2000
        }
        try:
            resp = requests.post(
                f"{DEEPSEEK_BASE_URL}/chat/completions",
                headers=headers, json=payload, timeout=90
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]
        except Exception as e:
            print(f"  ❌ DeepSeek Vision失败: {e}")
            return ""

    # ══════════════════════════════════════════════════
    # Ollama 实现（备用）
    # ══════════════════════════════════════════════════
    def _ollama_chat(self, prompt: str, system: str) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            resp = requests.post(
                f"{OLLAMA_URL}/api/chat",
                json={"model": OLLAMA_MODEL, "messages": messages, "stream": False},
                timeout=120
            )
            resp.raise_for_status()
            return resp.json().get("message", {}).get("content", "")
        except Exception as e:
            print(f"  ❌ Ollama调用失败: {e}")
            return ""

    # ══════════════════════════════════════════════════
    # 工具方法
    # ══════════════════════════════════════════════════
    @staticmethod
    def _parse_json(raw: str) -> dict:
        """清理LLM输出，解析JSON"""
        if not raw:
            return {}
        text = raw.strip()
        # 去掉 ```json ... ``` 包裹
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        text = text.strip()
        # 找第一个{...}
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            text = m.group(0)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            print(f"  ⚠ JSON解析失败，原始内容：{text[:120]}...")
            return {}

    def test_connection(self) -> bool:
        """测试连通性"""
        print(f"  测试 {self.provider} 连接...")
        result = self.chat("输出数字1", temperature=0)
        ok = bool(result)
        print(f"  {'✓ 连接正常' if ok else '❌ 连接失败'}")
        return ok


# ══════════════════════════════════════════════════════
# stage1 兼容层：保持旧接口可用，内部改用DeepSeek
# ══════════════════════════════════════════════════════
_default_client = None

def get_client() -> LLMClient:
    global _default_client
    if _default_client is None:
        _default_client = LLMClient()
    return _default_client


def llm_extract(prompt: str, text: str, provider: str = PROVIDER) -> dict:
    """
    stage1_cluster.py 原有 llm() 函数的替代品
    直接替换：result = llm(prompt, text)  →  result = llm_extract(prompt, text)
    """
    client = LLMClient(provider=provider)
    return client.extract_json(prompt, text)


# ══════════════════════════════════════════════════════
# 快速测试
# ══════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=== LLMClient 连接测试 ===\n")
    client = LLMClient()
    client.test_connection()

    print("\n--- 测试 extract_json ---")
    result = client.extract_json(
        '从以下文本中提取技能，输出格式：{"skills": ["技能1","技能2"]}',
        "候选人熟悉UVM验证方法学，有Python脚本开发经验，使用VCS/Verdi工具链"
    )
    print(f"提取结果：{result}")
