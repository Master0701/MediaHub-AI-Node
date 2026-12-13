"""Local preferences editor. No capture, installation, or provider activation."""

from __future__ import annotations

import logging
import threading
import tkinter as tk
from copy import deepcopy
from pathlib import Path
from queue import Empty, SimpleQueue
from tkinter import messagebox, ttk

# Field paths and display units, with the canonical validator in the plugin.
GROUPS = (
    (
        "Allgemein",
        (
            ("enabled", "Sprachassistent erlauben", "bool", ()),
            ("manual_allowed", "Manuelle Aktivierung erlauben", "bool", ()),
            ("wake_allowed", "Wake-Word-Aktivierung erlauben", "bool", ()),
            ("tts_enabled", "Sprachausgabe erlauben", "bool", ()),
            ("wake_word", "Aktivierungswort (passendes Modell erforderlich)", "str", ()),
            ("wake_threshold", "Wake-Erkennungsschwelle (0,05–0,99)", "float", ()),
            ("microphone_name", "Mikrofon", "device", ()),
        ),
    ),
    (
        "KI-Modelle",
        (
            (
                "speech_model",
                "Whisper-Modell",
                "choice",
                ("tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"),
            ),
            ("speech_backend", "Whisper-Ausführung", "choice", ("auto", "cpu", "cuda")),
            ("chat_backend", "Interaktions-KI-Ausführung", "choice", ("auto", "cpu", "cuda")),
            ("chat_context", "KI-Kontext (Tokens)", "intchoice", ("4096", "8192", "16384")),
            ("speech_idle_seconds", "Whisper-Haltezeit (10–3600 s)", "int", ()),
            ("chat_idle_seconds", "KI-Haltezeit (10–3600 s)", "int", ()),
        ),
    ),
    (
        "Stimme",
        (
            ("piper_backend", "Piper-Ausführung", "choice", ("auto", "cpu", "cuda")),
            ("piper_cpu_fallback", "CPU-Fallback erlauben", "bool", ()),
            ("tts.voice_id", "Stimme", "choice", ("jarvis-high", "jarvis-medium")),
            ("tts.speed", "Sprechgeschwindigkeit (%)", "percent", ()),
            ("tts.volume", "Lautstärke (%)", "percent", ()),
            ("tts.noise_factor", "Lautvariation (%)", "percent", ()),
            ("tts.rhythm_factor", "Rhythmusvariation (%)", "percent", ()),
        ),
    ),
    (
        "Aufnahme",
        (
            ("capture.minimum_rms", "Minimaler Pegel (RMS)", "int", ()),
            ("capture.noise_multiplier", "Umgebungsgeräusch-Faktor", "float", ()),
            ("capture.silence_frames", "Sprechpause (Sekunden)", "seconds", ()),
            ("capture.max_frames", "Maximale Aufnahme (Sekunden)", "seconds", ()),
            ("capture.minimum_voiced_frames", "Minimale Sprechdauer (Sekunden)", "seconds", ()),
            ("capture.manual_pre_frames", "Manueller Vorpuffer (Sekunden)", "seconds", ()),
            ("capture.manual_tail_frames", "Manueller Nachlauf (Sekunden)", "seconds", ()),
        ),
    ),
)
DEFAULT_DEVICE = "Windows-Standardgerät"


def _get(profile, path):
    obj = profile
    for part in path.split("."):
        obj = obj[part]
    return obj


def _set(profile, path, value):
    parts = path.split(".")
    obj = profile
    for part in parts[:-1]:
        obj = obj[part]
    obj[parts[-1]] = value


def format_value(value, kind):
    if kind == "bool":
        return value
    if kind == "device":
        return DEFAULT_DEVICE if value is None else value
    if kind == "percent":
        return format(value * 100, ".12g")
    if kind == "seconds":
        return format(value / 10, ".12g")
    return str(value)


def parse_value(raw, kind):
    if kind == "bool":
        if type(raw) is not bool:
            raise ValueError("Ungültiger Schalter")
        return raw
    value = str(raw).strip()
    if kind == "device":
        return None if value == DEFAULT_DEVICE else value
    if kind in ("int", "intchoice"):
        return int(value)
    if kind in ("float", "percent", "seconds"):
        number = float(value.replace(",", "."))
        if kind == "percent":
            return number / 100
        if kind == "seconds":
            frames = round(number * 10)
            if abs(frames - number * 10) > 1e-8:
                raise ValueError("Nur Schritte von 0,1 Sekunden möglich")
            return frames
        return number
    return value


