# MediaHub-AI-Node v0.9.3

**Versionszuordnung:** GitHub-Hauptrelease `v0.9.3`; Raspberry-Pi-/Linux-AI-Node `0.8.27`; Windows Compute Node `0.2.3`.

## Raspberry-Pi-/Linux-AI-Node 0.8.27

- Unverändertes veröffentlichtes Linux-Paket und dessen SHA256 aus v0.9.2 übernehmen. Kein neuer Pi-Build; Online-Installer, Pi-Quellen und Pi-Version bleiben unverändert.

## Windows Compute Node 0.2.3

- Authentifizierte Loopback-Anbindung des gemeinsamen Jarvis-Profils an den LAN-HTTPS-KI-Chat; Profil lesen und speichern sowie Netzwerk-Sprachaufträge an die vorhandenen Provider weiterleiten.
- Browser-Sprachausgabe über Piper ohne Mikrofon am Home-Server; bestehende lokale Jarvis-Steuerung und ioBroker/OpenAI-kompatible API erhalten.
- Kompatibilität mit Interaktions-KI 0.1.17 und Voice Assistant 0.1.1. Der reguläre Voice-Paketprüfer akzeptiert weiterhin den bisherigen Stand 0.1.0 mit dessen ursprünglichen Abhängigkeiten, insbesondere für die kontrollierte Entfernung.
- Die bereits am 14.12.2026 veröffentlichte Speech-CUDA-Installationsautomatik bleibt enthalten: automatische Profilauswahl, Ergänzung fehlender CUDA-Abhängigkeiten und Statusprüfung. Keine Änderung der Speech-/Voice-Runtime-Version 0.1.0.

## Release-Infrastruktur

- Integrations-Testquellen aus dem tatsächlich veröffentlichten Plugin-Release v0.5.36 (exakter Tag-Commit in `release_versions.py` vor dem Node-Release festgelegt).
- Vorhandener Release-Assistent erstellt die Windows-Portable- und Setup-Pakete samt SHA256; das unveränderte Pi-Originalpaket wird übernommen.

## Test- und Freigabestand

- Lokaler Entwicklungs-PC: 5 Netzwerk-Integrationstests, 27 Profiltests, 12 Node-Webeinstellungstests und 77 Chat-/API-Tests einschließlich 42 Subtests bestanden (121 Tests). Provider und WAV-Testdaten simuliert.
- Echte Windows-/CUDA-/Browser-/Piper-Abnahme der neuen Netzwerkstrecke steht aus. Die zeitweilige Neustartsperre und der zuvor beobachtete VRAM-Fehler sind nicht separat behoben.
- Lizenz-/Modellbedingungen und bestehende Installationsbestätigung unverändert; offene Weitergaberechte und vollständige korrespondierende Piper/eSpeak-Quellen werden nicht als geklärt ausgewiesen.
