---
name: meow-agent-reply
description: 通过 MeoW 发送用户授权的可回复通知，在需要确认、补充信息或续办时把回复带回原 Agent 会话。
---

# MeoW Agent 回复

让用户在 MeoW 点开任务通知后，直接把后续要求送到原 Agent 会话。

## 安装和配置

将整个 `meow-agent-reply` 目录复制到 Agent 的 Skills 目录，保留 `scripts/`。Codex 可以放在 `~/.agents/skills/`，Claude Code 可以放在 `~/.claude/skills/`。脚本需要 Python 3，只用标准库。参考 [Codex Skills](https://learn.chatgpt.com/docs/build-skills) 和 [Claude Code Skills](https://code.claude.com/docs/en/skills)。

在支持 Agent 回复的 MeoW App 中打开「我的 → API Key」，生成以 `mw_` 开头的 API Key。向 **执行脚本和定时任务的环境**提供 `MEOW_AGENT_API_KEY` 和 `MEOW_AGENT_NICKNAME`。昵称大小写以 App 中显示的为准。使用 Agent 的密钥配置或安全的本地环境注入；密钥留在环境中，聊天、日志、脚本命令和仓库文件里只引用变量名。

在 macOS 上，若变量从 `~/.zshrc` 导出，用 `/bin/zsh -lic` 启动脚本和定时拉取。如果 Python 缺少默认 CA 证书库，可以给这一条命令指定 macOS 自带的证书库。以下是 Codex 用户级安装的拉取示例，同样可以把 `pull` 和参数替换为其他子命令。

```bash
/bin/zsh -lic 'exec env SSL_CERT_FILE=/etc/ssl/cert.pem python3 "$@"' meow-skill \
  "$HOME/.agents/skills/meow-agent-reply/scripts/meow_agent.py" pull --task-id "$TASK_ID"
```

## 通知和续办

### 何时发通知

- 每项任务单独判断用户是否授权发送可回复的 MeoW 通知。用户明确限定通知时机时，以该任务的指示为准。
- 已有授权且需要用户确认、选择方案或补充信息时，立即发一条可回复通知。正文说明当前做到哪一步、需要用户回什么，有选项时给出选项。等待期间可以继续处理独立的步骤，等收到回复再执行依赖它的步骤。
- 默认在等待同一个答复期间只发一条通知。任务完成时暂停定时拉取。用户要求发送可回复的完成通知时，先暂停，再发送，收到 `reply_enabled` 后恢复拉取。

### 发送和拉取

以下命令从 Skill 目录运行。定时任务从别的目录运行时，使用脚本绝对路径。

1. 用户要求开启 MeoW 回复时，运行 `TASK_ID=$(python3 scripts/meow_agent.py new-task)` 生成一个 `taskId`。在原会话保存当前会话 ID、工作目录、准确的昵称和 `taskId`。同一任务的后续通知复用该 ID，新任务生成新 ID。创建定时任务后，把它的 ID 与这组信息关联起来。
2. 需要用户回复时，或到达约定的通知节点时，发送通知。标题和正文只包含适合通过 MeoW 发送的内容。

   ```bash
   python3 scripts/meow_agent.py notify --task-id "$TASK_ID" --title '需要你确认' \
     --message '哪些改动可以一起做？' \
     --option A '调整页头' --option B '收紧列表间距' --option C '统一提示文案'
   ```

   有明确候选答案时，每项使用一个 `--option ID LABEL`。App 支持多选、自行输入和选择后补充。发送结果返回 `questionId` 时，在原会话记录该 ID 和选项对应关系。新问题使用新 ID，重发同一个问题时可传 `--question-id` 复用。自由回复通知省略 `--option`。通知默认归入「Agent通知」，可用 `--category` 指定其他分类。

   返回 `payload_too_large` 时，在原会话显示 `message` 中的超限提示。

3. `notify` 返回 `reply_enabled` 后，在**原会话**启动定时拉取，并告知用户可点击「回复 Agent」。同一任务两次拉取至少间隔 50 秒，分钟级调度器每分钟拉取一次。首次发送时创建定时任务。同一昵称和 `taskId` 已有关联的定时任务时，用原定时任务 ID 恢复暂停的任务，已启用的直接复用。`ordinary` 或发送失败时保持定时任务当前状态，并报告通知的结果。

   定时提示写明固定的昵称、`taskId`、下面的命令，以及「收到当前回复后先暂停，再在原会话展示回复」的规则。每次触发只执行一次拉取。

   ```bash
   python3 scripts/meow_agent.py pull --task-id "$TASK_ID"
   ```

4. 收到 `message` 后，普通回复按 `text` 处理。选项回复用 `questionId` 匹配问题，再一起读取 `selectedOptionIds` 和 `text`，其中一项可以为空。同一 `taskId` 下收到旧问题的选项回复时，记录到对应问题并继续等待当前回复。等待选项回复时，收到没有 `questionId` 的文字也交回原会话，结合上下文确认它对应的问题。

   收到当前回复时先暂停定时任务，在原会话显示「收到 MeoW 回复」，然后原样引用文字并保留换行。有多选时同时显示选中的编号和文案，附上用户补充的原文。只有选项时只列选项。显示后继续处理。若 `notifyOnCompletion` 为 `true`，按用户勾选的要求，完成后发一条可回复通知。随后有新问题时，复用原 `taskId`，发送成功后恢复同一条定时任务。

## 定时任务操作

- Codex 桌面端使用绑定到原聊天的 `heartbeat`。通过 `automation_update` 创建或更新。收到回复或完成任务时，用同一个定时任务 ID 更新为 `PAUSED`。收到回复时，在原聊天的用户可见消息中展示内容，心跳通知保留简短提示。用户当次授权的可回复通知发送成功后更新为 `ACTIVE`。更新时保留原会话、定时频率和轮询命令。
- Claude Code 可在原会话用 `/loop 1m` 执行检查，会话需要保持打开。调度器只支持取消时，收到回复或完成任务后取消轮询，用户当次授权的可回复通知发送成功后再创建。
- 其他环境先确认调度器能把结果送进指定的原会话。无法保持会话关联时，在原会话按用户要求手动拉取。参考 [Codex 定时任务](https://learn.chatgpt.com/docs/automations) 和 [Claude Code 定时任务](https://code.claude.com/docs/en/scheduled-tasks)。

## 处理拉取结果

| 结果 | 行为 |
| --- | --- |
| `message` | 按第 4 步处理。 |
| `empty` | 队列为空，静默等待下一轮。 |
| `rate_limited` | 根据 `retryAfter` 记录下次可拉取时间，跳过这之前的定时触发。 |
| `closed` | 任务关闭或过期，停止它的定时任务。 |
| `unauthorized` / `forbidden` | 暂停轮询，提示用户核对 Key、昵称或任务归属。 |
| `unconfirmed` / `error` | 等下一轮或交由用户检查。拉取超时可能已经出队，立即重试取到的可能是下一条。 |

每条回复独立保留一小时，拉取成功即出队。任务自最近一次登记起有效七天，发送后续通知会续期。用户要求停止等待时，取消对应定时任务。用户明确要求结束任务并清理积压回复时，运行 `python3 scripts/meow_agent.py close --task-id "$TASK_ID"`。