def form_values(profile):
    return {
        path: format_value(_get(profile, path), kind)
        for _, rows in GROUPS
        for path, _, kind, _ in rows
    }


def profile_from_form(original, values):
    profile = deepcopy(original)
    for _, rows in GROUPS:
        for path, label, kind, _ in rows:
            try:
                _set(profile, path, parse_value(values[path], kind))
            except (ValueError, TypeError, OverflowError) as exc:
                raise ValueError(f"{label}: {exc}") from exc
    return profile


def device_choices(devices, selected):
    # Windows waveIn names may be truncated or identical; retain a missing
    # saved name and never substitute a different microphone implicitly.
    names = sorted(
        {
            d["name"]
            for d in devices
            if isinstance(d.get("name"), str) and d["name"] and d["name"] != DEFAULT_DEVICE
        }
    )
    if selected and selected not in names and selected != DEFAULT_DEVICE:
        names.append(selected)
    return [DEFAULT_DEVICE, *names]


PHASE_LABELS = {
    "off": "Aus",
    "armed": "Warte auf Aktivierungswort",
    "listening": "Höre zu",
    "transcribing": "Spracherkennung",
    "thinking": "Interaktions-KI",
    "speaking": "Sprachausgabe",
    "blocked": "Blockiert",
    "error": "Fehler",
    "suspended": "Sleep",
    "closed": "Beendet",
}


def live_text(status):
    state = status.get("state")
    if state == "busy":
        return "Node beschäftigt – Status momentan nicht verfügbar."
    if state not in ("ready", "sleeping"):
        return "Sprachplugin nicht bereit."
    local = status.get("local", {})
    if local.get("cleanup_uncertain"):
        phase = "Mikrofon-/Worker-Freigabe unbestätigt"
    elif state == "sleeping":
        phase = "Sleep"
    elif local.get("running"):
        phase = PHASE_LABELS.get(status.get("phase"), "Aktiv")
    else:
        phase = "Aus" if local.get("last_result") != "failed" else "Fehler"
    speech = "registriert" if status.get("speech_registered") else "fehlt/nicht bereit"
    chat = "registriert" if status.get("chat_registered") else "fehlt/nicht bereit"
    requested = status.get("piper_requested_backend")
    actual = status.get("piper_last_backend")
    label = {"cpu": "CPU", "cuda": "CUDA", "auto": "Auto"}
    piper = ""
    if isinstance(requested, str) and requested in label:
        used = (
            label.get(actual, "noch nicht ausgefuehrt")
            if isinstance(actual, str)
            else "noch nicht ausgefuehrt"
        )
        piper = f" · Piper: {label[requested]} / zuletzt: {used}"
    return f"{phase} · Dialoge: {local.get('turns', 0)} · Whisper: {speech} · KI: {chat}" + piper


