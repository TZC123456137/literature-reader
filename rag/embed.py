"""为「当前这一篇」PDF 建索引。

不是文献库：索引单位就是用户上传的那一个文件。

索引按**文件内容哈希**做标识：同一篇论文重复上传（哪怕落在不同临时目录、
修改时间变了）也会直接复用已有索引，只有内容真的变了才重建。

用法：
    py -3.12 -m rag.embed 某论文.pdf
"""

import hashlib
import json
import sys
from pathlib import Path

import chromadb
import pymupdf
from sentence_transformers import SentenceTransformer

from tools.pdf_reader import extract_pages, extract_pages_with_ocr, scan_ocr_pages
from tools.paths import CHROMA_DIR, STATE_FILE

PROJECT_ROOT = Path(__file__).resolve().parent.parent

MODEL_NAME = "BAAI/bge-small-zh-v1.5"
COLLECTION_NAME = "documents"

# 抽取逻辑改了就把这个版本号 +1，旧索引自动失效重建
EXTRACT_VERSION = "7"

CHUNK_SIZE = 500
CHUNK_OVERLAP = 50
# 从大到小排：先按段落切，切不动再按句号，最后按逗号/空格
SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", ". ", "! ", "? ", "，", ",", "、", " "]

_model = None


def get_model():
    """加载向量模型。本地有缓存就不联网，避免每次启动都去 HF 查一遍。"""
    global _model
    if _model is None:
        import time

        started = time.time()
        print(f"[rag] 加载向量模型 {MODEL_NAME} …")
        try:
            _model = SentenceTransformer(MODEL_NAME, local_files_only=True)
        except Exception:
            print("[rag] 本地没有缓存，开始下载（约 100MB）…")
            print("[rag] 建议先设 HF_ENDPOINT=https://hf-mirror.com")
            _model = SentenceTransformer(MODEL_NAME)
        print(f"[rag] 模型就绪，耗时 {time.time() - started:.1f} 秒")
    return _model


def get_collection():
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    # 不传 embedding_function：我们永远显式传向量，
    # 这样 chromadb 不会去加载自带的 all-MiniLM（那会偷偷下载 80MB）
    return client.get_or_create_collection(COLLECTION_NAME)


def split_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """滑动窗口切割：窗口内找最后一个分隔符断开，相邻块重叠 overlap 个字。"""
    text = (text or "").strip()
    if not text:
        return []

    chunks = []
    start = 0
    total = len(text)

    while start < total:
        end = min(start + size, total)

        if end < total:
            window = text[start:end]
            cut = 0
            for sep in SEPARATORS:
                pos = window.rfind(sep)
                if pos > size // 2:  # 断点太靠前就不要，免得块太小
                    cut = pos + len(sep)
                    break
            if cut:
                end = start + cut

        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)

        if end >= total:
            break
        start = max(end - overlap, start + 1)  # 保证一定往前走

    return chunks


def _load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _resolve(filepath) -> Path:
    path = Path(filepath).expanduser()
    if not path.is_absolute():
        path = (PROJECT_ROOT / path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"找不到文件：{path}")
    return path


def _doc_id(path: Path) -> str:
    """内容哈希 + 抽取版本号。内容没变、抽取逻辑没变 → 同一个 id，复用旧索引。"""
    digest = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return f"{path.stem}_{digest.hexdigest()[:8]}_v{EXTRACT_VERSION}"


