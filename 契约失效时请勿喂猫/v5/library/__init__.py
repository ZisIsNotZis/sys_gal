"""库：可复用的常识。导入即登记（渲染与规则各登记一次）。"""

from __future__ import annotations

from . import concepts as _concepts  # noqa: F401  规则在导入时登记
from . import adviser as _adviser  # noqa: F401  有限咨询及私密状态渲染
from . import gesture as _gesture  # noqa: F401  可观察的外显手势
from . import scene_presence as _scene_presence  # noqa: F401  自主离场与返场
from . import consumption as _consumption  # noqa: F401  有限单份食饮
from . import preparation as _preparation  # noqa: F401  有限单份食材的实际准备
from . import introduction as _introduction  # noqa: F401  显式自报称呼
from . import reflection as _reflection  # noqa: F401  私人立场的规则
from . import recollection as _recollection  # noqa: F401  私人旧经历检索
from . import institutions as _institutions  # noqa: F401
from . import renderers as _renderers  # noqa: F401  状态渲染在导入时登记
from .institutions import EFFECTS  # noqa: F401
from .stocktake import Reading, stocktake  # noqa: F401

__all__ = ["EFFECTS", "Reading", "stocktake"]
