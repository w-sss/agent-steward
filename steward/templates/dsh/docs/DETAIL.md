# Steward 会话登记

每轮结束（`turn/end`）后，在后台执行一次：

```
python -X utf8 -m steward autoregister --quiet --window 7200
```

它只做三件事：

1. 找出最近 2 小时内改动过的会话（DSH 与 Claude Code）；
2. 跳过已经登记过、且会话文件没有新改动的会话；
3. 对新的会话算一遍"碰过哪些项目文件"，把一行记录追加到 steward 的扫描历史。

失败的登记会被吞掉，只影响周报覆盖面，不影响当前会话。

## 配置（profile 的 `cordis.patch.yml`）

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `projectDir` | 空（用进程工作目录） | `python -m steward` 在哪个目录下运行 |
| `python` | `python` | Python 可执行文件 |
| `windowSeconds` | `7200` | 只看最近多少秒内改动过的会话 |
| `debounceSeconds` | `20` | 两轮之间至少间隔多久才再跑一次 |

也可以用环境变量 `STEWARD_PYTHON`、`STEWARD_HOME` 覆盖。

## 验证

安装后跑一轮对话，然后：

```
python -m steward weekly
```

"窗口内扫描次数"应该增加；`~/.steward/history/scans.jsonl`（或退回的临时目录）里会多出 `"scope": "session"` 的记录。
