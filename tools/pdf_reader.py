import hashlib
import json
import re

import pymupdf

from .paths import OCR_CACHE_DIR

OCR_DPI = 120          # 幻灯片/教材够用，越小越快；小字号扫描件可调到 150–200
OCR_MIN_CHARS = 50     # 一页文字少于这个数，才考虑 OCR
OCR_MAX_CHARS = 300    # 有图片且文字少于这个数，也走 OCR（PPT 导出的典型特征）
MAX_READ_PAGES = 6     # 一次最多读几页：图片页每页要 OCR，不设上限会很慢

# 改了 OCR 逻辑（dpi、判断条件、引擎）就把版本号 +1，旧缓存自动作废
OCR_CACHE_VERSION = "v4"

_ocr_engine = None
_ocr_failed = False
_page_cache = {}       # 文件哈希 -> {页号: 文本}


def _hash_file(path) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _cache_path(fingerprint: str):
    return OCR_CACHE_DIR / f"{fingerprint}_{OCR_CACHE_VERSION}.json"


def _cache_for(fingerprint: str) -> dict:
    if fingerprint in _page_cache:
        return _page_cache[fingerprint]
    data = {}
    path = _cache_path(fingerprint)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    _page_cache[fingerprint] = data
    return data


def _flush_cache(fingerprint: str) -> None:
    data = _page_cache.get(fingerprint)
    if not data:
        return
    try:
        OCR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _cache_path(fingerprint).write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:
        pass


def needs_ocr(page) -> bool:
    """这一页是否要靠 OCR：文字太少，或者版面以图片为主。"""
    plain = page.get_text().strip()
    has_images = bool(page.get_images())
    return not (len(plain) >= OCR_MIN_CHARS and not (has_images and len(plain) < OCR_MAX_CHARS))


def _ocr_page(page) -> str:
    """把一页渲染成图片再识别。引擎不可用时返回空字符串，不影响文字版 PDF。"""
    global _ocr_engine, _ocr_failed

    if _ocr_failed:
        return ""

    if _ocr_engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except Exception:
            _ocr_failed = True
            print(
                "[ocr] 没装 OCR 引擎，图片型 PDF 读不了。"
                "安装：py -3.12 -m pip install rapidocr-onnxruntime"
            )
            return ""
        try:
            _ocr_engine = RapidOCR()
        except Exception as e:
            _ocr_failed = True
            print(f"[ocr] 引擎初始化失败：{e}")
            return ""

    import numpy as np

    pix = page.get_pixmap(dpi=OCR_DPI)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 4:  # RGBA → RGB
        img = img[:, :, :3]

    try:
        result, _ = _ocr_engine(img)
    except Exception as e:
        print(f"[ocr] 识别失败：{e}")
        return ""

    if not result:
        return ""
    return "\n".join(item[1] for item in result)


def _page_text(page, fingerprint, index) -> str:
    """取一页文本：有文字层就直接用，没有才 OCR（结果按「文件+页号」缓存）。"""
    text = page.get_text()
    if not needs_ocr(page):
        return text

    cache = _cache_for(fingerprint)
    key = str(index)
    if key in cache:
        return cache[key]

    print(f"[ocr] 第 {index + 1} 页")
    ocr_text = _ocr_page(page)
    result = ocr_text if len(ocr_text.strip()) > len(text.strip()) else text
    cache[key] = result
    return result


def extract_pages(filepath: str, indices=None) -> dict:
    """返回 {页号: 文本}，页号从 0 开始。**只读文字层，不做 OCR**。

    索引走这条路——图片页会返回很短的页眉文字，
    所以索引只适合文字版 PDF，图片型会在 rag 那边被标记出来。
    """
    with pymupdf.open(filepath) as doc:
        if doc.needs_pass:
            raise ValueError("PDF 已加密，需要密码")
        total = len(doc)
        wanted = list(indices) if indices is not None else list(range(total))
        return {i: doc[i].get_text() for i in wanted}


def extract_pages_with_ocr(filepath: str, indices=None) -> dict:
    """带 OCR 的抽取：图片页会真的识别。给图片型 PDF 建"抽样索引"时用。

    比 extract_pages 慢得多（每页 1–3 秒），所以只传需要的页号。
    """
    with pymupdf.open(filepath) as doc:
        if doc.needs_pass:
            raise ValueError("PDF 已加密，需要密码")
        total = len(doc)
        wanted = list(indices) if indices is not None else list(range(total))

        fingerprint = _hash_file(filepath)
        pages = {}
        for i in wanted:
            pages[i] = _page_text(doc[i], fingerprint, i)
        _flush_cache(fingerprint)
        return pages


def scan_ocr_pages(filepath: str) -> tuple[int, int]:
    """返回 (需要 OCR 的页数, 总页数)。很快，只读文字层和图片数量。"""
    with pymupdf.open(filepath) as doc:
        if doc.needs_pass:
            raise ValueError("PDF 已加密，需要密码")
        need = sum(1 for page in doc if needs_ocr(page))
        return need, len(doc)


def read_pdf(filepath: str) -> str:
    """读取 PDF 正文。文字层优先，图片页自动走 OCR。

    输入可以是 "路径"，也可以是 "路径|页码"（页码形如 1-5 或 2,4-6）。
    """
    full_text = ""
    try:
        path, _, pages = filepath.partition("|")
        path = path.strip()

        with pymupdf.open(path) as doc:
            total = len(doc)
            wanted = list(range(total))

            if pages.strip():
                picked = []
                for part in pages.replace("，", ",").split(","):
                    part = part.strip()
                    if not part:
                        continue
                    if "-" in part:
                        a, b = part.split("-", 1)
                        picked.extend(range(int(a) - 1, int(b)))
                    else:
                        picked.append(int(part) - 1)
                wanted = [i for i in picked if 0 <= i < total]
                if not wanted:
                    return f"读取失败:页码「{pages.strip()}」超出范围，该 PDF 共 {total} 页（页码从 1 开始）"

            fingerprint = _hash_file(path)
            stop_page = None
            read_pages = 0
            for i in wanted:
                page_text = _page_text(doc[i], fingerprint, i)
                if not page_text:
                    continue
                full_text += page_text + "\n"
                read_pages += 1
                # 页数够了、或字数够了就停：图片页每页字很少，只卡字数会读几十页
                if read_pages >= MAX_READ_PAGES or len(full_text) > 8000:
                    stop_page = i
                    break
            _flush_cache(fingerprint)

        clean_text = re.sub(r"[ \t]+", " ", full_text)
        clean_text = re.sub(r"\n{3,}", "\n\n", clean_text).strip()

        if not clean_text:
            return (
                "读取失败:这几页没有提取到文字，OCR 也没识别出来。"
                "可能是纯图片页，或 OCR 引擎没装（py -3.12 -m pip install rapidocr-onnxruntime）"
            )

        if stop_page is not None:
            clean_text = clean_text[:8000]
            nxt = stop_page + 2
            if nxt > total:
                clean_text += "\n...[已读到最后一页，没有后续内容了]"
            else:
                clean_text += (
                    f"\n...[本次只读到第 {stop_page + 1} 页。"
                    f"如需后续内容请读取 {path}|{nxt}-{nxt + 4}]"
                )
        return clean_text
    except Exception as e:
        return f"读取失败:{str(e)}"