def index_file(filepath) -> str:
    """给一个 PDF 建索引，返回 doc_id。同内容的文件不会重复建。"""
    import time

    path = _resolve(filepath)
    doc_id = _doc_id(path)

    t0 = time.time()
    ocr_pages, page_count = scan_ocr_pages(str(path))
    pages = extract_pages(str(path))          # 只读文字层，绝不 OCR
    total = len(pages)
    image_ratio = (ocr_pages / page_count) if page_count else 0.0
    if image_ratio >= 0.6:
        print(f"[rag] {path.name}：{image_ratio:.0%} 的页是图片，语义检索效果会很差")
    t1 = time.time()

    collection = get_collection()
    model = get_model()
    t2 = time.time()

    ids, docs, metas = [], [], []
    for page_index, page_text in pages.items():
        page_no = page_index + 1
        for i, chunk in enumerate(split_text(page_text)):
            ids.append(f"{doc_id}::{page_no}::{i}")
            docs.append(chunk)
            metas.append({"source": doc_id, "file": path.name, "page": page_no})
    t3 = time.time()

    # 清掉这个文件名的所有旧版本（内容变了之后 doc_id 会变，旧块不能留）
    try:
        collection.delete(where={"file": path.name})
    except Exception:
        pass
    try:
        collection.delete(where={"source": doc_id})
    except Exception:
        pass

    state = _load_state()
    state[doc_id] = {
        "file": path.name,
        "chunks": len(docs),
        "image_ratio": round(image_ratio, 2),
    }
    _save_state(state)

    if not docs:
        print(f"[rag] {path.name}：没有文字层（图片型 PDF），索引为空")
        return doc_id

    t4 = time.time()
    vectors = model.encode(
        docs, normalize_embeddings=True, show_progress_bar=False, batch_size=32
    )
    t5 = time.time()
    collection.add(
        ids=ids,
        embeddings=vectors.tolist(),
        documents=docs,
        metadatas=metas,
    )
    t6 = time.time()

    print(
        f"[rag] {path.name}：索引 {len(pages)}/{total} 页 → {len(docs)} 块\n"
        f"       抽取 {t1 - t0:.1f}s / 集合+模型 {t2 - t1:.1f}s / "
        f"切块 {t3 - t2:.1f}s / 编码 {t5 - t4:.1f}s / 入库 {t6 - t5:.1f}s"
    )
    return doc_id


def ensure_indexed(filepath) -> str:
    """没建过就建，建过直接用。返回 doc_id（检索时用它做过滤条件）。"""
    path = _resolve(filepath)
    doc_id = _doc_id(path)
    if doc_id in _load_state():
        print(f"[rag] {path.name}：已有索引，直接复用")
        return doc_id
    return index_file(path)


def sample_index(filepath, step: int = 8) -> int:
    """图片型 PDF 的抽样索引：每 step 页 OCR 1 页，成本约 1/step。

    目的是让模型能大致定位「哪一章在哪一页」，精确内容仍靠 read_pdf 精读。
    返回写入的块数。
    """
    import time

    path = _resolve(filepath)
    doc_id = _doc_id(path)

    ocr_pages, total = scan_ocr_pages(str(path))
    indices = sorted(set(range(0, total, step)) | set(range(min(3, total))))
    print(f"[rag] {path.name}：抽样 OCR {len(indices)}/{total} 页，请稍等…")

    started = time.time()
    pages = extract_pages_with_ocr(str(path), indices)
    print(f"[rag] OCR 完成，耗时 {time.time() - started:.0f} 秒")

    collection = get_collection()
    model = get_model()

    ids, docs, metas = [], [], []
    for page_index, page_text in pages.items():
        page_no = page_index + 1
        for i, chunk in enumerate(split_text(page_text)):
            ids.append(f"{doc_id}::{page_no}::{i}")
            docs.append(chunk)
            metas.append({"source": doc_id, "file": path.name, "page": page_no})

    try:
        collection.delete(where={"source": doc_id})
    except Exception:
        pass

    if not docs:
        return 0

    vectors = model.encode(docs, normalize_embeddings=True, show_progress_bar=False)
    collection.add(ids=ids, embeddings=vectors.tolist(), documents=docs, metadatas=metas)

    state = _load_state()
    state[doc_id] = {
        "file": path.name,
        "chunks": len(docs),
        "image_ratio": round(ocr_pages / total, 2) if total else 0,
        "sampled": True,
    }
    _save_state(state)
    print(f"[rag] {path.name}：抽样索引 {len(indices)} 页 → {len(docs)} 块")
    return len(docs)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法： py -3.12 -m rag.embed 某论文.pdf")
    else:
        index_file(sys.argv[1])
