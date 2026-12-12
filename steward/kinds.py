"""类别表：每份产物归入一个类别，并带一句人话说明。

说明要短到能放进表格的一格，同时让不关心实现的人一眼看懂"这是什么、能不能动"。
"""

from collections import OrderedDict

# kind -> (标签, 一句说明)
KINDS = OrderedDict(
    [
        ("cache", ("缓存/索引", "可重建")),
        ("logs", ("日志", "仅排障用")),
        ("session", ("会话记录", "对话历史")),
        ("config", ("配置/状态", "含设置或数据库")),
        ("memory", ("记忆", "会注入新会话")),
        ("instruction", ("注入口", "自动进上下文")),
        ("skill", ("技能", "自动进上下文")),
        ("credential", ("凭据", "含密钥，勿动")),
        ("workspace_doc", ("文档", "项目说明")),
        ("workspace_script", ("脚本/代码", "项目代码")),
        ("workspace_temp", ("临时文件", "一次性产物")),
        ("workspace_other", ("工作区文件", "未细分")),
        ("runtime", ("运行时", "安装资源")),
        ("unknown", ("未知", "未识别")),
    ]
)

UNKNOWN = "unknown"

# 这些类别永远不该被建议清理。
PROTECTED_KINDS = frozenset(
    ("memory", "instruction", "skill", "credential", "config", "session", "runtime")
)

# 这些类别本身就是一次性产物，算一条"可清"证据。
DISPOSABLE_KINDS = frozenset(("cache", "logs", "workspace_temp"))

# 超过这些天数未修改，算一条"过期"证据。没列出的类别不按时间判过期。
RETENTION_DAYS = {
    "cache": 30,
    "logs": 30,
    "session": 180,
    "workspace_temp": 30,
    "workspace_doc": 90,
    "workspace_script": 120,
}

# 尺寸异常巨大的注入口阈值（字节）。
HUGE_INJECTION_BYTES = 20 * 1024


def label(kind):
    return KINDS.get(kind, KINDS[UNKNOWN])[0]


def describe(kind):
    return KINDS.get(kind, KINDS[UNKNOWN])[1]


def display(kind):
    """表格里的一格：标签（说明）。"""
    return "%s（%s）" % (label(kind), describe(kind))
