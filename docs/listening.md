# Listening to groups

Superagent can read the WhatsApp groups you choose and propose blockers, commitments and to-dos, even when nobody mentions Hermes. **It proposes and links.** It writes neither in your groups nor on your board.

## Requirements

Hermes must use its own number (`bot` mode) and the group must be allowed in Hermes. It does not work with your personal number (`self-chat`), because Hermes drops those groups earlier. Nor does it work with the WhatsApp Cloud API.

## Turn it on

1. Install and enable the plugin. No message is kept until you choose a group.
2. `hermes superagent listen groups` shows the allowed groups that have had a message since then.
3. `hermes superagent listen add 2` starts reading one, and gives you a notice for its members.
4. `hermes superagent listen doctor` says whether it is reading and, if not, why.

Groups change without a restart. The rest is optional and lives in `listen.private.yaml`, in the plugin's data folder:

```yaml
provider: my-provider    # defaults to your main model
model: my-model
tickets: [python3, ~/project/open.py]   # prints [{key, title, state}]
people: ['+15555550100']   # who can direct the work
days: 14                 # how long messages are kept
limit: 5                 # items per digest
labels: {head: '📋 *Pendientes*'}   # digest texts, for another language
```

Using another model needs permission in `plugins.entries.hermes-superagent.llm`: `allow_provider_override` and `allow_model_override`.

## Use it

- `listen digest` analyzes what is new and prints the summary. Schedule it with `hermes cron`. Without new messages it calls no model.
- `listen status` shows what is kept and what is open.
- `listen accepted 3` or `listen discarded 3` records your decision. A discarded item is not proposed again.
- `listen accepted 3 PRJ-44` also links it to a ticket.
- `listen inbox` prints, as JSON, the new messages of each linked ticket. It calls no model.

The analysis has no tools, so a group message cannot order anything by itself. Every proposal must quote a real, new message.

## From the conversation to the ticket

```json
{"PRJ-44": [{"id": "wa:3EB0AA", "from": "Ana", "text": "Make it blue", "human": true}]}
```

- It includes messages sent after you accepted the item that quote its source, or quote one already linked.
- A message without a quote is included only if a digest assigns it to the item.
- `human` is `true` only if the sender is in `people`. The number or id is compared, never the name. If WhatsApp hides a number, use its `@lid` id.

Your [loop source](loop.md#the-source) can add these messages to its `inbox`.

An item with a ticket closes when the ticket leaves the open list, and the next digest says so once. If the list cannot be read, or is empty, nothing is closed.

## Stop

- `listen remove 2` leaves a group and deletes its messages and items.
- `listen forget` leaves them all and deletes everything that was read. Do it before uninstalling: Hermes keeps the data folder.
- Disabling, removing or updating the plugin releases the connection right away.

## Why it does not affect Hermes

Hermes has no official way yet to see messages that don't mention it. The listener sits, in memory, beside the function that receives them: it puts a copy in a queue and always calls the original with the same data. Its own thread writes to disk, so a slow database or a full disk loses only the copy. If a new Hermes version changes that function, the listener does not attach and `doctor` says so.

The only thing it asks the bridge for is the name of each allowed group, once per start.

`sandbox/listen.py` compares the replies of the real Hermes adapter without the listener, with it, broken, with a locked database and turned off while connected.

## Privacy

- **Kept on your machine:** the text, name and number of each sender, in a file only your user can read. Messages and closed items are deleted after `days` days, on the next digest or daily cleanup. An open item keeps its quote.
- **Sent to the model:** texts, names, open items and the titles of your open tickets.
- **Edits and deletions** do not reach the listener, so it keeps the original text.
- **Disappearing and view-once messages** arrive like any other. Voice notes are recorded only as having existed.
- **Forwarded messages** cannot be told apart. One forwarded by someone in `people` counts as theirs.

Tell the group before you start. `listen add` gives you the text.
