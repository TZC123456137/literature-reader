"""运行期数据的存放位置。

索引这些派生产物默认放在用户目录（~/.literature_agent），
不放进项目文件夹，免得把源码目录撑大、拖慢 Streamlit 的文件监视器。

想换位置就设环境变量 LITERATURE_AGENT_DATA。
"""

import os
from pathlib import Path

DATA_DIR = Path(
    os.environ.get("LITERATURE_AGENT_DATA") or (Path.home() / ".literature_agent")
).expanduser()

CHROMA_DIR = DATA_DIR / "chroma"
STATE_FILE = DATA_DIR / "rag_state.json"
OCR_CACHE_DIR = DATA_DIR / "ocr_cache"
