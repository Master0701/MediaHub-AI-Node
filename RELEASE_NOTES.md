# MediaHub-AI-Node v0.9.6

## Raspberry-Pi-/Linux-AI-Node 0.8.27

- Unverändert: Linux-/Pi-Paket und SHA256 aus v0.9.2 übernehmen. Pi-Installer und Pi-Version bleiben unverändert.

## Windows Compute Node 0.2.6

- Fehlende reguläre Plugin-Abhängigkeiten werden wieder automatisch anhand der offiziellen Plugin-Release-Assets aufgelöst. Die SHA256-Angaben aus Release-Metadaten und Prüfsummendateien werden gemeinsam geprüft.
- Vor der Bestätigung werden lediglich Plugin-Pakete und erforderliche Plan-Metadaten bereitgestellt. Installation erfolgt in Abhängigkeitsreihenfolge nach Bestätigung.
- Bereits passende installierte Abhängigkeiten und lokale/offline bereitgestellte Pakete bleiben nutzbar.
- Keine Änderung an Voice-Freigaben, Modellpaketen, Tools-Assets und privaten Voice-Sicherheitsregeln.

## Teststand

- Zwölf gezielte automatisierte Regressionstests und Online-Planprüfung mit veröffentlichten Plugin-Paketen auf dem Entwicklungsrechner.
- Vollständige Windows-GUI-Installation, Runtime-Installation und neuer Release-Build sind separat abzunehmen.
