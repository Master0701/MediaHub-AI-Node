# Entwicklungsstatus MediaHub-AI-Node

**Versionszuordnung:** GitHub-Hauptrelease `v0.9.2`; Raspberry-Pi-/Linux-AI-Node `0.8.27`; Windows Compute Node `0.2.2`. Die drei Versionen sind unabhängig. Der letzte funktionale Pi-Stand ist 0.8.27 (22.10.2026, Commit c49ffb5c95). Die späteren Pi-Versionsanhebungen bis 0.9.1 waren reine Versionsänderungen. Das Linux-Paket wird einmal mit der wiederhergestellten Version neu gepackt; der Pi-Online-Installer bleibt unverändert. Speech- und Voice-Runtime haben jeweils die Paketversion `0.1.0`.

## Aktueller Zielstand – 13.12.2026

- AI-Node 0.8.27 / Windows Compute Node 0.2.2.
- Pi-Online-Installer unverändert.
- Speech-/Voice-Pakete v0.1.0 technisch veröffentlicht und Pins abgeglichen.
- Lokaler Nulltest v1.0.38: acht PASS laut Projektprotokoll; GLiNER-Installationsbestätigung separat fehlgeschlagen, Originalquellen wiederhergestellt.
- Plugin-Release v0.5.35 veröffentlicht; Node-Integrationsquellen sind auf Commit `161045ce1388dc02830edb5bdc575df7e2a306ed` festgelegt.
- Wiederaufnahme des unveröffentlichten AI-Node-Tags v0.9.2 vorbereitet; endgültiger GitHub-Release und Online-Nulltest offen.
- Offene Weitergaberechte und Quellcode-Nachweise siehe [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
- Details: [RELEASE_NOTES.md](RELEASE_NOTES.md).

## Historischer Stand v0.8.18


### Damaliger stabiler Stand

- Version: **0.8.18**
- Zielplattform: Raspberry Pi 5
- Getestete Basis: Debian 13 „Trixie“ / Raspberry Pi OS 64-Bit
- Python: 3.13
- systemd-Dienst: erfolgreich getestet
- Automatische Installation über MediaHub: erfolgreich getestet
- Vollständige Deinstallation: erfolgreich getestet
- Automatisierte Tests: **79 bestanden**
- Ruff: funktional sauber; ein Importformat-Hinweis in `app/config.py` ist noch separat zu bereinigen

## Enthaltene Grundlagen

- Provider-System
- AI-Plugin-Engine
- geschützte Plugin-API
- `.mhaiplugin`-Unterstützung
- Paket-, Lizenz- und Abhängigkeitsprüfung
- Installationsplan und Preflight-Prüfung
- Plan-Bestätigung und kontrollierte Ausführung
- persistenter Planspeicher
- Health- und Systemstatus
- Installer und systemweiter Uninstaller

### Damals geplante Schritte

- Release v0.8.18 veröffentlichen
- Ruff-Importhinweis in `app/config.py` bereinigen
- Rollback und Transaktionen weiter ausbauen
- Update-System vervollständigen
- erste produktive AI-Plugins und Analyseaufgaben ergänzen
