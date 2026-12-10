# Waking a Claude Code session by message

What the skills that wait on a page (ask_diff, dataflow, walkthrough, deck) rely on.


`ask_diff`, `dataflow`, `walkthrough` and `deck` arm no watcher and use no
`Monitor`. The webcompanion daemon wakes the Claude session that opened the
page with one **message from webcompanion** each time a question is queued. A
message reaches a session that is idle with nothing running in it, so a review
can sit for hours and still answer.

Why: a `Monitor` dies after 30 minutes at most, and Claude Code has no option
to keep one alive. With a watcher as the Monitor, the watcher died with it, its
heartbeat went stale, and the IDE froze the panel read-only for good.

## What sets it up

The skill's push names this Claude session to the daemon
(`webcompanion.api.wake_to`, which posts `CLAUDE_CODE_SESSION_ID` to
`/s/<sid>/api/wake-to`). The push's JSON carries the answer as `wake`:

| `wake` | Meaning | Do |
|---|---|---|
| `alive: true` | A message reaches this session now | Nothing |
| a `note` about the daemon | The daemon is older than this | Run `webcompanion install-service`, then push again |

The daemon writes the message into this session's inbox socket itself, found
from Claude Code's own session files. Fleet plays no part (since 7 December
2026). Each attempt is a line of `wake.log` in the session's state folder.

## What arrives

A message from another session, sent as `webcompanion`, whose first line is:

    WEBCOMPANION_EVENT skill=<kind> sid=<sid> event_id=<id>

The second line repeats how to read and ack the event, and the last line notes
that the daemon sent it straight to this session. Handle it exactly as the skill's event
reference says: read the event with
`webcompanion event --sid <sid> --event-id <id>`, answer it, then
`webcompanion ack --sid <sid> --event-id <id>`. That ack is the only one.

When the user ends the session from the IDE or the page, the first line is
`WEBCOMPANION_FINISHED skill=<kind> sid=<sid>` or
`WEBCOMPANION_CANCELLED ...`. An end Claude makes itself (`webcompanion end`)
sends nothing.

## When the session was not running

Nothing is sent to a session that is not running: the daemon keeps the event
queued, and `wake.log` says `queued`. No message is sent again later.

So after a resume, catch up before anything else: run
`webcompanion watch --kind <kind> --sid <sid>` with `run_in_background: true`.
It prints the banner of each event still queued, oldest first, and waits for
its ack before the next.

## What the IDE shows

The panel is live while a message would reach this session, or while a watcher
beats. When neither is so (the session stopped), it says "Claude isn't
listening — your question is saved" and still takes questions. It goes back to
live by itself. Only a finished, cancelled or superseded session is read-only.

## A watcher still works

`webcompanion watch --kind <kind> --sid <sid>` still prints the same banners.
While a watcher beats, the daemon sends no message, so a question is never
answered twice. It is not needed, and a Monitor still ends it after 30 minutes.

