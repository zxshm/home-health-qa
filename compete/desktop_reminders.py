"""由本机 Windows 负责定时通知。不常驻、不存口令，不把健康资料交给系统。"""

import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from flask import current_app, g, request

_sync = threading.Lock()

# 代码固定，只有时间戳、不透明标识和应用路径经标准输入传入。
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$data = [Console]::In.ReadToEnd() | ConvertFrom-Json
[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
[void][Windows.UI.Notifications.ScheduledToastNotification,Windows.UI.Notifications,ContentType=WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]
$hub = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($data.app)
function Get-OwnReminders {
    $hub.GetScheduledToastNotifications() | Where-Object { $_.Id -and $_.Id.StartsWith($data.prefix) }
}
$want = @($data.queue | Where-Object { $_.id })
$kept = @{}
foreach ($item in @(Get-OwnReminders)) {
    if (($want.id -notcontains $item.Id) -or $kept.ContainsKey($item.Id)) {
        $hub.RemoveFromSchedule($item)
    } else {
        $kept[$item.Id] = $true
    }
}
foreach ($entry in $want) {
    if ($kept.ContainsKey($entry.id)) { continue }
    $doc = [Windows.Data.Xml.Dom.XmlDocument]::new()
    $doc.LoadXml('<toast><visual><binding template="ToastGeneric"><text>日程提醒</text><text>有一项任务到期，方便时打开健康对话查看。</text></binding></visual></toast>')
    $when = [DateTimeOffset]::FromUnixTimeSeconds([long]$entry.time)
    $toast = [Windows.UI.Notifications.ScheduledToastNotification]::new($doc,$when)
    $toast.Id = $entry.id
    $hub.AddToSchedule($toast)
}
$result = @(Get-OwnReminders)
if ($result.Count -ne $want.Count) { throw 'count' }
foreach ($entry in $want) {
    if ($result.Id -notcontains $entry.id) { throw 'missing' }
}
Write-Output ('OK:' + $result.Count)
"""


def enabled():
    return bool(
        sys.platform == "win32"
        and current_app.config.get("DESKTOP_REMINDERS")
        and not g.mobile
        and request.remote_addr in ("127.0.0.1", "::1")
    )


def schedule(key, times):
    prefix = "hh" + base64.urlsafe_b64encode(hashlib.sha256(key + b":review").digest()).decode()[:8]
    queue = [
        dict(
            id=prefix + base64.urlsafe_b64encode(hashlib.sha256(str(ts).encode()).digest()).decode()[:5],
            time=ts,
        )
        for ts in sorted(set(times))
        if ts > time.time() + 2
    ]
    payload = json.dumps(dict(prefix=prefix, app=sys.executable, queue=queue)).encode("ascii")
    ps = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    done = subprocess.run(
        [
            str(ps),
            "-NoLogo",
            "-NonInteractive",
            "-NoProfile",
            "-WindowStyle",
            "Hidden",
            "-EncodedCommand",
            base64.b64encode(SCRIPT.encode("utf-16le")).decode("ascii"),
        ],
        input=payload,
        capture_output=True,
        timeout=12,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if done.returncode or done.stdout.strip() != f"OK:{len(queue)}".encode():
        raise RuntimeError("系统通知队列未通过核验")
    return len(queue)


def reconcile(response):
    """每次写入后重新读取已提交状态，避免两个页面同时改期时覆盖较新的队列。"""
    from companion import preferences, get_items
    import clock_reminders, routine

    if (
        response.status_code != 200
        or not enabled()
        or not g.client.account
        or request.endpoint
        not in {"personal.chat", "personal.memory", "personal.undo", "personal.settings", "personal.jobs"}
    ):
        return response
    if request.method == "GET" and request.endpoint != "personal.settings":
        return response
    if request.endpoint == "personal.chat" and not response.get_json().get("refresh"):
        return response
    with _sync:
        cfg = preferences()
        if not (cfg.get("desktop") or getattr(g, "clear_desktop", False)):
            return response
        try:
            times = (
                [n["dueEpoch"] for n in get_items() if n["kind"] == "plan" and n["dueEpoch"]]
                if cfg.get("desktop")
                else []
            )
            if cfg.get("desktop"):
                times += clock_reminders.notification_times(clock_reminders.listing(),routine.now())
            count = schedule(g.client.key, times)
            response.headers["X-Review-Queue"] = str(count)
        except Exception:
            # 不因操作系统通知失败而重发已提交的咨询或打卡。
            response.headers["X-Review-Queue"] = "error"
    return response
