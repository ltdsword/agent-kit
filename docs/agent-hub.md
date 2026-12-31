# Agent Hub guide

Agent Hub lets you see workspace activity, answer questions and decisions, and send prompts from the website.
The website connects to a shared proxy. A local backend on your computer connects the proxy to your workspaces.
Each enabled workspace has one connector that syncs its state and delivers your commands.

## Setup

Log in on this computer once, then enable the workspace you want to see:

```sh
agent-kit hub-login --name=<user>
agent-kit hub enable
```

Start the local backend and enabled workspace connectors, then check their connection:

```sh
agent-kit hub start
agent-kit hub status
```

On Linux with systemd, start them automatically at login:

```sh
agent-kit hub autostart on
```

See [README.md, section 4](../README.md#4-agent-kit-commands) for all options.

## Questions and decisions

| Item | What it is for | Who opens it | Where it appears | ID in the website |
|---|---|---|---|---|
| Question | A small question outside a run | The orchestrator, with `S ask` | Questions inbox | `Q<n>` |
| Decision | A choice inside a run, such as approval, scope, repair, blocker, or merge | The orchestrator, with `S decision ask` or `S finish ask` | That run's decision card | `D<n>` |

The inbox question's terminal command ID is `D<n>`; use it with `--run inbox` in `decision wait` or `decision record`.

## Deadlines

Questions and decisions have a 24 hour default deadline and a 24 hour maximum. Set a shorter deadline with
`--deadline HOURS` when opening one. When it expires, nothing is approved. The item is marked Expired, no message
is sent to the orchestrator, and a late answer is refused. To try again, tell the orchestrator in chat or send it
a prompt from the Hub so it can open a new item.

## Answering and prompting from your phone

For an answer to a question or decision:

| Status | Meaning |
|---|---|
| Sent | The Hub has a pending answer command; the computer has not synced the recorded answer yet. |
| Waiting for your computer | The workspace is offline. The answer is kept and goes out when it reconnects. |
| Delivered | The answer is saved on the computer. This does not mean the orchestrator has read it. |
| Applied | The run has consumed the answer and acted on it. |
| Reply sent | You typed a reply to a decision instead of choosing an option. The decision is still open. |
| Answered in the terminal | You answered in the orchestrator chat, so there is nothing left to do here. |
| Rejected | The scheduler refused the answer; read the reason shown and follow up with the orchestrator. |
| Expired | The deadline passed before an answer was recorded. The item can no longer be answered. |

A prompt is a separate free-text message to the orchestrator; it does not answer a decision. The connector sends it
to the orchestrator's terminal when that agent is idle or, in the Herdr app, also while it is working. On other Herdr
setups a working agent must finish first. If the agent is blocked on a terminal prompt or cannot be reached, delivery
is retried for up to 10 minutes, then the prompt fails with a reason.

## Which terminal receives a message

The connector selects a terminal in this order:

1. A terminal named for the orchestrator.
2. The terminal recorded by the session hook: the workspace chat where you last typed.
3. The only chat of the configured orchestrator kind (Claude by default) whose working folder is the workspace.

If several chats of that kind match and neither of the first two choices is available, the connector holds the message
instead of guessing.

With ticket chats enabled, answers and replies attached to a ticket run go to the chat named by that run's
ticket state. Separate free-text Hub prompts go to the workspace leader. If a ticket chat is closed, an
answer is still saved and the leader receives a hint to reopen it with `agent-kit ticket open REF`.

## Troubleshooting

| Problem | Cause | How to check | What to do |
|---|---|---|---|
| Answer says Delivered, but nothing happens | The answer is saved, but its notice may not have reached or been read by the orchestrator. | Check the card status and open the orchestrator chat. Run `agent-kit hub status` to check the local connection. | In that chat, ask the orchestrator to check the decision ID and continue. Do not submit the choice again. |
| A prompt fails after 10 minutes | The orchestrator stayed blocked on a terminal prompt (or busy, outside the Herdr app), or no matching terminal was available. | Read the prompt's failure reason and check the orchestrator chat and `agent-kit hub status`. | When the orchestrator is available, send the prompt again or write in its chat. |
| A message reaches the wrong chat | The named orchestrator or the terminal recorded by the session hook points to another chat. | Check the chat name and which workspace chat you last typed in. | Open the intended orchestrator chat and send a message there, then retry. |
| Workspace is offline | The local backend or that workspace's connector is stopped or disconnected. | Run `agent-kit hub status`; check whether the website lists the workspace as offline. | Run `agent-kit hub start`. If it is not enabled yet, run `agent-kit hub enable` from that workspace. |
| An item expired | Its deadline passed without an answer being recorded. | Check for the Expired status on the item. | Tell the orchestrator in chat or by prompt to open a new question or decision. |