class VoiceSettingsWindow:
    def __init__(
        self, *, gui_host, profile_path: Path, plugin_provider, on_saved=None, activity=None
    ):
        self.gui_host = gui_host
        self.profile_path = Path(profile_path)
        self.plugin_provider = plugin_provider
        self.on_saved = on_saved
        self.activity = activity
        self._start_buttons = []
        self._start_thread = None
        self._start_results = SimpleQueue()
        self._window = None
        self._vars = {}
        self._plugin = None
        self._original = None
        self._device_box = None
        self._status = None
        self._live = None
        self._timer = None
        self._stop_button = None
        self._stop_thread = None
        self._stop_results = SimpleQueue()

    def available(self):
        plugin = self.plugin_provider()
        return plugin is not None and all(
            callable(getattr(plugin, name, None))
            for name in ("local_profile_read", "local_profile_save", "local_profile_devices")
        )

    def show(self):
        self.gui_host.submit(self._show)

    def close(self):
        window, self._window = self._window, None
        if window is not None and self._timer is not None:
            window.after_cancel(self._timer)
        self._timer = None
        self._live = None
        self._stop_button = None
        self._start_buttons = []
        self._vars.clear()
        self._device_box = None
        self._plugin = None
        self._original = None
        self._status = None
        if window is not None:
            window.destroy()

    def _poll_live(self):
        self._timer = None
        if self._window is None or self._live is None:
            return
        try:
            while True:
                plugin, error = self._stop_results.get_nowait()
                if plugin is self._plugin:
                    self._status.set(
                        "Stopp bestätigt." if error is None else "Stopp nicht bestätigt: " + error
                    )
        except Empty:
            pass
        try:
            while True:
                plugin, error = self._start_results.get_nowait()
                if plugin is self._plugin:
                    self._status.set(
                        "Start angenommen. Live-Status beachten."
                        if error is None
                        else "Start nicht möglich: " + error
                    )
        except Empty:
            pass
        try:
            if self.plugin_provider() is not self._plugin:
                raise RuntimeError("Plugin neu geladen. Fenster erneut öffnen.")
            reader = getattr(self._plugin, "local_live_status", None)
            if not callable(reader):
                raise RuntimeError("Live-Status noch nicht unterstützt.")
            status = reader()
            self._live.set(live_text(status))
            local = status.get("local", {})
            active = bool(local.get("running") or local.get("cleanup_uncertain"))
            pending = bool(self._start_thread and self._start_thread.is_alive())
            stopping = bool(self._stop_thread and self._stop_thread.is_alive())
            self._stop_button.configure(
                state="normal" if active and not pending and not stopping else "disabled"
            )
            for button in self._start_buttons:
                button.configure(
                    state="normal"
                    if status.get("state") == "ready"
                    and not active
                    and not pending
                    and not stopping
                    else "disabled"
                )
        except Exception as exc:
            self._live.set(str(exc))
            self._stop_button.configure(state="disabled")
            for button in self._start_buttons:
                button.configure(state="disabled")
        self._timer = self._window.after(500, self._poll_live)

    def _start_voice(self, mode):
        try:
            plugin = self._plugin
            if plugin is None or self.plugin_provider() is not plugin or self.activity is None:
                raise RuntimeError("Lokaler Node-Start nicht verfügbar.")
            if any(t and t.is_alive() for t in (self._start_thread, self._stop_thread)):
                raise RuntimeError("Sprachsteuerung beschäftigt.")
            values = {key: var.get() for key, var in self._vars.items()}
            if profile_from_form(self._original, values) != self._original:
                raise ValueError("Bitte zuerst die geänderten Einstellungen speichern.")
            from copy import deepcopy

            expected = deepcopy(self._original)
            for button in self._start_buttons:
                button.configure(state="disabled")
            self._status.set("Lokaler Start angefordert …")

            def run():
                try:
                    if self.plugin_provider() is not plugin:
                        raise RuntimeError("Plugin neu geladen.")
                    result = plugin.local_profile_start_reviewed(
                        self.profile_path, mode, expected=expected, activity=self.activity
                    )
                    if result.get("accepted") is not True:
                        raise RuntimeError("Start nicht bestätigt.")
                except Exception as exc:
                    self._start_results.put((plugin, str(exc)))
                else:
                    self._start_results.put((plugin, None))

            self._start_thread = threading.Thread(target=run, name="voice-gui-start", daemon=True)
            self._start_thread.start()
        except Exception as exc:
            self._status.set(f"Start nicht möglich: {exc}")

    def _stop_voice(self):
        plugin = self._plugin
        if plugin is None or self.plugin_provider() is not plugin:
            return
        if self._stop_thread and self._stop_thread.is_alive():
            return
        self._stop_button.configure(state="disabled")
        self._status.set("Lokaler Stopp angefordert …")
        results = self._stop_results

        def run():
            try:
                plugin.stop_local()
            except Exception as exc:
                results.put((plugin, str(exc)))
            else:
                results.put((plugin, None))

        self._stop_thread = threading.Thread(target=run, name="voice-gui-stop", daemon=True)
        self._stop_thread.start()

    def _preflight(self, mode):
        try:
            if self.plugin_provider() is not self._plugin:
                raise RuntimeError("Plugin neu geladen. Fenster erneut öffnen.")
            values = {key: var.get() for key, var in self._vars.items()}
            if profile_from_form(self._original, values) != self._original:
                raise ValueError("Bitte zuerst die geänderten Einstellungen speichern.")
            result = self._plugin.local_profile_preflight(
                self.profile_path, mode, expected=self._original
            )
            if not result["ok"]:
                raise RuntimeError(result["reason"])
            self._status.set(
                'Grundprüfung OK. Modelle, Backends und Lizenzen noch nicht geprüft. Kein'
                'e Aufnahme gestartet.'
            )
        except Exception as exc:
            self._status.set(f"Vorprüfung nicht bestanden: {exc}")

    def _refresh_devices(self):
        if self._device_box is None:
            return
        current = self._vars["microphone_name"].get()
        try:
            devices = self._plugin.local_profile_devices()
            self._device_box.configure(values=device_choices(devices, current))
            if current != DEFAULT_DEVICE:
                matches = sum(d.get("name") == current for d in devices)
                if matches != 1:
                    self._status.set(
                        "Gespeichertes Mikrofon fehlt oder ist nicht eindeutig. Bitte prüfen."
                    )
                    return
            self._status.set("Geräteliste aktualisiert – keine Aufnahme gestartet.")
        except Exception as exc:
            self._status.set(f"Geräteliste nicht verfügbar: {exc}")

    def _save(self):
        try:
            if self.plugin_provider() is not self._plugin:
                raise RuntimeError("Plugin wurde neu geladen. Fenster schließen und erneut öffnen.")
            values = {key: var.get() for key, var in self._vars.items()}
            profile = profile_from_form(self._original, values)
            self._plugin.local_profile_save(self.profile_path, profile, expected=self._original)
            self._original = profile
        except Exception as exc:
            messagebox.showerror("Sprachprofil", f"Nicht gespeichert: {exc}", parent=self._window)
            return
        self._status.set(
            "Gespeichert. Noch nicht auf laufende Provider angewendet; Mikrofon bleibt unverändert."
        )
        if self.on_saved is not None:
            self.on_saved()

    def _show(self):
        if self._window is not None and self._window.winfo_exists():
            self._window.lift()
            self._window.focus_force()
            return
        try:
            plugin = self.plugin_provider()
            if plugin is None or not self.available():
                raise RuntimeError(
                    "Voice-Assistant-Plugin fehlt oder unterstützt die Einstellungen noch nicht."
                )
            profile = plugin.local_profile_read(self.profile_path)
            values = form_values(profile)
        except Exception as exc:
            messagebox.showerror("Sprachassistent / Jarvis", str(exc), parent=self.gui_host.root)
            return
        self._plugin = plugin
        self._original = profile
        window = tk.Toplevel(self.gui_host.root)
        self._window = window
        window.title("MediaHub – Sprachassistent / Jarvis")
        window.geometry("760x700")
        window.minsize(650, 645)
        window.configure(bg="#11151d")
        window.protocol("WM_DELETE_WINDOW", self.close)
        try:
            tk.Label(
                window,
                text="Sprachassistent / Jarvis",
                font=("Segoe UI", 16, "bold"),
                fg="#f4f7fb",
                bg="#11151d",
            ).pack(anchor="w", padx=18, pady=(14, 4))
            tk.Label(
                window,
                text=(
                    'Lokales Sprachprofil · Speichern startet keine Aufnahme und keine KI-Mod'
                    'elle.'
                ),
                fg="#8e9aaa",
                bg="#11151d",
                wraplength=650,
                justify="left",
            ).pack(anchor="w", padx=18, pady=(0, 12))
            style = ttk.Style(window)
            style.configure("Voice.TFrame", background="#171d26")
            style.configure("Voice.TLabel", background="#171d26", foreground="#f4f7fb")
            style.configure("Voice.TCheckbutton", background="#171d26", foreground="#f4f7fb")
            style.map("Voice.TCheckbutton", background=[("active", "#273142")])
            style.configure("Voice.TNotebook", background="#11151d", borderwidth=0)
            style.configure("Voice.TNotebook.Tab", padding=(12, 7))
            style.map(
                "Voice.TNotebook.Tab",
                background=[("selected", "#273142")],
                foreground=[("selected", "#48c7ff")],
            )
            style.configure("Voice.TButton", padding=(8, 5))
            book = ttk.Notebook(window, style="Voice.TNotebook")
            book.pack(fill="both", expand=True, padx=18, pady=4)
            for group, rows in GROUPS:
                panel = ttk.Frame(book, style="Voice.TFrame", padding=12)
                book.add(panel, text=group)
                panel.columnconfigure(1, weight=1)
                for index, (path, label, kind, choices) in enumerate(rows):
                    ttk.Label(panel, style="Voice.TLabel", text=label, wraplength=280).grid(
                        row=index, column=0, sticky="w", pady=6, padx=(0, 12)
                    )
                    if kind == "bool":
                        var = tk.BooleanVar(window, value=values[path])
                        widget = ttk.Checkbutton(panel, style="Voice.TCheckbutton", variable=var)
                    else:
                        var = tk.StringVar(window, value=values[path])
                        if kind in ("choice", "intchoice", "device"):
                            widget = ttk.Combobox(
                                panel, textvariable=var, values=choices, state="readonly"
                            )
                            if kind == "device":
                                self._device_box = widget
                                widget.configure(values=device_choices([], values[path]))
                        else:
                            widget = ttk.Entry(panel, textvariable=var)
                    self._vars[path] = var
                    widget.grid(row=index, column=1, sticky="ew", pady=6)
                if group == "Allgemein":
                    ttk.Button(
                        panel,
                        style="Voice.TButton",
                        text="Mikrofone aktualisieren",
                        command=self._refresh_devices,
                    ).grid(row=len(rows), column=1, sticky="e", pady=8)
                elif group == "KI-Modelle":
                    ttk.Label(
                        panel,
                        style="Voice.TLabel",
                        text=(
                            'Auswahl ist ein Wunschprofil. Installierte Modelle und verfügbar'
                            'e Backends werden erst beim Anwenden geprüft.'
                        ),
                        wraplength=570,
                    ).grid(row=len(rows), column=0, columnspan=2, sticky="w", pady=12)
            self._status = tk.StringVar(
                window, value="Bereit zum Bearbeiten. Keine Aufnahme aktiv."
            )
            tk.Label(
                window,
                textvariable=self._status,
                fg="#f4f7fb",
                bg="#11151d",
                wraplength=650,
                justify="left",
            ).pack(fill="x", padx=18, pady=8)
            buttons = ttk.Frame(window, style="Voice.TFrame", padding=(10, 6))
            buttons.pack(fill="x", padx=18, pady=(0, 12))
            ttk.Button(buttons, style="Voice.TButton", text="Schließen", command=self.close).pack(
                side="right"
            )
            ttk.Button(buttons, style="Voice.TButton", text="Speichern", command=self._save).pack(
                side="right", padx=8
            )
            live_panel = ttk.Frame(window, style="Voice.TFrame", padding=(10, 6))
            live_panel.pack(fill="x", padx=18, pady=(0, 6), before=buttons)
            self._live = tk.StringVar(window, value="Live-Status wird gelesen …")
            ttk.Label(
                live_panel, style="Voice.TLabel", textvariable=self._live, wraplength=650
            ).pack(anchor="w")
            actions = ttk.Frame(live_panel, style="Voice.TFrame")
            actions.pack(fill="x", pady=4)
            ttk.Button(
                actions,
                style="Voice.TButton",
                text="Manuell vorprüfen",
                command=lambda: self._preflight("manual"),
            ).pack(side="left")
            ttk.Button(
                actions,
                style="Voice.TButton",
                text="Wake vorprüfen",
                command=lambda: self._preflight("wake"),
            ).pack(side="left", padx=6)
            self._stop_button = ttk.Button(
                actions,
                style="Voice.TButton",
                text="Sprachbetrieb stoppen",
                command=self._stop_voice,
                state="disabled",
            )
            self._stop_button.pack(side="right")
            if self.activity is not None and callable(
                getattr(self._plugin, "local_profile_start_reviewed", None)
            ):
                starts = ttk.Frame(live_panel, style="Voice.TFrame")
                starts.pack(fill="x", pady=4)
                for mode, label in [("manual", "Manuell starten"), ("wake", "Hey Jarvis starten")]:
                    button = ttk.Button(
                        starts,
                        style="Voice.TButton",
                        text=label,
                        command=lambda m=mode: self._start_voice(m),
                        state="disabled",
                    )
                    button.pack(side="left", padx=4)
                    self._start_buttons.append(button)
            self._refresh_devices()
            self._poll_live()
        except Exception:
            logging.getLogger(__name__).exception(
                "Sprachprofilfenster konnte nicht aufgebaut werden"
            )
            self.close()
            messagebox.showerror(
                "Sprachassistent / Jarvis",
                "Fenster konnte nicht aufgebaut werden.",
                parent=self.gui_host.root,
            )
