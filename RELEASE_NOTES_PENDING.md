# MediaHub-AI-Node v0.9.5

## MediaHub-AI-Node 0.8.27

- Raspberry Pi / Linux unverändert: bestehendes Linux-Paket aus v0.9.2 wiederverwenden. Keine Änderung des Pi-Installers.

## Windows Compute Node 0.2.5

- HTTPS-Paketdownloads nutzen standardmäßig ein im Windows-Build versioniertes CA-Zertifikatsbundle. Zertifikats- und Hostnamenprüfung bleiben aktiv; ausdrücklich gesetzte CA-Pfade bleiben erhalten. Automatischer Neustart erneuert den eigenen temporären Bundle-Pfad.
- Wenn eine vorhandene Logdatei wegen Windows-Berechtigungen nicht geöffnet werden kann, schreibt die Node in ein separates benutzerspezifisches Log. Der Tray öffnet die tatsächlich verwendete Datei. Der Installer startet nach Möglichkeit unter dem ursprünglichen Benutzerkonto. Vorhandene Logdateien und Zugriffsrechte bleiben unverändert.
- APIs, Plugins, Modelle, Paketprüfsummen und Freigabe-Flags unverändert.

