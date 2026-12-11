"""在「当前这一篇」PDF 内部检索。

两种模式：
    vector  —— 纯向量相似度（原方案）
    hybrid  —— 向量 + 关键词，用 RRF 融合（默认）

为什么要混合：中文文献里的专有名词（VOCs、LCDA、请求分页）经常是"字面命中但语义不近"，
纯向量会漏掉；反过来，问"这个方法有啥缺点"这种口语化问题时，关键词又完全没用。
两条路融合后，两类问题都能覆盖。
"""

import re
import sys

import chromadb

from rag.embed import CHROMA_DIR, COLLECTION_NAME, _load_state, ensure_indexed, get_model

RRF_K = 60  # RRF 的标准平滑常数，越大越弱化头部排名的影响


def _terms(query: str) -> list[str]:
    """把查询切成关键词：英文按单词，中文按二元组（bigram）。"""
    terms = [w.lower() for w in re.findall(r"[A-Za-z0-9_]+", query)]
    for seg in re.findall(r"[\u4e00-\u9fff]+", query):
        if len(seg) == 1:
            terms.append(seg)
        else:
            terms.extend(seg[i : i + 2] for i in range(len(seg) - 1))
    return terms


def _keyword_scores(terms: list[str], documents: list[str]) -> list[float]:
    """每段的命中密度：命中次数总和 / 关键词数量。"""
    if not terms:
        return [0.0] * len(documents)
    scores = []
    for text in documents:
        hit = sum(text.count(t) for t in terms)
        scores.append(hit / len(terms))
    return scores


def retrieve(query: str, doc_id: str, top_k: int = 4, mode: str = "hybrid"):
    """返回 [(文本, 元数据)]，按相关度排序。"""
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    collection = client.get_or_create_collection(COLLECTION_NAME)

    data = collection.get(where={"source": doc_id})
    documents = data.get("documents") or []
    metadatas = data.get("metadatas") or []
    if not documents:
        return []

    # ---- 向量排名 ----
    vector = get_model().encode([query], normalize_embeddings=True)[0]
    n = min(len(documents), max(top_k * 4, 20))
    result = collection.query(
        query_embeddings=[vector.tolist()], n_results=n, where={"source": doc_id}
    )
    vector_order = result["ids"][0]
    index_of = {doc_id_: i for i, doc_id_ in enumerate(data["ids"])}

    if mode == "vector":
        picks = [index_of[i] for i in vector_order if i in index_of][:top_k]
        return [(documents[i], metadatas[i]) for i in picks]

    # ---- 关键词排名 ----
    terms = _terms(query)
    kw_scores = _keyword_scores(terms, documents)
    keyword_order = sorted(range(len(documents)), key=lambda i: -kw_scores[i])
    keyword_order = [i for i in keyword_order if kw_scores[i] > 0]

    # ---- RRF 融合 ----
    fused: dict[int, float] = {}
    for rank, idx in enumerate(vector_order):
        if idx in index_of:
            pos = index_of[idx]
            fused[pos] = fused.get(pos, 0.0) + 1.0 / (RRF_K + rank + 1)
    for rank, pos in enumerate(keyword_order):
        fused[pos] = fused.get(pos, 0.0) + 1.0 / (RRF_K + rank + 1)

    best = sorted(fused.items(), key=lambda kv: -kv[1])[:top_k]
    return [(documents[i], metadatas[i]) for i, _ in best]


def search(query: str, filepath: str, top_k: int = 4, mode: str = "hybrid") -> str:
    """只在这一个文件里找，不会跨文档。返回带「页码」的原文片段。"""
    if not query or not query.strip():
        return "错误：检索内容为空。"

    try:
        doc_id = ensure_indexed(filepath)  # 已建过就直接复用，不重建
    except Exception as e:
        return f"错误：索引失败 —— {type(e).__name__}: {e}"

    # 图片型 PDF 没有文字层，正常索引是空的
    info = _load_state().get(doc_id, {})
    if info.get("chunks", 0) == 0:
        return (
            "这篇 PDF 没有文字层（图片型），普通索引是空的，语义检索不可用。"
            "两条路：① 用 read_pdf 指定页码读取，参数写成「路径|起始页-结束页」，例如 D:/a.pdf|45-48；"
            "② 让用户在前端点「为图片型 PDF 建抽样索引」，之后就能按内容大致定位页码。"
        )

    try:
        hits = retrieve(query, doc_id, top_k=top_k, mode=mode)
    except Exception as e:
        return f"错误：检索失败 —— {type(e).__name__}: {e}"

    if not hits:
        return "没有检索到相关内容。"

    blocks = [f"【第 {meta['page']} 页】\n{text}" for text, meta in hits]
    return "\n\n".join(blocks)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print('用法： py -3.12 -m rag.search 某论文.pdf "要找的内容" [vector|hybrid]')
    else:
        mode = sys.argv[3] if len(sys.argv) > 3 else "hybrid"
        print(search(sys.argv[2], sys.argv[1], mode=mode))
