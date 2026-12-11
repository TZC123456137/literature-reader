"""用户级配置：API Key、接口地址、模型名。

读取优先级：
    1. 项目根目录的 .env      —— 开发者自己用
    2. ~/.literature_agent/config.json —— 用户在前端填的，优先级更高

这样"把项目给别人"时，对方不用碰 .env，在前端填一次就行。
"""

import json
import os

from tools.paths import DATA_DIR

CONFIG_FILE = DATA_DIR / "config.json"
KEYS = ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL")


def load() -> dict:
    if not CONFIG_FILE.exists():
        return {}
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def save(values: dict) -> None:
    """写入 config.json。只会保存白名单里的键，空值忽略。"""
    data = load()
    for key, value in values.items():
        if key in KEYS and value:
            data[key] = value
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def apply() -> None:
    """把 config.json 里的值写进 os.environ（覆盖 .env 的同名项）。"""
    for key, value in load().items():
        if key in KEYS and value:
            os.environ[key] = str(value)


def api_key_ready() -> bool:
    return bool(os.environ.get("DEEPSEEK_API_KEY") or load().get("DEEPSEEK_API_KEY"))
