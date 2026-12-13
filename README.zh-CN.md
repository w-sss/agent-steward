# steward

[English](README.md) | **简体中文**

一个跨 agent 的资料管家，管的是 AI 编码 agent 留在磁盘上的那些东西。

你的 agent 每天都在留痕迹：会话记录、插件缓存、日志、一次性的临时脚本，还有每次新会话都会默默继承的 `AGENTS.md` / `CLAUDE.md`。它们一天天变多；没人会挨个打开文件夹去看里面有什么，而手动删除又让人心里没底，于是往往就一直堆着。

`steward` 替你看。它扫描一个项目、某个 agent 的家目录、或一次会话碰过的文件；给每份产物一个带证据的裁定；让你按簇拍板；决定清掉的东西进隔离区，而不是直接删除。

## 它能做什么

- **扫描**：项目目录、agent 家目录（`~/.dsh`、`~/.codex`、`~/.claude` 等），或一次会话碰过的文件。
- **给每份文件定罪**：`可清` / `保留` / `未知` 三态，不猜——`未知` 一律不动。
- **按簇分组**：一个缓存目录、一组过期日志、一堆重复下载，算一簇；你按簇做一次决定，而不是逐个文件点。
- **起草、执行、还原与删除**：`apply` 把文件移进隔离区；`restore` 原位放回；也可在交互页面对单个隔离计划逐份确认永久删除。
- **周报**：这周变了什么、什么还挂着、先清哪一簇最值（`steward weekly`，加 `--live` 先复扫再汇总）。
- **会话结束自动登记**：DSH 插件和 Claude Code 的 `SessionEnd` 钩子，静默记录每次会话读写过哪些文件。
- **沉淀**：把完成的任务写进 Obsidian 笔记库，先判定"真源还是残留"，再决定要不要搬。
- **机器级盘点**：一次扫完所有 agent 家目录和你指定的项目，按可清空间排序。

## 快速开始

```bash
pip install .            # 或 pipx install .
steward scan --workspace .          # 只读报告
steward ui --workspace .            # 打开本机交互页面
steward plan --select 3,7-12        # 起草清理计划
steward apply <计划文件> --yes      # 移入隔离区（不是删除）
steward restore <计划文件> --yes    # 原样放回
```

也可以直接从源码目录跑：

```bash
python -m steward scan --workspace .
```

### 当成 skill 用

`steward init --skill` 会把 `SKILL.md` 拷进 `~/.claude/skills/steward/` 和
`~/.dsh/skills/steward/`。之后新会话会自己发现它：agent 知道什么时候该扫、先给计划、
在你点头之前不会执行 `apply`。

## 命令一览

| 命令 | 作用 |
| --- | --- |
| `steward scan --workspace 路径` | 扫描项目目录（默认当前目录） |
| `steward scan --agent 名字` | 扫描某个 agent 的家目录 |
| `steward scan --session ID` | 扫描一次会话碰过的文件 |
| `steward plan --select 3,7-12` | 对扫描结果里的编号起草只读计划 |
| `steward apply 计划 --yes` | 把计划里的文件移入隔离区 |
| `steward restore 计划 --yes` | 从隔离区原位放回 |
| `steward weekly [--live]` | 最近 7 天扫描历史的周报 |
| `steward register --session ID` | 登记一次会话碰过的文件（钩子调用） |
| `steward sediment --select 3,7 --note "为什么值得留"` | 把完成的任务沉淀进 Obsidian 笔记库 |
| `steward audit` | 机器级盘点：所有 agent 家目录与项目 |
| `steward ui --workspace .` | 交互页面：按簇检查、预览计划、隔离与还原 |
| `steward report --open` | 生成自包含 HTML 报告：体积、注入口、隔离区、下一步 |
| `steward quarantine` | 隔离区里有什么，以及每个计划对应的还原命令 |
| `steward` / `steward guide` | 一分钟导览：它做什么、边界在哪 |
| `steward init --dsh --claude --skill` | 安装 DSH 插件、Claude Code 钩子与 agent skill |

`report` 的范围由你选：`--workspace <目录>` 只看一个项目，`--agent <名字>`（可重复）看该 agent 的家目录加当前目录，`--session <id>` 只看一次会话碰过的文件；都不给就扫所有 agent 家目录加当前目录，当前目录恰好是家目录时自动跳过。

`steward ui` 会在 `127.0.0.1` 启动交互页面并打开浏览器；按 Ctrl+C 关闭。页面支持项目、agent、会话三种扫描范围，可筛选产物、按簇起草计划，并在单独确认后移入隔离区或还原。隔离区可按 agent 或项目查找计划；文件清单可打开所在位置，方便检查原件或隔离副本。页面也会解释裁定证据和簇的含义。服务只在当前进程运行期间可用，不连接外网，也不会向浏览器展示或发送产物正文；疑似凭据只显示路径。加 `--no-open` 可跳过自动打开浏览器。

所有命令都接受 `--state-dir`（默认 `~/.steward`；家目录不可写时自动退到系统临时目录）。

## 安全模型

- **不自动删除。** `apply` 只把文件移进 `~/.steward/quarantine` 并写清单；需要永久释放空间时，可在交互页面检查单个计划、输入计划编号并确认删除。计划与清单保留，已删除副本无法恢复。
- **`未知` 是一种稳定状态。** 一份文件至少要有两条独立证据，才可能被判为可清。
- **受保护类别永不可清**：凭据（不读内容）、记忆、指令文件、会话记录、git 已跟踪的文件、7 天内修改过的东西。
- **一个簇一次决定**，证据就印在旁边。

## 支持的 agent

`codex`、`claude`、`dsh`、`copilot`、`cursor`、`gemini`、`aider`、`continue`、`qoder`、`lingma`、`cc-switch`、`zcode`、`windsurf`。不认识的目录如实报告，不猜。

## 环境要求

- Python 3.8+
- 不依赖任何第三方库。
- 解析 DSH 会话需要 `zstd`；steward 会依次找 `libzstd`、系统 `zstd`、.NET 客户端自带的那份、或 `pip install zstandard`。

## 许可证

MIT，见 [LICENSE](LICENSE)。
