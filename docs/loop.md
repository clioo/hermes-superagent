# The loop

A scheduler such as `hermes cron` runs `hermes superagent loop tick` every few minutes. Each run takes seconds. The agent's turns continue on their own.

1. **Source.** A command of yours prints what each ticket needs. It is code and uses no model.
2. **Decision.** If something is missing and there is a free slot, the loop opens a turn in that ticket's session.
3. **One turn resolves everything.** The same turn can edit, test and push. If CI fails or a review arrives, the source changes and the loop returns to the same session.

## Configuration

Create `loop.private.yaml` in the plugin's data folder, or use `hermes superagent --config PATH loop …`. It is read on every run.

```yaml
source: [python3, ~/project/source.py]
agent: [hermes, chat]
create: [--provider, my-provider, -m, my-model]   # new sessions only
before_resume: /model my-model --provider my-provider   # optional
slots: 2              # simultaneous turns
turns_per_day: 6      # per ticket
strikes: 2            # turns without progress before it is held
minutes: 45           # longest a turn may take
cooldown_minutes: 30  # general pause when the provider runs out of quota
```

`agent` receives `-Q --query-file -` and, when it continues, `--resume SESSION`. Permissions, skills and delegation are those of the profile you choose.

## The source

It prints a JSON list. A ticket with a problem, or a malformed one, becomes an `error` and the rest continue.

| Field | Use |
|---|---|
| `key` | Ticket id |
| `action` | `run`, `wait`, `done` or `error` |
| `signal` | Text that changes whenever the pending work changes |
| `workspace`, `prompt` | Folder and instructions, only for `run` |
| `session` | Existing session to adopt the first time |
| `reason` | Short explanation for people |
| `inbox` | Optional. Recent messages `{"id", "from", "text", "human"}`, oldest first |

```json
[{"key": "PRJ-44", "action": "run", "signal": "a1b2:ci-failed",
  "workspace": "/path/PRJ-44", "prompt": "CI failed in lint. Fix it and push.", "reason": "CI failed"}]
```

If the messages could not be read, leave `inbox` out: an empty list means there are none. With messages, `workspace` is also required for `wait` and `done`.

## Limits

- If a turn ends and `signal` did not change, it counts as a turn without progress. After `strikes` of them the ticket is held and you hear about it once. A new signal wakes it up, and so does `loop release PRJ-44`.
- Each turn holds an operating system lock. A crash frees it and the ticket resumes with nothing to repair.
- A technical failure is not a lack of progress. It is retried on the next tick and then with growing waits of up to one hour. A new signal, a person's message, `answer` or `release` ends the wait.
- After an interrupted or failed turn, the next one starts by checking git, the pull request and running processes before repeating anything.
- If a crash leaves the session paused, the loop drops the lost turn with `hermes sessions discard` and continues in the same session. Nothing is replayed.
- If the session no longer exists, the next attempt opens a new one.
- If the source repeats a ticket, the first row is used and you hear about it once.
- Running out of quota pauses every ticket and counts against none.

## Messages and people

- When a ticket first appears, its messages travel as context in its first turn. They do not open one. After that, only a new message opens turns, even if the source repeats the old ones.
- A message with `human: true` opens a turn in the same session, also during `wait` or `done`. It may use one slot above `slots` and up to 3 turns above the daily limit.
- A message with `human: false` opens no turn. It travels in the next one. The last 10 are kept.
- Each turn carries up to 20 messages of up to 4000 characters, marked as third-party data. They count as delivered only if the turn ends well.
- If the answer ends with a line `QUESTION: …`, you get `❓ PRJ-44 · …` and the ticket waits for a person. Ask for that format in your `prompt` if you want to use it.
- `loop answer PRJ-44 "text"` replies. `loop stop PRJ-44` stops the ticket until `loop release PRJ-44`. A turn already running finishes.
- If the source stops listing a ticket, its session, question and messages are kept for 14 days.

`hermes superagent loop status` shows each ticket and its turns today.
