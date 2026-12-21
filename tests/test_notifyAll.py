#!/usr/bin/env python3
"""Self-contained test harness for the notifyAll add-on.

Fakes the Linda core modules the plug-in touches (``linuxPlatform.wine``,
``NVDAObjects.Wine``, ``speech``, ``ui``, ``queueHandler``,
``globalPluginHandler``, ``logHandler``), then loads ``globalPlugins/notifyAll``
against them and asserts:

* the notification takeover speaks every notification with wine-agent
  semantics (interrupt matrix, empty-text rules, snapshot fallback);
* non-notification events are delegated to the stock handler;
* alert/liveRegion/notification are never gated by the arbitrator, other kinds
  keep stock arbitration;
* the patched ``WineObject.event_UIA_notification`` has no second gate;
* ``terminate`` restores every original.

Run: python3 tests/test_notifyAll.py
"""

import importlib.util
import sys
import types
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_PATH = REPO_ROOT / "globalPlugins" / "notifyAll.py"

failures = []


def check(name, condition, detail=""):
        if condition:
                print(f"  ok   {name}")
        else:
                print(f"  FAIL {name} {detail}")
                failures.append(name)


class FakeLog:
        def __init__(self):
                self.warnings = []
                self.errors = []

        def warning(self, msg, *args):
                self.warnings.append(msg % args if args else msg)

        def error(self, msg, *args):
                self.errors.append(msg % args if args else msg)

        def exception(self, msg, *args):
                self.errors.append(msg % args if args else msg)

        def info(self, msg, *args):
                pass

        def debug(self, msg, *args):
                pass


class FakeSpeech:
        """Records cancelSpeech calls and spoken messages."""

        def __init__(self):
                self.cancelled = 0
                self.messages = []
                Spri = types.SimpleNamespace(NORMAL=0, NEXT=1, NOW=2)
                self.priorities = types.SimpleNamespace(Spri=Spri)
                self.sayAll = types.SimpleNamespace(SayAllHandler=None)

        def cancelSpeech(self):
                self.cancelled += 1

        def speakMessage(self, text, priority=None):
                self.messages.append((text, priority))


class FakeQueueHandler:
        """Runs queued functions synchronously, like a pumped main loop."""

        def __init__(self):
                self.eventQueue = object()

        def queueFunction(self, queue, func, *args, **kwargs):
                assert queue is self.eventQueue
                func(*args, **kwargs)


class FakeManager:
        """Stands in for linuxPlatform.wine.manager."""

        def __init__(self):
                self.stockEventsHandled = []
                self.sessionsEnsured = []
                self.snapshots = {}
                self._onA11yEvent = self._stockOnA11yEvent

        def _stockOnA11yEvent(self, session, method, params):
                self.stockEventsHandled.append(params.get("kind"))

        def _ensureSession(self, session):
                self.sessionsEnsured.append(session)

        def _registerSnapshot(self, sessionId, snap):
                if not isinstance(snap, dict):
                        return None
                snap = dict(snap)
                snap.setdefault("id", "obj1")
                self.snapshots[(sessionId, snap["id"])] = snap
                return snap

        def getCachedSnapshot(self, sessionId, objId):
                return self.snapshots.get((sessionId, objId))


class FakeArbitrator:
        """Stands in for linuxPlatform.wine.arbitrator: background means refuse."""

        def shouldAcceptWineEvent(self, sessionId, kind, snapshot):
                if kind in ("liveRegion", "notification"):
                        return False
                return True


class FakeWineServer:
        """Stands in for linuxPlatform.wine.server's listener registry."""

        def __init__(self):
                self.listeners = {}

        def registerEventListener(self, method, listener):
                self.listeners.setdefault(method, [])
                if listener not in self.listeners[method]:
                        self.listeners[method].append(listener)

        def unregisterEventListener(self, method, listener):
                listeners = self.listeners.get(method)
                if listeners and listener in listeners:
                        listeners.remove(listener)


class FakeWineObject:
        def event_UIA_notification(
                self,
                notificationKind=None,
                notificationProcessing=None,
                displayString=None,
                activityId=None,
        ):
                if not (displayString or "").strip():
                        return
                return ("stock", displayString)


