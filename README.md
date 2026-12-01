# MeoW Agent Skill

让 Agent 通过 MeoW 发送可回复的任务通知。你可以在 App 里点击「回复 Agent」，把下一步指令发回发出通知的会话。

## 运行原理

```mermaid
sequenceDiagram
    accTitle: MeoW 回复 Agent 的流程
    accDescr: Agent 发出通知后定时拉取。取回手机回复后暂停拉取，在原会话继续处理。若用户勾选完成通知，Agent 在任务完成后发送下一条可回复通知，确认成功才恢复拉取。
    participant A as Agent 原会话
    participant M as MeoW 服务
    participant P as MeoW App

    A->>M: 用 API Key 发送通知<br/>带上 taskId，可附候选选项
    M->>P: 推送到生成 Key 的设备
    M-->>A: 确认可回复

    loop 手机回复到达前，每分钟拉取一次
        A->>M: 按同一个 taskId 拉取
        M-->>A: 暂无回复
    end

    P->>M: 点击「回复 Agent」并发送<br/>可多选、输入文字，或选完再补充
    Note over M: 回复入队，自发送起保留 1 小时
    A->>M: 下一次定时拉取
    M-->>A: 返回回复并移出队列
    A->>A: 先暂停拉取<br/>显示所选选项和文字原文，继续处理

    opt 用户勾选「完成后发可回复通知」
        A->>M: 任务完成后发出下一条可回复通知<br/>沿用同一个 taskId
        M->>P: 推送可回复的完成通知
        M-->>A: 确认完成通知可回复
        A->>A: 恢复原会话的定时拉取
    end
```

`taskId` 由 Agent 生成，发送通知和拉取回复时使用同一个值。带选项的通知还用 `questionId` 区分同一任务里的不同问题。

## 安装

需要 Python 3 和支持 Agent 回复的 MeoW App。脚本仅使用 Python 标准库。

从 GitHub 下载仓库 ZIP 并解压，把含有 `SKILL.md` 和 `scripts/` 的目录命名为 `meow-agent-reply`，放到对应位置。

| Agent | 安装位置 |
| --- | --- |
| Codex | `~/.agents/skills/meow-agent-reply/` |
| Claude Code | `~/.claude/skills/meow-agent-reply/` |
| 其他支持 Skills 的 Agent | 放入该 Agent 的 Skills 目录，保留目录结构 |

安装后在 Agent 会话中调用 `meow-agent-reply`。

## 配置

在 MeoW App 里打开「我的 → API Key」并生成 Key。通过 Agent 的密钥配置或本机安全的环境变量注入方式，给执行脚本和定时任务的环境设置以下变量。

| 环境变量 | 值 |
| --- | --- |
| `MEOW_AGENT_API_KEY` | MeoW 生成的 `mw_` 开头的 API Key |
| `MEOW_AGENT_NICKNAME` | App 显示的 MeoW 昵称，大小写一致 |

可回复通知会发到生成 Key 的设备。请将 API Key 保存在环境或密钥管理器中。

## 使用

在 Agent 会话中发送类似的指令。

> 使用 meow-agent-reply。这个任务需要我确认或补充信息时，就通过 MeoW 发一条可回复通知，我会在手机上回复。

1. Agent 发送通知后，在 MeoW 打开消息并点「回复 Agent」。
2. 有选项时，可以勾选多项、直接输入，或勾选后再补充。Agent 收到回复后会暂停拉取，在原会话显示回复原文和所选选项，再继续处理。
3. 如果希望这一步完成后还能继续通过 MeoW 回复，可在回复面板勾选发送可回复通知的选项。

## 手动测试

先设置上面的环境变量，再在包含 `SKILL.md` 的目录中执行。

```bash
TASK_ID="$(python3 scripts/meow_agent.py new-task)"
python3 scripts/meow_agent.py notify --task-id "$TASK_ID" \
  --title '需要你确认' --message '哪些改动可以一起做？' \
  --option A '调整页头' --option B '收紧列表间距' --option C '统一提示文案'
```

输出 `reply_enabled` 时，在 App 回复后，用同一个任务 ID 拉取。

```bash
python3 scripts/meow_agent.py pull --task-id "$TASK_ID"
```

- `message` 表示收到回复。有选项的回复包含 `questionId`、`selectedOptionIds` 和补充文字 `text`。每条回复保留一小时，拉取成功后即出队。
- `empty` 表示暂时没有回复。同一任务两次拉取至少间隔 50 秒，遇到 `rate_limited` 时按 `retryAfter` 等待。
- `ordinary` 表示普通通知发送成功。核对配置后，以 `reply_enabled` 作为启动定时拉取的信号。
- `unauthorized` 或 `forbidden` 时，检查 Key、昵称和任务归属。

定时拉取、关闭任务及其他返回值的说明见 [SKILL.md](SKILL.md)。
