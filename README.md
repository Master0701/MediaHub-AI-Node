# MediaHub-AI-Node

**Versionszuordnung:** GitHub-Hauptrelease `v0.9.6`; Raspberry-Pi-/Linux-AI-Node `0.8.27`; Windows Compute Node `0.2.6`. Das Pi-Paket wird unverändert aus v0.9.2 übernommen. Der Pi-Online-Installer bleibt unverändert. Speech- und Voice-Runtime behalten die Paketversion `0.1.0`.

> Release-Vorbereitung vom 01.01.2027. Zielversionen; noch kein veröffentlichter Stand. Freigabe und endgültige Builds über die bestehenden Release-Assistenten. Keine Aussage über abgeschlossene Weitergaberechte oder einen bestandenen Online-Nulltest.

**Zielstand:** AI-Node 0.8.27 / Windows Compute Node 0.2.6. Der Raspberry-Pi-Online-Installer bleibt unverändert.

**MediaHub-AI-Node** ist ein optionaler lokaler KI-, Wissens- und Medienanalyse-Knoten für Raspberry Pi und andere Linux-Systeme.

> **Projektstatus:** funktionsfähige Entwicklungsfassung
> **Primäre Zielplattform:** Raspberry Pi 5 mit Raspberry Pi OS 64-Bit
> **Getestete Basis:** Debian 13 „Trixie“, systemd und Python 3.13

## Rolle im MediaHub-System

Die interne MediaHub-KI bleibt die zentrale Orchestrierungs- und Entscheidungsinstanz. Der Raspberry-Pi-AI-Node ist nur ein optionaler zusätzlicher Ausführungsknoten. Ist er nicht vorhanden oder offline, übernimmt die interne MediaHub-KI die Aufgaben lokal, soweit die benötigten Werkzeuge verfügbar sind.

Nur die interne MediaHub-KI muss das Desktopprogramm selbst steuern. Analyse-, Provider-, OCR-, Audio-, Fingerprint- und ähnliche Funktionen sollen auf beiden Seiten möglichst gleich nutzbar sein.

## Getestete Plattform

- Raspberry Pi 5
- Raspberry Pi OS 64-Bit
- Debian 13 „Trixie“
- ARM64 / aarch64
- systemd
- Python 3.13
- SSD-Installation unter `/opt/mediahub`
- REST-API auf Port `8765`

Der Installer setzt derzeit ein Debian-basiertes System mit `apt` und `systemd` voraus. Andere Debian-13- und Ubuntu-Systeme können funktionieren, wurden aber noch nicht vollständig getestet.

## Installation

```bash
sudo ./install.sh
```

Der Installer verwendet einen frei wählbaren Linux-Benutzer, schlägt standardmäßig `mediahub` vor, erzeugt ein sicheres API-Token, richtet Verzeichnisse und Rechte ein, installiert den systemd-Dienst und prüft Health- sowie geschützten Plugin-Zugriff.

- [Raspberry Pi vorbereiten](docs/RASPBERRY_PI_SETUP.md)
- [Installation](docs/INSTALLATION.md)
- [systemd-Dienst](docs/SYSTEMD_SERVICE.md)
- [Deinstallation](docs/UNINSTALL.md)
- [Release-Checkliste](RELEASE_CHECKLIST.md)

## Automatische Installation durch MediaHub

Die vollständige automatische Installation aus MediaHub wird vorbereitet. MediaHub soll künftig bei Auswahl eines AI-Plugins prüfen, ob ein AI-Node vorhanden ist, bei Bedarf SSH-Daten abfragen, den Node installieren, das erzeugte Token übernehmen und danach das ausgewählte `.mhaiplugin` installieren.

Das SSH-Passwort wird nicht dauerhaft gespeichert.

## Werkzeug- und Abhängigkeitsverwaltung

MediaHub und AI-Node sollen eine gemeinsame Werkzeugverwaltung verwenden. Plugins melden benötigte Werkzeuge und Pakete an. Gemeinsam genutzte Werkzeuge werden referenzgezählt und erst entfernt, wenn kein Plugin sie mehr benötigt.

## Tests

```bash
python -m pytest
python -m ruff check .
python release.py
```

## Lizenz

Der eigene Programmcode des MediaHub-AI-Node steht unter der MIT-Lizenz.

Verwendete Drittanbieter-Komponenten sowie Build- und Zusatztools behalten ihre jeweiligen Lizenzen.

