# MediaHub Compute Node for Windows

**Versionszuordnung:** GitHub-Hauptrelease `v0.9.2`; Raspberry-Pi-/Linux-AI-Node `0.8.27`; Windows Compute Node `0.2.2`. Die drei Versionen sind unabhängig. Der letzte funktionale Pi-Stand ist 0.8.27 (22.10.2026, Commit c49ffb5c95). Die späteren Pi-Versionsanhebungen bis 0.9.1 waren reine Versionsänderungen. Das Linux-Paket wird einmal mit der wiederhergestellten Version neu gepackt; der Pi-Online-Installer bleibt unverändert. Speech- und Voice-Runtime haben jeweils die Paketversion `0.1.0`.

Windows-specific frontend for the MediaHub AI/Compute Node.

**Zielversion:** 0.2.2 (gemeinsamer Release v0.9.2).

## Voice Assistant

Optionales, getrenntes Windows-AI-Plugin; verwaltete Piper-/Wake-Runtimes und Modelle, bestätigte Installation und Modellbedingungen, authentifizierte Wartung und kontrollierter Neustart. Die neun Voice-Archive v0.1.0 liegen im gemeinsamen Tools-Release. Download-Verfügbarkeit ist keine Rechtefreigabe. Jarvis-Modelle: CC BY-NC-SA 4.0; weitere Modellbedingungen siehe [Drittanbieter-Lizenzen](../THIRD_PARTY_LICENSES.md). Endgültiger Online-Nulltest offen.

## Goals

- standalone Windows executable
- reuse the existing MediaHub AI Node core
- hardware and capability discovery
- CPU/GPU worker selection
- `.mhaiplugin` support
- authenticated connection to MediaHub
- job queue and health reporting

## Important

The existing Raspberry Pi online installation remains separate and must not
be modified by the Windows Compute Node build or installer.


## Speech-to-Text und isolierte Python-Runtime

Der Windows Compute Node kann für lokale Speech-to-Text-Aufgaben eine
vom Hauptprogramm getrennte Python-Runtime verwenden.

Aktueller Runtime-Stand:

- Verwaltetes privates CPython 3.12.10 x64 (astral-sh/python-build-standalone); ältere Embedded-Installationen sind getrennt zu betrachten.
- Versionierte Speech-Runtime-Archive und Whisper tiny/small/medium aus [MediaHub_Tools](https://github.com/Master0701/MediaHub_Tools/releases/tag/mediahub-tools).
- Integritätsprüfung anhand fest hinterlegter Größen und SHA256; kein externer Paketindex-Fallback für die versionierten Speech-Pakete.
- Speech-Engine: `faster-whisper`
- CPU- und GPU-Ausführung
- automatische Accelerator-Auswahl
- NVIDIA-CUDA-Nutzung nur bei geeigneter vorhandener Umgebung

Heruntergeladene Runtime-, Modell-, Cache- und Paketdateien liegen
außerhalb des eingecheckten Quellbestands und dürfen nicht Bestandteil
des Git-Repositories werden.

## Hardwareerkennung unter Windows

Die Hardwareerkennung berücksichtigt CPU, dedizierte GPUs sowie
integrierte GPU/APU-Grafik.

Für die Erkennung können vorhandene Windows- und Treiberkomponenten
verwendet werden:

- Windows CIM/WMI
- DXDiag
- `nvidia-smi` bei NVIDIA-GPUs

Ermittelte GPU-Speicherwerte unterscheiden zwischen dediziertem und
gemeinsam verwendetem Speicher. Die Hardwareerkennung wird während der
laufenden Node-Sitzung gecacht und kann explizit aktualisiert werden.