def installFakes():
        log = FakeLog()
        speech = FakeSpeech()
        ui = types.SimpleNamespace(message=lambda text, speechPriority=None: speech.messages.append((text, speechPriority)))
        queueHandler = FakeQueueHandler()
        manager = FakeManager()
        arbitrator = FakeArbitrator()
        wineServer = FakeWineServer()

        gph = types.ModuleType("globalPluginHandler")
        gph.GlobalPlugin = type("GlobalPlugin", (), {"__init__": lambda self: None, "terminate": lambda self: None})
        logMod = types.ModuleType("logHandler")
        logMod.log = log
        speechMod = types.ModuleType("speech")
        speechMod.cancelSpeech = speech.cancelSpeech
        speechMod.speakMessage = speech.speakMessage
        speechMod.priorities = speech.priorities
        speechMod.sayAll = speech.sayAll
        uiMod = types.ModuleType("ui")
        uiMod.message = ui.message
        queueMod = types.ModuleType("queueHandler")
        queueMod.eventQueue = queueHandler.eventQueue
        queueMod.queueFunction = queueHandler.queueFunction
        linuxPlatform = types.ModuleType("linuxPlatform")
        winePkg = types.ModuleType("linuxPlatform.wine")
        winePkg.arbitrator = arbitrator
        winePkg.manager = manager
        winePkg.server = wineServer
        linuxPlatform.wine = winePkg
        nvdaObjects = types.ModuleType("NVDAObjects")
        nvdaObjectsWine = types.ModuleType("NVDAObjects.Wine")
        nvdaObjectsWine.WineObject = FakeWineObject

        for name, mod in {
                "globalPluginHandler": gph,
                "logHandler": logMod,
                "speech": speechMod,
                "ui": uiMod,
                "queueHandler": queueMod,
                "linuxPlatform": linuxPlatform,
                "linuxPlatform.wine": winePkg,
                "NVDAObjects": nvdaObjects,
                "NVDAObjects.Wine": nvdaObjectsWine,
        }.items():
                sys.modules[name] = mod
        return {
                "log": log,
                "speech": speech,
                "manager": manager,
                "arbitrator": arbitrator,
                "wineServer": wineServer,
        }


