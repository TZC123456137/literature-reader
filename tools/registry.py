from .pdf_reader import read_pdf
from .plotter import plotter


def search_in_doc(query, filepath):
    """在当前这一篇 PDF 内部检索相关段落。

    延迟导入：rag 会拉起 sentence-transformers 和 torch，几秒钟起步，
    放在这里导入会让每次 import tools 都变慢。
    """
    from rag.search import search

    return search(query, filepath)


class Tool:
    def __init__(self, name, function, description, parameters):
        self.name = name
        self.function = function
        self.description = description
        self.parameters = parameters

    def schema(self):
        """转成 function calling 需要的 tools 格式。"""
        properties = {
            key: {"type": spec["type"], "description": spec["description"]}
            for key, spec in self.parameters.items()
        }
        required = [
            key for key, spec in self.parameters.items() if spec.get("required", True)
        ]
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                },
            },
        }


Tools = {
    "read_pdf": Tool(
        name="read_pdf",
        function=read_pdf,
        description=(
            "读取 PDF 正文文字。文字版直接取；图片型会自动 OCR，每页 1–3 秒，"
            "所以一次最多读 6 页，超出会截断，此时用「路径|页码」继续读后续。"
            "失败时返回以「读取失败:」开头的说明。"
        ),
        parameters={
            "filepath": {
                "type": "string",
                "description": 'PDF 文件路径；要读指定页写成「路径|页码」，例如 D:/a.pdf|6-10',
            },
        },
    ),
    "plotter": Tool(
        name="plotter",
        function=plotter,
        description=(
            "把内容画成思维导图，返回图片标识。"
            "**只有用户明确要求画思维导图时才调用**，不要主动调用。"
            "节点要写概括性短语（10–15 字），不要照抄原文的例子、页码、具体数值；"
            "一级分支 2–4 个，每支下 2–4 个要点。"
            "失败时返回以「绘制失败:」开头的说明。"
        ),
        parameters={
            "tree": {
                "type": "object",
                "description": (
                    '思维导图的层级结构，形如 '
                    '{"name":"主题","children":[{"name":"分支","children":[{"name":"要点"}]}]}；'
                    "最多 3 层，每个分支最多 5 个，每个节点名称不超过 20 字"
                ),
            },
        },
    ),
    "search_in_doc": Tool(
        name="search_in_doc",
        function=search_in_doc,
        description=(
            "在当前这一篇 PDF 内部按语义检索相关段落，返回原文片段和页码。"
            "要定位某段内容、或文章太长一次读不完时用它；"
            "返回的页码可以再用 read_pdf 精读。"
            "图片型 PDF 没有文字层，用不了，会提示改用 read_pdf。"
        ),
        parameters={
            "query": {
                "type": "string",
                "description": "要查找的内容，用自然语言描述即可",
            },
            "filepath": {
                "type": "string",
                "description": "当前 PDF 的文件路径（只要路径，不要带「|页码」）",
            },
        },
    ),
}