- Die vollständige Übersicht der Drittanbieter-Komponenten und Werkzeuge befindet sich in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
- Erforderliche Original-Lizenztexte befinden sich im Verzeichnis [licenses/](licenses/).
- Die Lizenz des eigenen MediaHub-AI-Node-Programmcodes befindet sich in [LICENSE](LICENSE).

## Entwicklung unter Windows

Für Tests und den Release-Bau kann das Repository auch unter Windows verwendet
werden. `uvloop` ist nur für Linux und vergleichbare Unix-Systeme vorgesehen
und wird durch einen Plattformmarker unter Windows automatisch übersprungen.

```powershell
python -m pip install -r requirements.txt
python -m pip install pytest==9.1.1 ruff
python -m pytest
python -m ruff check .
```

---

# MediaHub Compute Node für Windows

Zusätzlich zum Raspberry-Pi-/Linux-AI-Node enthält dieses Repository den
getrennten **MediaHub Compute Node für Windows**.

Der Windows Compute Node ist ein optionaler zusätzlicher Ausführungsknoten
für MediaHub. Er ersetzt weder die interne MediaHub-KI noch den bestehenden
Raspberry-Pi-AI-Node.

Der vorhandene Raspberry-Pi-Online-Installer bleibt vollständig getrennt
und wird durch den Windows-Build und Windows-Installer nicht verändert.

## Windows-Varianten

Für Windows werden zwei getrennte Varianten veröffentlicht:

### Windows Setup

Das Setup ist für eine normale und dauerhafte Windows-Installation
vorgesehen.

Es installiert den MediaHub Compute Node als Windows-Anwendung und bietet
unter anderem:

- Installation unter Windows x64
- Startmenü-Eintrag
- optionales Desktop-Symbol
- optionalen automatischen Start mit Windows
- Windows-Deinstallation
- getrennte persistente Daten
- Abfrage beim Deinstallieren, ob persistente Daten ebenfalls entfernt
  werden sollen

### Windows Portable

Die Portable-Version benötigt keine Installation.

ZIP-Datei entpacken und den MediaHub Compute Node direkt starten.

Sie eignet sich insbesondere für:

- Tests
- portable Nutzung
- Rechner, auf denen keine dauerhafte Installation gewünscht ist

Lokale Einstellungen, Pairing-Daten, API-Token, Logs, Modelle,
Runtime-Dateien und andere benutzerspezifische Daten werden nicht in den
veröffentlichten Portable-Paketen mitgeliefert.

## Windows-Port

Der Windows Compute Node verwendet standardmäßig:

`8766`

Der Raspberry-Pi-/Linux-AI-Node verwendet weiterhin:

`8765`

Dadurch können beide Knotentypen unabhängig voneinander betrieben werden.

## Windows-Funktionen

Der Windows Compute Node unterstützt bzw. bereitet unter anderem vor:

- eigenständige Windows-EXE
- Hardware- und Capability-Erkennung
- CPU-/GPU-Auswahl
- `.mhaiplugin`-Unterstützung
- authentifizierte Verbindung zu MediaHub
- Job-Warteschlange
- Health- und Statusinformationen
- Windows-Tray-Oberfläche
- lokale Speech-to-Text-Ausführung

## Speech-to-Text und isolierte Python-Runtime

Für lokale Speech-to-Text-Aufgaben kann der Windows Compute Node eine vom
Hauptprogramm getrennte Python-Runtime verwenden.

Aktueller Runtime-Stand:

- Verwaltetes privates CPython 3.12.10 x64 (astral-sh/python-build-standalone); ältere Embedded-Installationen sind getrennt zu betrachten.
- Versionierte Speech-Runtime-Archive und Whisper tiny/small/medium aus [MediaHub_Tools](https://github.com/Master0701/MediaHub_Tools/releases/tag/mediahub-tools).
- Integritätsprüfung anhand fest hinterlegter Größen und SHA256; kein externer Paketindex-Fallback für die versionierten Speech-Pakete.
- Speech-Engine: `faster-whisper`
- CPU- und GPU-Ausführung
- automatische Accelerator-Auswahl
- NVIDIA-CUDA-Nutzung nur bei geeigneter vorhandener Umgebung

Heruntergeladene Runtime-, Modell-, Cache- und Paketdateien liegen
außerhalb des eingecheckten Quellbestands und sind nicht Bestandteil der
Release-Pakete.

## Hardwareerkennung unter Windows

Die Hardwareerkennung berücksichtigt CPU, dedizierte GPUs sowie
integrierte GPU/APU-Grafik.

Für die Erkennung können vorhandene Windows- und Treiberkomponenten
verwendet werden:

- Windows CIM/WMI
- DXDiag
- `nvidia-smi` bei NVIDIA-GPUs

GPU-Speicherwerte unterscheiden zwischen dediziertem und gemeinsam
verwendetem Speicher.

## Windows-Version

Der Windows Compute Node besitzt eine eigene Komponenten-Version.

Die Windows-Version muss deshalb nicht mit der Version des
Raspberry-Pi-/Linux-AI-Nodes übereinstimmen.

Ein gemeinsames GitHub-Release kann beispielsweise enthalten:

- MediaHub-AI-Node `v0.8.x`
- MediaHub Compute Node für Windows `v0.1.x`

## Interaktions-KI im Windows Compute Node

Das optionale Plugin `mediahub.interaktions_ki` v0.1.12 stellt lokale Chat-Inferenz mit llama.cpp/GGUF bereit. Die Windows-Node-API läuft standardmäßig auf Port 8766; die Interaktions-KI-Weboberfläche nutzt lokal HTTP auf Port 8768 und nach Einrichtung der Web-Zugangsdaten im Heimnetz HTTPS auf Port 8769. Die Node kann die private IPv4-Adresse automatisch anhand der Standardroute erkennen und ein eigenes TLS-Zertifikat erzeugen. Der HTTPS-Zugriff ist passwortgeschützt. CPU- und CUDA-Inferenz sowie die Web-Authentifizierung wurden am 17.11.2026 im Nulltest nachgewiesen.

Die Interaktions-KI wird als separates `.mhaiplugin` installiert, nicht fest in die EXE integriert. Die lokale Modell-/Runtime-Installation benötigt vorher bereitgestellte, SHA256-geprüfte Archive und eine ausdrückliche Bestätigung. Eine automatische Installation fremder Software allein durch den Chat findet nicht statt.

**Versionshinweis:** Zielstand Windows Compute Node 0.2.5. Frühere Nulltests mit v0.1.6 sind historische Nachweise; aktuelle Testergebnisse und offene Prüfungen siehe [Release-Notizen](RELEASE_NOTES.md) und [Drittanbieter-Lizenzen](THIRD_PARTY_LICENSES.md).


## Neuer Release-Stand v0.9.5

Windows-Startkorrektur: HTTPS-Downloads mit mitgeliefertem CA-Bundle, benutzerspezifischer Logausweichpfad bei Zugriffsfehlern. Pi/Linux bleibt unverändert.

## Release-Stand v0.9.4

Windows Compute Node 0.2.4: Jarvis V2 mit Modellwahl, kontrolliertem Modellwechsel, Rollback und gezieltem Entfernen inaktiver installierter Modelle. Pi/Linux 0.8.27 unverändert; aktueller Teststand in [Release-Notizen](RELEASE_NOTES.md).

## Historischer Release-Stand v0.9.2

## Raspberry-Pi-/Linux-AI-Node 0.8.27

- Letzte funktionale Änderung: plattformabhängige Plugin-Abhängigkeiten am 22.10.2026 ([Commit c49ffb5c95](https://github.com/Master0701/MediaHub-AI-Node/commit/c49ffb5c95)). Einmaliger Paketbau mit korrigierter Version 0.8.27, da kein veröffentlichtes Originalpaket v0.8.27 verfügbar ist. Kein neuer Pi-Funktionsumfang. Die Paketliste enthält jetzt auch das bereits benötigte Modul `shared/node_activity.py`. Bereits installierte Nodes mit Versionsanzeige 0.9.1 müssen nicht zwangsweise herabgestuft werden.

## Windows Compute Node 0.2.2

- Separater Windows-Node mit verwalteter Sprach-Runtime und optionaler Voice-Assistant-Anbindung.
- Kontrollierte Installationsplanung, Aktivierung und Deaktivierung über den vorhandenen Plugin-Assistenten; Authentifizierung und Paketprüfsummen beibehalten.
- Automatische Neustarts mit einmaligem Wartungsauftrag, Erhalt der Node-Identität und erneuter Worker-Registrierung.
- Bestehende LAN-HTTPS-Schnittstelle, getrennte Plugin-Pakete und Windows-Installationswege beibehalten.
- Wiederhergestellte GLiNER-/SmolVLM2-Bezugspunkte erhalten; endgültiges Windows-Paket neu bauen.

> Release-Vorbereitung vom 31.12.2026. Zielversionen; noch kein veröffentlichter Stand. Freigabe und endgültige Builds über die bestehenden Release-Assistenten. Keine Aussage über abgeschlossene Weitergaberechte oder einen bestandenen Online-Nulltest.

## Test- und Freigabestand

- 12.12.2026: lokaler Nulltest v1.0.38, Speech-to-Text CPU/CUDA, Interaktions-KI CPU/CUDA, Voice Assistant CPU/CUDA mit WAV-Sprachdialog, GPU-Backend-Wechsel Whisper/llama.cpp und zwei echte CPU-Node-Neustarts: acht Prüfergebnisse PASS.
- Separater lokaler Durchlauf: SmolVLM2 CPU/CUDA PASS; GLiNER CPU/CUDA Installationsbestätigung fehlgeschlagen. Die GLiNER- und SmolVLM2-Originalquellen wurden anschließend wiederhergestellt (PASS_SOURCE_RESTORE). Die vorhandenen Testpakete stammen noch von vor der Wiederherstellung.
- Pauschale Voice-Namenssperre im Plugin-Release-Assistenten entfernt (PASS_VOICE_NAME_BLOCK_REMOVED). Lizenzprüfung und Ausschluss echter DEV-Artefakte bleiben erhalten.
- Kein öffentlicher Online-Nulltest, keine abschließende Abnahme der neuen Release-Binaries, kein Nachweis einer vollständigen Mikrofon-/GUI-Abnahme.

## Reguläre GitHub-Quellen

- [MediaHub](https://github.com/Master0701/MediaHub/releases)
- [MediaHub_Plugins](https://github.com/Master0701/MediaHub_Plugins/releases)
- [MediaHub-AI-Node](https://github.com/Master0701/MediaHub-AI-Node/releases)
- [MediaHub_Tools](https://github.com/Master0701/MediaHub_Tools/releases)

## Integrationsstand 13.12.2026

- Windows Compute Node 0.2.2: versionierte Sprachruntime-Pins und einmalige reguläre Installations-/Deinstallationsübergabe mit HTTP 202, authentifiziertem Status und Neustart vorbereitet. Die 14 Speech-/Voice-Archive (v0.1.0) sind seit 13.12.2026 im gemeinsamen Tools-Release veröffentlicht; Dateinamen, Größen und SHA256 stimmen mit den Node-Pins überein. Technische Download-Anbindung ist vorbereitet, Weitergaberechte und vollständige korrespondierende Piper/eSpeak-Quellen bleiben ungeklärt. Modellbedingungen und Installationsbestätigung bleiben erforderlich. Die endgültige Windows-Abnahme und der Online-Nulltest stehen aus.


## Gemeinsames Release erstellen

Unter Windows im Repository: `python -B release_node.py --tag v0.9.5`. Der vorhandene Assistent prüft, baut und veröffentlicht über Git und GitHub Actions. Der Tag bezeichnet das gemeinsame Release. `release_versions.py` verwaltet den Tag und optional den Quelltag für ein unverändertes Linux-Paket; `app/version.py` und `windows_compute_node/version.py` verwalten die separaten Produktversionen. Bei einem neuen Linux-Build `LINUX_REUSE_TAG = None` setzen. `PLUGIN_TEST_COMMIT` bestimmt den festen Integrations-Teststand aus MediaHub_Plugins. Der Assistent lädt diesen in ein separates temporäres Verzeichnis; beide Linux-CI-Abläufe nutzen denselben Stand. Ein unveröffentlichter fehlgeschlagener Tag kann mit `--retry-failed-tag OLD_COMMIT` nach vollständiger Prüfung wiederaufgenommen werden.


### Windows Compute Node 0.2.5

HTTPS-Paketdownloads verwenden ein mitgeliefertes CA-Bundle (certifi); Zertifikats- und Hostnamenpruefung bleiben aktiv. Bei einer nicht beschreibbaren Logdatei wird ein getrenntes Benutzerlog unter LOCALAPPDATA verwendet; der Tray zeigt dieses Log an. Pi/Linux bleibt 0.8.27.
