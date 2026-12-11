"""评测脚本：跑一组固定问题，输出可人工判定的结果表。

用法：
    py -3.12 eval.py "你的论文.pdf"
    py -3.12 eval.py "你的论文.pdf" 1 5      # 只跑第 1-5 题

输出：
    eval_result_<时间戳>.md   —— 逐题记录问题、回答、思考过程、自动检查结果
    终端打印自动检查的统计（人工判定请直接改 md 里的「判定」列）

注意：会真实调用 API，10 题约 2-5 分钟，花费约几角钱。
"""

import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from core.agent import run

CASES_FILE = Path(__file__).resolve().parent / "eval_cases.json"


def used_plotter(memory):
    count = 0
    for item in memory:
        for call in item.get("tool_calls") or []:
            if call["function"]["name"] == "plotter":
                count += 1
    return count


def used_any_tool(memory):
    return any(item.get("tool_calls") for item in memory)


def auto_check(rule, memory):
    """返回 (是否通过, 说明)；无规则时返回 (None, "")。"""
    if not rule:
        return None, ""

    plotters = used_plotter(memory)
    if rule == "no_plotter":
        return plotters == 0, f"调用 plotter {plotters} 次（应为 0）"
    if rule == "has_tool":
        return used_any_tool(memory), "未调用任何工具" if not used_any_tool(memory) else "已调用工具"
    if rule == "has_plotter_once":
        return plotters == 1, f"调用 plotter {plotters} 次（应为 1）"
    return None, ""


def extract_trace(memory):
    lines = []
    for item in memory:
        role = item.get("role")
        if role == "assistant":
            if item.get("content"):
                lines.append("思考：" + item["content"].replace("\n", " ")[:120])
            for call in item.get("tool_calls") or []:
                fn = call["function"]
                lines.append(f"调用：{fn['name']}({fn['arguments'][:80]})")
        elif role == "tool":
            text = (item.get("content") or "").replace("\n", " ")[:100]
            lines.append("结果：" + text)
    return lines


def main():
    if len(sys.argv) < 2:
        print('用法： py -3.12 eval.py "你的论文.pdf" [起始题号] [结束题号]')
        return

    pdf = str(Path(sys.argv[1]).expanduser().resolve())
    start = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    end = int(sys.argv[3]) if len(sys.argv) > 3 else 999

    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    cases = [c for c in cases if start <= c["id"] <= end]

    results = []
    for case in cases:
        print(f"[{case['id']}/{len(cases)}] {case['question'][:30]}…")
        prompt = f"当前文献路径：{pdf}。{case['question']}"

        began = time.time()
        try:
            answer, memory = run(prompt)
        except Exception as exc:
            answer, memory = f"运行异常：{type(exc).__name__}: {exc}", []
        elapsed = time.time() - began

        passed, note = auto_check(case.get("auto", ""), memory)
        results.append(
            {
                "case": case,
                "answer": answer,
                "trace": extract_trace(memory),
                "elapsed": elapsed,
                "auto_pass": passed,
                "auto_note": note,
            }
        )

    # ---------------- 输出 markdown ----------------
    out = Path(f"eval_result_{datetime.now():%Y%m%d_%H%M%S}.md")
    lines = ["# 评测结果", "", f"- 文档：`{pdf}`", f"- 时间：{datetime.now():%Y-%m-%d %H:%M}", ""]

    lines += ["## 汇总", "", "| # | 问题 | 自动检查 | 耗时 | 人工判定 |", "|---|---|---|---|---|"]
    for item in results:
        case = item["case"]
        mark = "—" if item["auto_pass"] is None else ("✅" if item["auto_pass"] else "❌")
        lines.append(
            f"| {case['id']} | {case['question']} | {mark} {item['auto_note']} "
            f"| {item['elapsed']:.0f}s |  |"
        )

    ok = sum(1 for i in results if i["auto_pass"] is True)
    bad = sum(1 for i in results if i["auto_pass"] is False)
    lines += ["", f"自动检查通过 {ok} 题，失败 {bad} 题，共 {len(results)} 题。", ""]

    lines += ["## 明细", ""]
    for item in results:
        case = item["case"]
        lines.append(f"### 第 {case['id']} 题：{case['question']}")
        lines.append("")
        lines.append(f"**期望**：{case['expect']}")
        lines.append("")
        lines.append("**回答**：")
        lines.append("")
        lines.append("> " + item["answer"].replace("\n", "\n> "))
        lines.append("")
        lines.append("<details><summary>思考过程</summary>")
        lines.append("")
        for line in item["trace"]:
            lines.append(f"- {line}")
        lines.append("")
        lines.append("</details>")
        lines.append("")

    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n完成，共 {len(results)} 题。自动检查：通过 {ok} / 失败 {bad}")
    print(f"结果已写入：{out}")
    print("打开该文件，在「人工判定」列填 ✅/❌ ，然后把通过率记下来。")


if __name__ == "__main__":
    main()