def loadPlugin():
        spec = importlib.util.spec_from_file_location("notifyAllPlugin", PLUGIN_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class Session:
        sessionId = 7
        winePid = 1234


def main():
        fakes = installFakes()
        plugin = loadPlugin()
        speech = fakes["speech"]
        manager = fakes["manager"]
        arbitrator = fakes["arbitrator"]
        wineServer = fakes["wineServer"]
        log = fakes["log"]

        def fireNotification(text, processing, *, withSnapshot=True, objId="obj1", cached=False):
                params = {"kind": "notification", "id": objId}
                snap = {"id": objId, "liveText": text, "notificationProcessing": processing}
                if cached:
                        manager.snapshots[(Session.sessionId, objId)] = snap
                elif withSnapshot:
                        params["snapshot"] = snap
                listener = wineServer.listeners["a11y.event"][-1]
                listener(Session(), "a11y.event", params)

        # Baselines, captured before any patch is applied.
        stockManagerHandler = manager._onA11yEvent
        stockShouldAccept = FakeArbitrator.shouldAcceptWineEvent.__get__(arbitrator, FakeArbitrator)
        stockEvent = FakeWineObject.event_UIA_notification

        print("integration: plugin loads and patches")
        gp = plugin.GlobalPlugin()
        listener = wineServer.listeners["a11y.event"][0]
        check("listener swapped in", listener is plugin._onA11yEvent)
        check("stock listener unregistered", manager._stockOnA11yEvent not in wineServer.listeners["a11y.event"])
        check("manager attribute patched", manager._onA11yEvent is plugin._onA11yEvent)

        print("stock gate would drop background notifications")
        check(
                "stock arbitrator refuses notification",
                not FakeArbitrator().shouldAcceptWineEvent(7, "notification", None),
        )

        print("arbitrator wrap: notification-like kinds always accepted, others keep stock")
        check("notification accepted", arbitrator.shouldAcceptWineEvent(7, "notification", None) is True)
        check("liveRegion accepted", arbitrator.shouldAcceptWineEvent(7, "liveRegion", None) is True)
        check("alert accepted", arbitrator.shouldAcceptWineEvent(7, "alert", None) is True)
        check("focus keeps stock rule", arbitrator.shouldAcceptWineEvent(7, "caret", None) is True)

        print("interrupt matrix (wine-agent semantics)")
        fireNotification("charge your laser", 1)
        check("ImportantMostRecent speaks", speech.messages[-1] == ("charge your laser", None), str(speech.messages[-1:]))
        check("ImportantMostRecent cancels first", speech.cancelled == 1)
        fireNotification("enemy detected", 3)
        check("MostRecent speaks", speech.messages[-1] == ("enemy detected", None))
        check("MostRecent cancels first", speech.cancelled == 2)
        fireNotification("battery low", 0)
        check("ImportantAll speaks with NEXT", speech.messages[-1] == ("battery low", 1))
        check("ImportantAll does not cancel", speech.cancelled == 2)
        fireNotification("status ok", 2)
        check("All speaks without interrupt", speech.messages[-1] == ("status ok", None))
        fireNotification("hint", 4)
        check("CurrentThenMostRecent speaks without interrupt", speech.messages[-1] == ("hint", None))
        fireNotification("mystery", None)
        check("missing processing speaks without interrupt", speech.messages[-1] == ("mystery", None))
        check("still only two cancels", speech.cancelled == 2)

        print("empty-text rules")
        msgCount, cancelCount = len(speech.messages), speech.cancelled
        fireNotification("", 1)
        check(
                "empty+interrupt: cancel only",
                speech.cancelled == cancelCount + 1 and len(speech.messages) == msgCount,
        )
        fireNotification("   ", 3)
        check(
                "whitespace+interrupt: cancel only",
                speech.cancelled == cancelCount + 2 and len(speech.messages) == msgCount,
        )
        fireNotification("", 0)
        check(
                "empty+non-interrupt: nothing happens",
                speech.cancelled == cancelCount + 2 and len(speech.messages) == msgCount,
        )

        print("no object resolution required")
        fireNotification("ghost object", 3)
        check("notification without any object speaks", speech.messages[-1] == ("ghost object", None))

        print("snapshot fallback: no snapshot in params, cached one used")
        fireNotification("cached text", 0, withSnapshot=False, objId="cached1", cached=True)
        check("cached snapshot text spoken", speech.messages[-1] == ("cached text", 1))
        fireNotification("never seen before", 0, withSnapshot=False, objId="nope")
        check("unknown id with no snapshot stays silent", speech.messages[-1] != ("never seen before", None))

        print("non-notification events delegate to the stock handler")
        listener(Session(), "a11y.event", {"kind": "focus"})
        check("focus delegated", manager.stockEventsHandled == ["focus"])
        listener(Session(), "a11y.event", {"kind": "notification"})
        check("notification never reaches stock handler", manager.stockEventsHandled == ["focus"])

        print("patched WineObject.event_UIA_notification")
        beforeCancels = speech.cancelled
        obj = FakeWineObject()
        obj.event_UIA_notification(displayString="direct hit", notificationProcessing=1)
        check("patched event speaks", speech.messages[-1] == ("direct hit", None))
        check("patched event interrupts", speech.cancelled == beforeCancels + 1)
        obj.event_UIA_notification(displayString="", notificationProcessing=1)
        check(
                "patched event empty+interrupt cancels only",
                speech.cancelled == beforeCancels + 2 and speech.messages[-1] == ("direct hit", None),
        )
        obj.event_UIA_notification(notificationProcessing=2)
        check(
                "patched event without display string is silent",
                speech.cancelled == beforeCancels + 2 and speech.messages[-1] == ("direct hit", None),
        )

        print("say-all courtesy")
        speech.sayAll.SayAllHandler = types.SimpleNamespace(isRunning=lambda: True)
        beforeCancels = speech.cancelled
        fireNotification("during say all", 1)
        check(
                "say-all running: NOW instead of cancel",
                speech.messages[-1] == ("during say all", 2) and speech.cancelled == beforeCancels,
        )
        speech.sayAll.SayAllHandler = None

        print("session bookkeeping still happens")
        check("session ensured for notifications", len(manager.sessionsEnsured) >= 1)

        print("terminate restores everything")
        gp.terminate()
        check("listener restored", wineServer.listeners["a11y.event"] == [stockManagerHandler])
        check("manager attribute restored", manager._onA11yEvent == stockManagerHandler)
        check(
                "arbitrator restored",
                arbitrator.shouldAcceptWineEvent == stockShouldAccept,
        )
        check("WineObject event restored", FakeWineObject.event_UIA_notification is stockEvent)
        check(
                "background notification refused again after terminate",
                not arbitrator.shouldAcceptWineEvent(7, "notification", None),
        )
        listener = wineServer.listeners["a11y.event"][0]
        listener(
                Session(),
                "a11y.event",
                {"kind": "notification", "snapshot": {"id": "x", "liveText": "dropped", "notificationProcessing": 1}},
        )
        check("notification goes back to stock handler", manager.stockEventsHandled == ["focus", "notification"])

        print("no warnings or errors from the plugin")
        check("no log warnings", not log.warnings, str(log.warnings))
        check("no log errors", not log.errors, str(log.errors))

        print("manifest sanity")
        manifest = {}
        for line in (REPO_ROOT / "manifest.ini").read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                        key, value = line.split("=", 1)
                        manifest[key.strip()] = value.strip()
        for key in ("name", "summary", "author", "version", "platforms", "url"):
                check(f"manifest has {key}", bool(manifest.get(key)), str(manifest))
        check("manifest platform is linux", manifest.get("platforms") == "linux", manifest.get("platforms"))
        check("manifest name matches addon dir", manifest.get("name") == "notifyAll", manifest.get("name"))

        print()
        if failures:
                print(f"FAILED: {len(failures)} check(s): {failures}")
                return 1
        print("All checks passed.")
        return 0


if __name__ == "__main__":
        sys.exit(main())
