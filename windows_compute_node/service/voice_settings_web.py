"""Loopback-only preference page; never starts audio capture or changes providers."""

from __future__ import annotations

import base64
import hashlib
import html
import json
from pathlib import Path
from urllib.parse import parse_qs

from windows_compute_node.tray.voice_settings_window import (
    GROUPS,
    device_choices,
    form_values,
    live_text,
    profile_from_form,
)

PLUGIN_ID = "mediahub.voice_assistant"
PATH = "/voice-settings"
MAX_BODY = 65536


def plugin_for(handler):
    plugin = getattr(getattr(handler.api, "plugin_loader", None), "instances", {}).get(PLUGIN_ID)
    if plugin is not None and all(
        callable(getattr(plugin, name, None))
        for name in (
            "local_profile_read",
            "local_profile_save",
            "local_profile_devices",
            "local_live_status",
        )
    ):
        return plugin
    return None


def allowed(handler, *, write=False):
    if handler.client_address[0] not in ("127.0.0.1", "::1"):
        return False
    hosts = handler.headers.get_all("Host") or []
    port = handler.server.server_port
    if len(hosts) != 1 or hosts[0] not in (
        f"127.0.0.1:{port}",
        f"localhost:{port}",
        f"[::1]:{port}",
    ):
        return False
    origins = handler.headers.get_all("Origin") or []
    if origins and origins != ["http://" + hosts[0]]:
        return False
    if write and not origins:
        return False
    if handler.headers.get("Sec-Fetch-Site") == "cross-site":
        return False
    return True


def status_link(handler):
    if not allowed(handler) or plugin_for(handler) is None:
        return ""
    return (
        '<section class="plugin-status-section"><div class="plugin-status-title">Sprachas'
        'sistent / Jarvis</div>'
        '<div class="plugin-row"><a href="/voice-settings" style="color:#48c7ff">Sprachei'
        'nstellungen öffnen</a></div></section>'
    )


def _profile_path(handler):
    return Path(handler.api.runtime_dir) / "voice_profile.json"


