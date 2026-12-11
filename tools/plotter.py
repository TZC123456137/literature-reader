import io
import json
import re
import uuid
from datetime import datetime

import matplotlib

matplotlib.use("Agg")  # 没有显示器，必须在 import pyplot 之前设置
import matplotlib.pyplot as plt

plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

# 图片只留在内存里，不写磁盘。key → PNG 字节
_IMAGE_CACHE = {}
MAX_CACHED_IMAGES = 10


def get_image(key):
    """前端用：按 key 取回图片字节。取不到返回 None。"""
    return _IMAGE_CACHE.get(key)


def plotter(tree) -> str:
    """把思维导图结构画成 PNG。

    输入形如：
        {"name": "主题", "children": [{"name": "分支", "children": [{"name": "要点"}]}]}
    也可以传 JSON 字符串，内部会先解析。
    """
    try:
        if isinstance(tree, str):
            tree = json.loads(tree)
        if not isinstance(tree, dict) or not tree.get("name"):
            return '绘制失败:输入必须是 {"name": ..., "children": [...]} 形式的结构'

        # 1) 摊平成节点表，限制 3 层、每个父节点最多 5 个分支
        nodes = []
        queue = [(tree, -1, 0)]
        while queue:
            raw, parent, depth = queue.pop(0)
            if not isinstance(raw, dict) or not str(raw.get("name", "")).strip():
                continue
            if parent >= 0 and len(nodes[parent]["children"]) >= 5:
                continue
            index = len(nodes)
            nodes.append(
                {
                    "name": str(raw["name"]).strip(),
                    "parent": parent,
                    "children": [],
                    "depth": depth,
                }
            )
            if parent >= 0:
                nodes[parent]["children"].append(index)
            if depth < 2:
                for child in raw.get("children") or []:
                    queue.append((child, index, depth + 1))

        # 2) 横向树布局：每个叶子独占一行，父节点落在子节点的中间高度
        #    这样同一层的节点永远不会上下重叠
        y_of = [0.0] * len(nodes)
        slot = 0
        for i, node in enumerate(nodes):
            if not node["children"]:
                y_of[i] = float(slot)
                slot += 1
        for i in range(len(nodes) - 1, -1, -1):
            kids = nodes[i]["children"]
            if kids:
                ys = [y_of[k] for k in kids]
                y_of[i] = (min(ys) + max(ys)) / 2

        leaf_count = max(1, slot)
        positions = [(node["depth"] * 1.0, y_of[i]) for i, node in enumerate(nodes)]

        fig, ax = plt.subplots(figsize=(12, max(6.0, 0.55 * leaf_count)))

        # 3) 连线：先横后竖的折线，像目录树
        for i, node in enumerate(nodes):
            if node["parent"] < 0:
                continue
            x1, y1 = positions[node["parent"]]
            x2, y2 = positions[i]
            mid = (x1 + x2) / 2
            ax.plot(
                [x1, mid, mid, x2],
                [y1, y1, y2, y2],
                color="#cbd5e1",
                linewidth=1.2,
                zorder=1,
                solid_capstyle="round",
            )

        # 4) 节点：圆点 + 文字。文字用「点」为单位偏移，不受坐标轴拉伸影响
        for i, node in enumerate(nodes):
            x, y = positions[i]
            depth = node["depth"]

            # 换行时不拆开连续的英文/数字："PT-OTC政策…" 不能在 PT- 处断
            width = 12 if depth == 0 else 14
            units = re.findall(r"[A-Za-z0-9._%+\-/]+|\s+|.", node["name"])
            parts, line = [], ""
            for unit in units:
                if len(line) + len(unit) <= width:
                    line += unit
                else:
                    if line.strip():
                        parts.append(line)
                    while len(unit) > width:  # 单个超长英文词才硬切
                        parts.append(unit[:width])
                        unit = unit[width:]
                    line = unit
            if line.strip():
                parts.append(line)

            parts = [p.strip() for p in parts if p.strip()] or [node["name"]]
            if len(parts) > 3:  # 只有超过 3 行才省略
                parts = parts[:3]
                parts[-1] = parts[-1][: width - 1] + "…"
            label = "\n".join(parts)

            ax.plot([x], [y], marker="o", markersize=3.5, color="#94a3b8", zorder=2)

            if depth == 0:
                ax.annotate(
                    label, (x, y), xytext=(-12, 0), textcoords="offset points",
                    ha="right", va="center", multialignment="center",
                    fontsize=13, color="white", zorder=3,
                    bbox={"boxstyle": "round,pad=0.5", "facecolor": "#2b3a55", "edgecolor": "none"},
                )
            else:
                edge = "#4a6fa5" if depth == 1 else "#7f9cc0"
                ax.annotate(
                    label, (x, y), xytext=(12, 0), textcoords="offset points",
                    ha="left", va="center", multialignment="left",
                    fontsize=10 if depth == 1 else 9,
                    color="#1f2a37", zorder=3,
                    bbox={
                        "boxstyle": "round,pad=0.35",
                        "facecolor": "white",
                        "edgecolor": edge,
                        "linewidth": 1.2,
                    },
                )

        # 5) 坐标范围：y 用降序，让第一个分支显示在最上面
        ax.set_xlim(-1.2, 2.9)
        ax.set_ylim(leaf_count - 0.2, -0.9)
        ax.axis("off")

        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", dpi=150, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        png = buffer.getvalue()

        key = f"mindmap_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}"
        _IMAGE_CACHE[key] = png
        while len(_IMAGE_CACHE) > MAX_CACHED_IMAGES:  # 只留最近几张，别把内存撑爆
            _IMAGE_CACHE.pop(next(iter(_IMAGE_CACHE)))

        return f"绘制成功:{key}"
    except Exception as e:
        return f"绘制失败:{str(e)}"
