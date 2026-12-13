# MediaHub-AI-Node v0.9.2

**Versionszuordnung:** GitHub-Hauptrelease `v0.9.2`; Raspberry-Pi-/Linux-AI-Node `0.8.27`; Windows Compute Node `0.2.2`. Die drei Versionen sind unabhängig. Der letzte funktionale Pi-Stand ist 0.8.27 (22.10.2026, Commit c49ffb5c95). Die späteren Pi-Versionsanhebungen bis 0.9.1 waren reine Versionsänderungen. Das Linux-Paket wird einmal mit der wiederhergestellten Version neu gepackt; der Pi-Online-Installer bleibt unverändert. Speech- und Voice-Runtime haben jeweils die Paketversion `0.1.0`.

## Raspberry-Pi-/Linux-AI-Node 0.8.27

- Letzte funktionale Änderung: plattformabhängige Plugin-Abhängigkeiten am 22.10.2026 ([Commit c49ffb5c95](https://github.com/Master0701/MediaHub-AI-Node/commit/c49ffb5c95)). Einmaliger Paketbau mit korrigierter Version 0.8.27, da kein veröffentlichtes Originalpaket v0.8.27 verfügbar ist. Kein neuer Pi-Funktionsumfang. Die Paketliste enthält jetzt auch das bereits benötigte Modul `shared/node_activity.py`. Bereits installierte Nodes mit Versionsanzeige 0.9.1 müssen nicht zwangsweise herabgestuft werden.

## Windows Compute Node 0.2.2

- Separater Windows-Node mit verwalteter Sprach-Runtime und optionaler Voice-Assistant-Anbindung.
- Kontrollierte Installationsplanung, Aktivierung und Deaktivierung über den vorhandenen Plugin-Assistenten; Authentifizierung und Paketprüfsummen beibehalten.
- Automatische Neustarts mit einmaligem Wartungsauftrag, Erhalt der Node-Identität und erneuter Worker-Registrierung.
- Bestehende LAN-HTTPS-Schnittstelle, getrennte Plugin-Pakete und Windows-Installationswege beibehalten.
- Wiederhergestellte GLiNER-/SmolVLM2-Bezugspunkte erhalten.

> Die endgültige Online-Installationsabnahme und die offenen Weitergaberechte sind hiervon getrennt.

## Release-Infrastruktur

- Die Integrationstests beziehen die veröffentlichten Plugin-Quellen v0.5.35 aus Commit `161045ce1388dc02830edb5bdc575df7e2a306ed`. Lokaler Release-Assistent und GitHub Actions verwenden denselben Quellstand.
- Ein fehlgeschlagener, noch nicht veröffentlichter Tag kann gezielt über den vorhandenen Release-Assistenten wiederaufgenommen werden. Veröffentlichte Tags bleiben unverändert.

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