def _send(handler, code, body, content_type="text/html; charset=utf-8"):
    raw = body.encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("X-Frame-Options", "DENY")
    handler.send_header("Referrer-Policy", "no-referrer")
    digest = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
    handler.send_header(
        "Content-Security-Policy",
        "default-src 'none'; style-src 'unsafe-inline'; "
        "script-src 'sha256-"
        + digest
        + "'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    )
    handler.end_headers()
    handler.wfile.write(raw)


def _json(handler, code, obj):
    _send(handler, code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")


CSS = (
    '\n:root{color-scheme:dark;font-family:"Segoe UI",system-ui,sans-serif;color:'
    '#f4f7fb;background:#0d1117}\n*{box-sizing:border-box}body{margin:0;padding:2'
    '4px}main{max-width:980px;margin:auto;background:#11151d;border:1px solid #2'
    '02938;border-radius:18px;padding:26px;box-shadow:0 22px 70px #0005}a{color:'
    '#48c7ff}header{display:flex;align-items:center;gap:16px;margin:12px 0 20px}'
    '.logo{width:56px;height:56px;display:grid;place-items:center;background:#17'
    '202c;color:#48c7ff;border-radius:14px;font-weight:800;font-size:30px}h1{fon'
    't-size:26px;margin:0}p,.muted{color:#8e9aaa;line-height:1.55}.status{backgr'
    'ound:#19212c;border-radius:12px;padding:14px;margin:14px 0}.notice{border-l'
    'eft:3px solid #48c7ff;padding:12px;background:#17202c;margin:12px 0}.error{'
    'border-color:#ef5b5b}.grid{display:grid;grid-template-columns:repeat(2,minm'
    'ax(0,1fr));gap:16px}fieldset{min-width:0;margin:0;padding:16px;background:#'
    '151b24;border:1px solid #212a36;border-radius:12px}legend{font-weight:700;c'
    'olor:#48c7ff;padding:0 7px}.field{display:flex;flex-direction:column;gap:5p'
    'x;margin:12px 0}label{font-size:14px;color:#c5cfdb}input,select{width:100%;'
    'font:inherit;background:#0d1117;color:#f4f7fb;border:1px solid #344156;bord'
    'er-radius:7px;padding:9px;min-width:0}input:focus,select:focus,button:focus'
    ',a:focus{outline:2px solid #48c7ff;outline-offset:2px}button{background:#1c'
    '6ea4;color:#fff;border:1px solid #2788c5;border-radius:8px;font:inherit;fon'
    't-weight:600;padding:11px 20px;cursor:pointer}.actions{display:flex;flex-wr'
    'ap:wrap;align-items:center;gap:16px;margin-top:20px}.foot{font-size:13px;ma'
    'rgin-top:22px}@media(max-width:700px){body{padding:10px}main{padding:16px}.'
    'grid{grid-template-columns:1fr}h1{font-size:22px}}\n'
)
SCRIPT = (
    "(()=>{const el=document.getElementById('live');let busy=false;async functio"
    "n poll(){if(busy)return;busy=true;try{const r=await fetch('/voice-settings/"
    "live',{cache:'no-store'});const d=await r.json();el.textContent=r.ok?d.stat"
    "us:'Sprachplugin nicht verfügbar';}catch{el.textContent='Status derzeit nic"
    "ht erreichbar';}finally{busy=false;}}poll();setInterval(poll,1500);})();"
)


def _page(content):
    return (
        '<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width, initial-scale=1"><title>MediaHub – Sprachassistent '
        '/ Jarvis</title><style>'
        + CSS
        + '</style></head><body><main><a href="/status">← Node-Status</a><header><div class'
        '="logo">M</div>'
        '<div><h1>Sprachassistent / Jarvis</h1><div class="muted">MediaHub Compute Node ·'
        ' Lokale Einstellungen</div></div></header>'
        + content
        + "</main></body></html>"
    )


def render(profile, devices, status, *, message="", error=False, device_warning="", controls=False):
    esc = html.escape
    values = form_values(profile)
    groups = []
    for group, rows in GROUPS:
        fields = []
        for path, label, kind, choices in rows:
            name = esc(path, quote=True)
            value = values[path]
            if kind == "bool":
                options = [("true", "Ein"), ("false", "Aus")]
                selected = "true" if value else "false"
            elif kind in ("choice", "intchoice", "device"):
                options = [
                    (str(v), str(v))
                    for v in (device_choices(devices, value) if kind == "device" else choices)
                ]
                selected = str(value)
            else:
                options = None
            if options is not None:
                widget = (
                    f'<select name="{name}" id="{name}">'
                    + "".join(
                        '<option value="'
                        + esc(v, quote=True)
                        + '"'
                        + (" selected" if v == selected else "")
                        + ">"
                        + esc(t)
                        + "</option>"
                        for v, t in options
                    )
                    + "</select>"
                )
            else:
                widget = (
                    f'<input name="{name}" id="{name}" '
                    f'value="{esc(str(value), quote=True)}" required>'
                )
            fields.append(
                f'<div class="field"><label for="{name}">{esc(label)}</label>{widget}</div>'
            )
        groups.append(
            "<fieldset><legend>" + esc(group) + "</legend>" + "".join(fields) + "</fieldset>"
        )
    notice = (
        '<div class="notice'
        + (" error" if error else "")
        + '" role="status">'
        + esc(message)
        + "</div>"
        if message
        else ""
    )
    expected = esc(json.dumps(profile, ensure_ascii=False, allow_nan=False), quote=True)
    actions = (
        (
            '<form method="post" action="/voice-settings/control" class="actions">'
            '<input type="hidden" name="expected" value="' + expected + '">'
            '<button name="action" value="manual">Manuell starten</button>'
            '<button name="action" value="wake">Hey Jarvis starten</button>'
            '<button name="action" value="stop">Sprachbetrieb stoppen</button></form>'
            "<p>Start verwendet das zuletzt gespeicherte Profil. Änderungen zuerst speichern. "
            'Für Chatverlauf bitte über den Mikrofonknopf oder Hey Jarvis in der lokalen '
            'Chatseite starten.</p>'
        )
        if controls
        else ""
    )
    return _page(
        '<p>Gemeinsames Sprachprofil mit dem Tray-Fenster. Speichern startet weder Mikrof'
        'on noch KI-Modelle. Die gespeicherten Providerprofile werden beim ausdrücklichen'
        ' Start geprüft.</p>'
        '<div class="status" id="live" aria-live="polite">'
        + esc(status)
        + "</div>"
        + notice
        + ("<p>" + esc(device_warning) + "</p>" if device_warning else "")
        + '<form method="post" action="/voice-settings"><input type="hidden" name="expected'
        '" value="'
        + expected
        + '">'
        '<div class="grid">'
        + "".join(groups)
        + '</div><div class="actions"><button type="submit">Einstellungen speichern</button>'
        '<a href="/voice-settings">Neu laden / Änderungen verwerfen</a></div></form>'
        + actions
        + '<p class="foot">Nur vom Node-PC erreichbar. Keine Fernaktivierung des Mikrofons.'
        ' Live-Status wird separat aktualisiert.</p><script>'
        + SCRIPT
        + "</script>"
    )


def _show(handler, plugin, message="", error=False, code=200):
    try:
        profile = plugin.local_profile_read(_profile_path(handler))
    except Exception:
        return _send(
            handler,
            409,
            _page("<p>Sprachprofil kann nicht gelesen werden. Keine Änderung vorgenommen.</p>"),
        )
    devices = []
    warning = ""
    try:
        devices = plugin.local_profile_devices()
        selected = profile.get("microphone_name")
        if selected and sum(d.get("name") == selected for d in devices) != 1:
            warning = "Gespeichertes Mikrofon fehlt oder ist nicht eindeutig. Bitte lokal prüfen."
    except Exception:
        warning = "Mikrofonliste nicht verfügbar. Gespeicherte Auswahl bleibt erhalten."
    try:
        status = live_text(plugin.local_live_status())
    except Exception:
        status = "Status derzeit nicht verfügbar."
    return _send(
        handler,
        code,
        render(
            profile,
            devices,
            status,
            message=message,
            error=error,
            device_warning=warning,
            controls=getattr(handler.api, "activity", None) is not None
            and callable(getattr(plugin, "local_profile_start_reviewed", None)),
        ),
    )


def visual_status(status):
    """Only a bounded state and synthesized output level, never audio or text."""
    state = status.get("state")
    local = status.get("local") or {}
    visual = status.get("playback_visual") or {}
    phase = "unavailable"
    level = 0
    if state == "busy":
        phase = "busy"
    elif state == "sleeping":
        phase = "suspended"
    elif state == "ready":
        if local.get("cleanup_uncertain"):
            phase = "error"
        elif visual.get("playing") is True:
            phase = "speaking"
            raw = visual.get("level")
            if type(raw) is int and 0 <= raw <= 100:
                level = raw
        elif local.get("running"):
            candidate = status.get("phase")
            phase = (
                candidate
                if candidate
                in (
                    "off",
                    "armed",
                    "listening",
                    "transcribing",
                    "thinking",
                    "blocked",
                    "error",
                    "suspended",
                    "closed",
                )
                else "preparing"
                if candidate == "speaking"
                else "unavailable"
            )
        else:
            phase = "error" if local.get("last_result") == "failed" else "off"
    return {"phase": phase, "level": level}


def handle_get(handler, *, live=False):
    if not allowed(handler):
        return _json(handler, 403, {"error": "local_only"})
    plugin = plugin_for(handler)
    if plugin is None:
        return (
            _json(handler, 404, {"error": "voice_plugin_unavailable"})
            if live
            else _send(handler, 404, _page("<p>Kompatibles Sprachplugin nicht geladen.</p>"))
        )
    if live:
        try:
            snapshot = plugin.local_live_status()
            return _json(handler, 200, {"status": live_text(snapshot), **visual_status(snapshot)})
        except Exception:
            return _json(handler, 503, {"error": "status_unavailable"})
    return _show(handler, plugin)


def parse_form(raw):
    values = parse_qs(
        raw.decode("utf-8"),
        keep_blank_values=True,
        strict_parsing=True,
        max_num_fields=40,
        encoding="utf-8",
        errors="strict",
    )
    required = {p for _, rows in GROUPS for p, _, _, _ in rows} | {"expected"}
    if set(values) != required or any(len(v) != 1 for v in values.values()):
        raise ValueError("invalid_fields")
    expected = json.loads(values.pop("expected")[0])
    if not isinstance(expected, dict):
        raise ValueError("invalid_profile")
    form = {k: v[0] for k, v in values.items()}
    for _, rows in GROUPS:
        for path, _, kind, _ in rows:
            if kind == "bool":
                if form[path] not in ("true", "false"):
                    raise ValueError("invalid_switch")
                form[path] = form[path] == "true"
    return expected, profile_from_form(expected, form)


def handle_save(handler):
    if not allowed(handler, write=True):
        return _json(handler, 403, {"error": "local_origin_required"})
    plugin = plugin_for(handler)
    if plugin is None:
        return _json(handler, 404, {"error": "voice_plugin_unavailable"})
    try:
        lengths = handler.headers.get_all("Content-Length") or []
        if (
            len(lengths) != 1
            or handler.headers.get("Transfer-Encoding")
            or handler.headers.get_content_type() != "application/x-www-form-urlencoded"
        ):
            raise ValueError("invalid_request")
        n = int(lengths[0])
        if not 0 < n <= MAX_BODY:
            raise ValueError("invalid_length")
        handler.connection.settimeout(10)
        raw = handler.rfile.read(n)
        if len(raw) != n:
            raise ValueError("incomplete_body")
        expected, candidate = parse_form(raw)
    except (ValueError, TypeError, KeyError, OverflowError, OSError):
        return _show(handler, plugin, "Ungültige Eingabe. Nicht gespeichert.", error=True, code=400)
    try:
        if plugin_for(handler) is not plugin:
            raise RuntimeError("plugin_changed")
        plugin.local_profile_save(_profile_path(handler), candidate, expected=expected)
    except (ValueError, TypeError, KeyError, OverflowError):
        return _show(
            handler, plugin, "Ungültiges Sprachprofil. Nicht gespeichert.", error=True, code=400
        )
    except Exception:
        return _show(
            handler,
            plugin,
            "Speichern nicht möglich. Profil eventuell zwischenzeitlich geändert. Bitte neu laden.",
            error=True,
            code=409,
        )
    return _show(
        handler,
        plugin,
        "Gespeichert. Noch nicht auf laufende Provider angewendet; Mikrofon unverändert.",
    )


def handle_control(handler):
    """Explicit loopback POST only; never forwarded by the chat/LAN bridge."""
    if not allowed(handler, write=True):
        return _json(handler, 403, {"error": "local_origin_required"})
    plugin = plugin_for(handler)
    activity = getattr(handler.api, "activity", None)
    if (
        plugin is None
        or activity is None
        or not callable(getattr(plugin, "local_profile_start_reviewed", None))
    ):
        return _json(handler, 404, {"error": "local_voice_unavailable"})
    try:
        lengths = handler.headers.get_all("Content-Length") or []
        if (
            len(lengths) != 1
            or handler.headers.get("Transfer-Encoding")
            or handler.headers.get_content_type() != "application/x-www-form-urlencoded"
        ):
            raise ValueError("invalid_request")
        n = int(lengths[0])
        if not 0 < n <= MAX_BODY:
            raise ValueError("invalid_length")
        handler.connection.settimeout(10)
        raw = handler.rfile.read(n)
        if len(raw) != n:
            raise ValueError("incomplete_body")
        fields = parse_qs(
            raw.decode("utf-8"),
            strict_parsing=True,
            max_num_fields=2,
            encoding="utf-8",
            errors="strict",
        )
        if set(fields) != {"action", "expected"} or any(len(v) != 1 for v in fields.values()):
            raise ValueError("invalid_fields")
        action = fields["action"][0]
        expected = json.loads(fields["expected"][0])
        if action not in ("manual", "wake", "stop") or not isinstance(expected, dict):
            raise ValueError("invalid_action")
    except (ValueError, TypeError, KeyError, OSError):
        return _json(handler, 400, {"error": "invalid_control_request"})
    try:
        if plugin_for(handler) is not plugin:
            raise RuntimeError("plugin_changed")
        if action == "stop":
            plugin.stop_local()
            message = "Stopp bestätigt."
        else:
            result = plugin.local_profile_start_reviewed(
                _profile_path(handler), action, expected=expected, activity=activity
            )
            if result.get("accepted") is not True:
                raise RuntimeError("start_not_confirmed")
            message = "Start angenommen. Live-Status beachten."
    except Exception as exc:
        return _show(
            handler, plugin, "Sprachsteuerung nicht möglich: " + str(exc), error=True, code=409
        )
    return _show(handler, plugin, message)


def handle_chat(handler):
    """Authenticated loopback bridge only; no network jobs or browser capture."""
    if not allowed(handler, write=True):
        return _json(handler, 403, {"error": "local_origin_required"})
    try:
        authorized = handler.api.token_store.validate(handler._bearer_token())
    except Exception:
        authorized = False
    if not authorized:
        return _json(handler, 401, {"error": "local_bridge_token_required"})
    plugin = plugin_for(handler)
    activity = getattr(handler.api, "activity", None)
    if (
        plugin is None
        or activity is None
        or not all(
            callable(getattr(plugin, x, None))
            for x in ("local_chat_events", "local_chat_stop", "local_profile_start_reviewed")
        )
    ):
        return _json(handler, 503, {"error": "voice_plugin_unavailable"})
    try:
        lengths = handler.headers.get_all("Content-Length") or []
        if (
            len(lengths) != 1
            or handler.headers.get("Transfer-Encoding")
            or handler.headers.get_content_type() != "application/json"
        ):
            raise ValueError()
        size = int(lengths[0])
        if not 0 < size <= 24576:
            raise ValueError()
        handler.connection.settimeout(10)
        raw = handler.rfile.read(size)
        if len(raw) != size:
            raise ValueError()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError()
        action = data.get("action")
        session = data.get("session")
        if (
            not isinstance(session, str)
            or len(session) != 32
            or any(c not in "0123456789abcdef" for c in session)
        ):
            raise ValueError()
        if action == "start":
            if set(data) - {"history"} != {"action", "session", "mode"} or data["mode"] not in (
                "manual",
                "wake",
            ):
                raise ValueError()
        elif action in ("poll", "stop"):
            optional = {"history"} if action == "poll" else set()
            if (
                set(data) - optional != {"action", "session", "after"}
                or type(data["after"]) is not int
                or not 0 <= data["after"] <= 2**53 - 1
            ):
                raise ValueError()
        else:
            raise ValueError()
        if "history" in data:
            history = data["history"]
            if not isinstance(history, list) or len(history) > 12:
                raise ValueError()
            total = 0
            for item in history:
                if (
                    not isinstance(item, dict)
                    or set(item) != {"role", "content"}
                    or item["role"] not in ("user", "assistant")
                    or not isinstance(item["content"], str)
                    or not item["content"].strip()
                ):
                    raise ValueError()
                total += len(item["content"].encode("utf-8"))
            if total > 2000:
                raise ValueError()
    except (ValueError, TypeError, KeyError, OSError):
        return _json(handler, 400, {"error": "invalid_chat_control"})
    try:
        if plugin_for(handler) is not plugin:
            raise RuntimeError("plugin_changed")
        if action == "start":
            expected = plugin.local_profile_read(_profile_path(handler))
            result = plugin.local_profile_start_reviewed(
                _profile_path(handler),
                data["mode"],
                expected=expected,
                activity=activity,
                chat_session=session,
                **({"chat_history": data["history"]} if "history" in data else {}),
            )
            if result.get("accepted") is not True:
                raise RuntimeError("start_not_confirmed")
            return _json(handler, 200, {"accepted": True})
        result = (plugin.local_chat_stop if action == "stop" else plugin.local_chat_events)(
            session, data["after"], **({"history": data["history"]} if "history" in data else {})
        )
        return _json(handler, 200, result)
    except Exception as exc:
        return _json(handler, 409, {"error": str(exc)[:500]})


def handle_network(handler):
    """Fixed loopback bridge; no local capture or arbitrary provider/asset selection."""
    if not allowed(handler, write=True):
        return _json(handler, 403, {"error": "local_origin_required"})
    try:
        authorized = handler.api.token_store.validate(handler._bearer_token())
    except Exception:
        authorized = False
    if not authorized:
        return _json(handler, 401, {"error": "local_bridge_token_required"})
    plugin = plugin_for(handler)
    if plugin is None or not callable(getattr(plugin, "network_inference", None)):
        return _json(handler, 503, {"error": "Voice Assistant fehlt oder muss aktualisiert werden"})

    def profile_response():
        profile = plugin.local_profile_read(_profile_path(handler))
        try:
            devices = plugin.local_profile_devices()
        except Exception:
            devices = []
        choices = device_choices(devices, form_values(profile)["microphone_name"])
        return {"profile": profile, "groups": GROUPS, "node_microphones": choices}

    try:
        lengths = handler.headers.get_all("Content-Length") or []
        if (
            len(lengths) != 1
            or handler.headers.get("Transfer-Encoding")
            or handler.headers.get_content_type() != "application/json"
        ):
            raise ValueError()
        size = int(lengths[0])
        if not 0 < size <= 1024 * 1024:
            raise ValueError()
        handler.connection.settimeout(15)
        raw = handler.rfile.read(size)
        if len(raw) != size:
            raise ValueError()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError()
        action = data.get("action")
        if action == "profile" and set(data) == {"action"}:
            return _json(handler, 200, profile_response())
        if action == "save" and set(data) == {"action", "expected", "values"}:
            expected, values = data["expected"], data["values"]
            if not isinstance(expected, dict) or not isinstance(values, dict):
                raise ValueError()
            if set(values) != {row[0] for _, rows in GROUPS for row in rows}:
                raise ValueError()
            if values["microphone_name"] not in profile_response()["node_microphones"]:
                raise ValueError()
            profile = profile_from_form(expected, values)
            plugin.local_profile_save(_profile_path(handler), profile, expected=expected)
            return _json(handler, 200, profile_response())
        if action == "synthesize":
            if (
                set(data) != {"action", "text"}
                or not isinstance(data["text"], str)
                or not 0 < len(data["text"]) <= 1000
            ):
                raise ValueError()
        elif action == "chat":
            messages = data.get("messages")
            if (
                set(data) != {"action", "messages"}
                or not isinstance(messages, list)
                or not 1 <= len(messages) <= 40
            ):
                raise ValueError()
            if any(
                not isinstance(m, dict)
                or set(m) != {"role", "content"}
                or m["role"] not in ("user", "assistant")
                or not isinstance(m["content"], str)
                or not 0 < len(m["content"]) <= 50000
                for m in messages
            ):
                raise ValueError()
            if messages[-1]["role"] != "user":
                raise ValueError()
        elif action == "transcribe":
            if (
                set(data) != {"action", "audio_wav_b64", "reuse_model", "vad_filter", "hotwords"}
                or not isinstance(data["audio_wav_b64"], str)
                or len(data["audio_wav_b64"]) > 950000
                or type(data["reuse_model"]) is not bool
                or type(data["vad_filter"]) is not bool
                or not isinstance(data["hotwords"], str)
                or len(data["hotwords"]) > 500
            ):
                raise ValueError()
        else:
            raise ValueError()
    except (ValueError, TypeError, KeyError, OSError):
        return _json(handler, 400, {"error": "Ungültige Jarvis-Anfrage oder Einstellungen"})
    except RuntimeError as exc:
        return _json(handler, 409, {"error": str(exc)[:500]})
    try:
        if plugin_for(handler) is not plugin:
            raise RuntimeError("plugin_changed")
        return _json(
            handler, 200,
            plugin.network_inference(
                _profile_path(handler), action, data, activity=handler.api.activity
            ),
        )
    except Exception as exc:
        return _json(handler, 409, {"error": str(exc)[:500]})
