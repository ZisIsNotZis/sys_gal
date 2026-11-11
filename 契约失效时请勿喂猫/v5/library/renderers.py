"""库：状态键的渲染。

每个状态键都必须在这里登记。登记为 `None` 表示它不产生可见文字：
它是物性，改变的是"能做什么"，不是"看见什么"。
"""

from __future__ import annotations

from typing import Any
from collections import Counter

from engine.render import register_state_renderer


INK = {"ink": "墨水字迹", "graphite": "铅笔字迹", "printed": "印刷"}


def _marks_glance(value) -> str:
    return "上面有字" if value else ""


def _marks_detail(value) -> str:
    if not value:
        return ""
    materials = Counter(INK.get(m.get("ink", ""), "材料未辨明的字迹") for m in value)
    return f"纸面字迹共 {len(value)} 条：" + "、".join(
        f"{material} {count} 条" for material, count in materials.items())


def _register_all() -> None:
    # 一眼看得见"有字"，凑近看得见"几笔、什么墨"，只有"读"才得到内容。
    register_state_renderer("marks", _marks_glance, _marks_detail)
    register_state_renderer("smudge", None, lambda v: "纸面上有擦过的痕迹" if v else "")
    register_state_renderer("imprint", None, lambda v: "背面有复写纸压出来的印子" if v else "")
    register_state_renderer("locked", lambda v: "锁着" if v else "")
    register_state_renderer("implement",
                            lambda v: "写墨水字的" if v == "ink" else "写铅笔字的")
    register_state_renderer("address_book", None)  # 本人听到的称呼，不是公开身份事实
    register_state_renderer("hand", None)        # 一个人的字形：看不见，只能被认得出来
    register_state_renderer("opens", None)       # 这把钥匙能开什么
    register_state_renderer("accepts", None)     # 这个面能接受什么手段
    register_state_renderer("copies", None)      # 复写纸
    register_state_renderer("erases", None)      # 橡皮
    register_state_renderer("closed", lambda v: "封着口" if v else "开着口")
    register_state_renderer("door", lambda v: "门关着" if v == "closed" else "门开着")
    register_state_renderer("egress_blocked", None)  # 显式封闭内侧；须尝试开门才确认
    register_state_renderer("portable", None)
    register_state_renderer("surface", lambda v: "可放置物品的表面" if v is True else "")
    register_state_renderer("silhouette", lambda v: "玻璃后面有个人影" if v else "")
    register_state_renderer("presence", None)
    register_state_renderer("institution", None)  # 制度身份：改变能做什么，不是看见什么
    register_state_renderer("records", None)      # 登记本：能往上记一行
    register_state_renderer("count", None)        # 份数：只有数过才知道
    register_state_renderer("line_to", None)      # 电话接通的是谁：看不见，只在通话里存在


_register_all()
