# Notify All for Wine — Linda add-on

Announce **every** UIA notification raised by Wine applications, with no
foreground or per-window filtering.

Linda (upstream `getlinda/linda`) gates bridge events through
`linuxPlatform.wine.arbitrator` before they are ever spoken: a notification is
dropped unless Wine is the foreground desktop application *and* the sending
process owns the foreground window. Events whose sender object cannot be
resolved into a live `WineObject` are dropped silently, and
`WineObject.event_UIA_notification` runs a *second* arbitrator check plus an
empty-text drop at delivery time. On Windows, `UiaRaiseNotificationEvent`
announcements are delivered regardless of which window has focus; this add-on
restores that behaviour on Linda.

The announcement semantics are a port of the wine agent from
[orca-wine-bridge](https://github.com/ebram212131/orca-wine-bridge)
(`speak_notification` in `wine-agent/wine_uia_proxy.c`): every notification is
spoken directly, interrupting current speech exactly when the application asked
for it.

## Behaviour

| UIA `NotificationProcessing` | Announced? | Interrupts speech? |
| --- | --- | --- |
| `ImportantAll` (0) | yes, after the current utterance (`Spri.NEXT`) | no |
| `ImportantMostRecent` (1) | yes | yes — `cancelSpeech()` first |
| `All` (2) | yes | no |
| `MostRecent` (3) | yes | yes — `cancelSpeech()` first |
| `CurrentThenMostRecent` (4), unknown, missing | yes | no |
| empty text + interrupt processing | nothing to say — speech is cancelled | cancel only |
| empty text + non-interrupt processing | nothing happens | no |

While a say-all is running, an interrupting notification is queued at
`Spri.NOW` instead of cancelling the say-all, so it still speaks immediately
but reading resumes (documented deviation from the wine agent, which has no
say-all).

Braille mirrors speech via `ui.message`, exactly as Linda's stock handler does.

## What is overridden

The add-on applies three monkey patches at start-up and undoes them on exit
(`terminate`):

1. **Notification takeover** — replaces the `a11y.event` listener registered by
   `linuxPlatform.wine.manager` (`manager._onA11yEvent`). Events with
   `kind == "notification"` are spoken straight from the bridge snapshot
   (`liveText`, `notificationProcessing`), with no arbitrator check, no
   foreground gate, and **no dependency on object resolution** — notifications
   from elements that have no accessible object still speak. All other event
   kinds are delegated to the stock handler untouched.
2. **Arbitrator bypass** — wraps `arbitrator.shouldAcceptWineEvent` so that
   `alert`, `liveRegion` and `notification` events are always accepted (they
   still follow their stock presentation rules, e.g. live-region politeness
   settings). Every other kind keeps the stock foreground arbitration, so
   focus tracking is unaffected.
3. **`WineObject.event_UIA_notification`** — replaced with the Orca-style
   implementation (defence in depth: it also fixes the event if it is ever
   dispatched through the stock path instead of the takeover).

Every patch is guarded: if Linda's internals change shape, the add-on logs a
warning, leaves stock behaviour in place, and never crashes the plug-in loader.

## Installation

- **From the release bundle**: download `notifyAll-<version>.nvda-addon` from
  [releases](https://github.com/ebram212131/linda-notify-all/releases) and
  install it with Linda's add-on manager (Tools menu → Manage add-ons), or
- **From source**: copy the repository contents (everything except `tests/`)
  into `~/.config/linda/addons/notifyAll/` and restart Linda.

To build the bundle yourself: `./build.sh` (requires `zip`).

## Testing

```sh
python3 tests/test_notifyAll.py
```

The test harness fakes Linda's core modules, applies the plug-in against them
and asserts the full matrix above, plus delegation, fallbacks and patch
restore. Verified against linda `main` at commit `07dd399` (API 2026.3).

## Compatibility

- `platforms = linux`, minimum NVDA API `2026.1.0`, last tested `2026.3.0`.
- Linda-only: it patches `linuxPlatform.wine` internals, which do not exist on
  Windows NVDA.

## License

GPL-2.0-or-later, like Linda itself. Announcement semantics ported from
[orca-wine-bridge](https://github.com/ebram212131/orca-wine-bridge) (GPL-3,
same author), no code copied.
