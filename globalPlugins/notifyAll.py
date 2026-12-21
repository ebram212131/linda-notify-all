# A part of the notifyAll add-on for Linda (https://github.com/ebram212131/linda-notify-all)
# This file may be used under the terms of the GNU General Public License, version 2 or later.
# Announcement semantics ported from orca-wine-bridge (GPL-3, same author); no code copied.

"""Announce every Wine UIA notification with no foreground filtering.

Linda drops bridge events that are not from the foreground desktop application
(``linuxPlatform.wine.arbitrator.shouldAcceptWineEvent``), drops events whose
sender cannot be resolved into a live ``WineObject`` (``manager._onA11yEvent``),
and checks the arbitrator a second time in ``WineObject.event_UIA_notification``.
On Windows, ``UiaRaiseNotificationEvent`` announcements are delivered regardless
of focus; this add-on restores that on Linda, with the same semantics as the
orca-wine-bridge wine agent:

* every notification is announced, whatever window is focused;
* ``NotificationProcessing`` ``ImportantMostRecent`` (1) and ``MostRecent`` (3)
  cancel current speech first;
* an empty notification with an interrupting processing cancels speech only.
"""

import globalPluginHandler
import queueHandler
import speech
import ui
from logHandler import log

try:
        from NVDAObjects.Wine import WineObject
        from linuxPlatform.wine import arbitrator, manager
        from linuxPlatform.wine import server as wineServer
except ImportError:  # Linda-only; be silent but harmless anywhere else.
        arbitrator = manager = wineServer = WineObject = None
        log.warning("notifyAll: linuxPlatform.wine is unavailable; add-on is inactive")

#: UIA ``NotificationProcessing`` values that cancel current speech:
#: ImportantMostRecent (1) and MostRecent (3).
_INTERRUPTING = (1, 3)

#: Bridge event kinds that must never be dropped for being "background".
_UNGATED_KINDS = frozenset(("alert", "liveRegion", "notification"))

_A11Y_EVENT_NAME = "a11y.event"


def _isInterrupting(processing):
        """True when the application asked for the most recent notification only."""
        return isinstance(processing, int) and not isinstance(processing, bool) and processing in _INTERRUPTING


def _speakWineNotification(text, processing):
        """Present one Wine notification; runs on the main thread.

        @param text: the notification display string, possibly empty.
        @param processing: the UIA ``NotificationProcessing`` value, possibly None.
        """
        interrupt = _isInterrupting(processing)
        if not (text or "").strip():
                if interrupt:
                        speech.cancelSpeech()
                return
        priority = None
        if interrupt:
                from speech import sayAll

                if sayAll.SayAllHandler and sayAll.SayAllHandler.isRunning():
                        # Speak right away without killing a running say all.
                        priority = speech.priorities.Spri.NOW
                else:
                        speech.cancelSpeech()
        elif processing == 0:  # ImportantAll: after the current utterance.
                priority = speech.priorities.Spri.NEXT
        ui.message(text.strip(), speechPriority=priority)


def _onA11yEvent(session, method, params):
        """Replacement for ``manager._onA11yEvent``.

        Notification events are announced straight from the bridge snapshot, with no
        arbitration and no live-object resolution, exactly like the wine agent.
        Everything else is delegated to the stock handler untouched.
        """
        kind = params.get("kind") if isinstance(params, dict) else None
        if kind != "notification":
                original = getattr(manager, "_notifyAllOriginalOnA11yEvent", None)
                if original is not None:
                        original(session, method, params)
                return
        try:
                manager._ensureSession(session)
                snap = manager._registerSnapshot(session.sessionId, params.get("snapshot"))
                if snap is None:
                        objId = params.get("id")
                        if isinstance(objId, str) and objId:
                                snap = manager.getCachedSnapshot(session.sessionId, objId)
                text = (snap.get("liveText") or "") if isinstance(snap, dict) else ""
                processing = snap.get("notificationProcessing") if isinstance(snap, dict) else None
                # Bridge events arrive on the server thread; speech is main-thread only.
                queueHandler.queueFunction(
                        queueHandler.eventQueue,
                        _speakWineNotification,
                        text,
                        processing,
                )
        except Exception:  # noqa: BLE001
                log.exception("notifyAll: error handling Wine notification event")


def _shouldAcceptWineEvent(sessionId, kind, snapshot):
        """Wraps ``arbitrator.shouldAcceptWineEvent``: never gate notification-like kinds."""
        if kind in _UNGATED_KINDS:
                return True
        original = getattr(arbitrator, "_notifyAllOriginalShouldAccept", None)
        if original is None:
                return True
        return original(sessionId, kind, snapshot)


def _eventUiaNotification(
        self,
        notificationKind=None,
        notificationProcessing=None,
        displayString=None,
        activityId=None,
):
        """Replacement for ``WineObject.event_UIA_notification`` with wine-agent semantics."""
        _speakWineNotification(displayString or "", notificationProcessing)


def _applyPatches():
        """Install the overrides; safe to call more than once."""
        if None in (arbitrator, manager, wineServer, WineObject):
                log.warning("notifyAll: Linda wine modules missing; no patches applied")
                return
        if getattr(manager, "_notifyAllActive", False):
                return
        original = getattr(manager, "_onA11yEvent", None)
        if original is not None:
                manager._notifyAllOriginalOnA11yEvent = original
                manager._onA11yEvent = _onA11yEvent
                wineServer.unregisterEventListener(_A11Y_EVENT_NAME, original)
                wineServer.registerEventListener(_A11Y_EVENT_NAME, _onA11yEvent)
        else:
                log.warning("notifyAll: manager._onA11yEvent not found; notification takeover inactive")
        arbitrator._notifyAllOriginalShouldAccept = arbitrator.shouldAcceptWineEvent
        arbitrator.shouldAcceptWineEvent = _shouldAcceptWineEvent
        WineObject._notifyAllOriginalEvent = WineObject.event_UIA_notification
        WineObject.event_UIA_notification = _eventUiaNotification
        manager._notifyAllActive = True
        log.info("notifyAll: Wine notifications will be announced without foreground filtering")


def _removePatches():
        """Undo every override installed by L{_applyPatches}; safe to call more than once."""
        if None in (arbitrator, manager, wineServer, WineObject):
                return
        if not getattr(manager, "_notifyAllActive", False):
                return
        original = getattr(manager, "_notifyAllOriginalOnA11yEvent", None)
        if original is not None:
                wineServer.unregisterEventListener(_A11Y_EVENT_NAME, _onA11yEvent)
                wineServer.registerEventListener(_A11Y_EVENT_NAME, original)
                manager._onA11yEvent = original
                del manager._notifyAllOriginalOnA11yEvent
        original = getattr(arbitrator, "_notifyAllOriginalShouldAccept", None)
        if original is not None:
                arbitrator.shouldAcceptWineEvent = original
                del arbitrator._notifyAllOriginalShouldAccept
        original = getattr(WineObject, "_notifyAllOriginalEvent", None)
        if original is not None:
                WineObject.event_UIA_notification = original
                del WineObject._notifyAllOriginalEvent
        manager._notifyAllActive = False
        log.info("notifyAll: Wine notification overrides removed")


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
        """Applies the overrides while the add-on is loaded."""

        def __init__(self):
                super().__init__()
                _applyPatches()

        def terminate(self):
                _removePatches()
                super().terminate()
