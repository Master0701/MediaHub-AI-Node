# MediaHub-AI-Node v0.9.4

**Versionszuordnung (Vorbereitung):** GitHub-Hauptrelease v0.9.4; Raspberry-Pi-/Linux-AI-Node 0.8.27; Windows Compute Node 0.2.4.

## Raspberry-Pi-/Linux-AI-Node 0.8.27

- Unverändertes Linux-Paket und SHA256 aus v0.9.2 übernehmen; Pi-Online-Installer, Pi-Quellen und Pi-Version bleiben unverändert.

## Windows Compute Node 0.2.4

- Installation von Qwen3 1.7B, 4B, 8B oder 14B über das V2-Tools-Manifest mit ausdrücklich bestätigtem Installationsplan und gewähltem CPU-/CUDA-/Auto-Profil.
- Modellwechsel mit tatsächlichem Inferenznachweis und Wiederherstellung der vorherigen Konfiguration bei einem kontrollierten Fehler.
- Modellinventar und gezielte Entfernung inaktiver Modelle; Schutz für aktive/unklare Konfigurationen, offene Installationspläne und umgeleitete Pfade.
- Bestehende Chat-/Werkzeug- und Sprachschnittstellen bleiben erhalten.
- Vorgesehene passende Plugins-Version: Interaktions-KI 0.1.18 im Plugin-Release v0.5.37. Der tatsächliche veröffentlichte Plugin-Commit muss für die Release-Integrationstests übernommen werden; der bisherige Pin bleibt bis dahin unverändert.
- Windows-Portable- und Setup-Pakete mit SHA256 baut der bestehende Node-Release-Assistent. Diese neuen Release-Binaries wurden noch nicht gebaut.

## Test- und Freigabestand

- Entwicklungsstand unter Windows regressionsgeprüft: Node 542 Tests bestanden, 3 übersprungen; 11 Subtests (V11). Echte isolierte CPU-/CUDA-Modellprobe inklusive kontrolliertem Rollback bestanden. 14B-CUDA nicht praktisch abgenommen.
- Neue V2-Tools-Archive am 31.12.2026 verifiziert; vollständige Online-Nullinstallation des veröffentlichten Stands steht aus.
- Speech-/Voice-Runtime behalten Paketversion 0.1.0; technische Veröffentlichung belegt keine vollständige Rechte- oder korrespondierende Quellenfreigabe. Bestehende Installations-/Provider-Freigaben werden nicht verändert.
- Kein Release, Push oder neuer Pi-Build in dieser Vorbereitung.
