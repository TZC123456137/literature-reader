"""对比「纯向量」和「混合检索」的命中率。

准备一个 search_ground_truth.json，写明每个问题应该命中哪几页：

    [
      {"question": "虚拟存储器的容量由什么决定", "pages": [57, 58]},
      {"question": "请求分页的缺页中断怎么处理", "pages": [61]}
    ]

页号从 1 开始，和你翻 PDF 看到的一致。

用法：
    py -3.12 compare_search.py "论文.pdf"          # 默认取前 3 条
    py -3.12 compare_search.py "论文.pdf" 5        # 取前 5 条

输出：每题在两种模式下的命中情况 + 总命中率对比。
"""

import json
import sys
from pathlib import Path

from rag.embed import ensure_indexed
from rag.search import retrieve

TRUTH_FILE = Path(__file__).resolve().parent / "search_ground_truth.json"

TEMPLATE = """[
  {"question": "在这里写一个你确定答案在哪一页的问题", "pages": [12]},
  {"question": "再写一个，比如某个术语的解释", "pages": [34, 35]}
]"""


def load_truth():
    if not TRUTH_FILE.exists():
        TRUTH_FILE.write_text(TEMPLATE, encoding="utf-8")
        print(f"没有找到 {TRUTH_FILE.name}，已生成模板。")
        print("请按你的论文填写「问题 + 正确页码」，然后重新运行。")
        return None
    try:
        data = json.loads(TRUTH_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"{TRUTH_FILE.name} 解析失败：{e}")
        return None
    if not isinstance(data, list) or not data:
        print("文件内容应该是一个非空数组。")
        return None
    return data


def hit_at_k(hits, expect_pages):
    got = {meta.get("page") for _, meta in hits}
    return bool(got & set(expect_pages))


def main():
    if len(sys.argv) < 2:
        print('用法： py -3.12 compare_search.py "论文.pdf" [题目数量]')
        return

    pdf = str(Path(sys.argv[1]).expanduser().resolve())
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 3

    truth = load_truth()
    if not truth:
        return
    truth = truth[:limit]

    print(f"文档：{Path(pdf).name}")
    print(f"共 {len(truth)} 道题，对比 纯向量 vs 混合检索（top3）\n")

    doc_id = ensure_indexed(pdf)

    rows = []
    vec_hits = mix_hits = 0
    for i, item in enumerate(truth, 1):
        question = item["question"]
        pages = item["pages"]

        vec = retrieve(question, doc_id, top_k=3, mode="vector")
        mix = retrieve(question, doc_id, top_k=3, mode="hybrid")

        vec_ok = hit_at_k(vec, pages)
        mix_ok = hit_at_k(mix, pages)
        vec_hits += vec_ok
        mix_hits += mix_ok

        rows.append((i, question, pages, vec_ok, mix_ok,
                     sorted({m["page"] for _, m in vec}),
                     sorted({m["page"] for _, m in mix})))

    print(f"{'#':<3}{'问题':<34}{'正确页':<10}{'纯向量':<8}{'混合':<8}")
    print("-" * 76)
    for i, question, pages, vec_ok, mix_ok, vec_got, mix_got in rows:
        q = question if len(question) <= 16 else question[:15] + "…"
        print(
            f"{i:<3}{q:<34}{str(pages):<10}"
            f"{'✅' if vec_ok else '❌ '}{str(vec_got):<12}   "
            f"{'✅' if mix_ok else '❌ '}{mix_got}"
        )

    print("-" * 76)
    n = len(rows)
    print(f"纯向量 命中率：{vec_hits}/{n} = {vec_hits / n:.0%}")
    print(f"混合检索 命中率：{mix_hits}/{n} = {mix_hits / n:.0%}")
    print()
    if mix_hits > vec_hits:
        print(f"结论：混合检索比纯向量多命中 {mix_hits - vec_hits} 题。")
    elif mix_hits < vec_hits:
        print(f"结论：这一组题上纯向量更好，多命中 {vec_hits - mix_hits} 题——值得检查关键词权重。")
    else:
        print("结论：两者在这组题上持平。样本太少或题目太简单，可以加题再看。")


if __name__ == "__main__":
    main()
