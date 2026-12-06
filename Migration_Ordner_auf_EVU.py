# -*- coding: utf-8 -*-
"""
Created on Fri Dec  4 17:09:51 2026

@author: U007759
"""

"""
Migration_Ordner_auf_EVU.py
===========================

Einmaliges Hilfsskript: benennt die bestehenden Kundenordner (bisher nach
Instanz-Bezeichnung benannt) in EVU-Ordner gemaess Kundenzuordnung.csv um.

Muss im selben Ordner liegen wie Fortlaufender_Lastgang_Strompool.py
(Pfade und Zuordnungstabelle werden von dort uebernommen).

Ablauf:
  1. Skript mit TESTLAUF = True starten.
     - Alle bestehenden Ordner, die noch nicht in der Zuordnungstabelle
       stehen, werden dort mit leerer EVU-Spalte eingetragen.
     - Es wird nur angezeigt, was passieren wuerde - nichts wird verschoben.
  2. In Kundenzuordnung.csv fuer jede Zeile das EVU eintragen.
  3. Skript erneut mit TESTLAUF = True starten und die Ausgabe pruefen.
  4. TESTLAUF = False setzen und Skript starten -> Ordner werden umbenannt.

Was passiert pro Ordner:
  - Ziel-Ordner (EVU) existiert noch nicht -> Ordner wird umbenannt.
  - Ziel-Ordner existiert schon (z.B. zwei Instanzen -> gleiches EVU)
    -> Messwerte werden zusammengefuehrt (gleiche Logik wie im Hauptskript),
       Archivdateien werden in den EVU-Archivordner verschoben.
  - Der alte Ordner wird danach nicht geloescht, sondern nach
    <Ordner>/_vor_Migration/<alter Name> verschoben (Sicherung).
    Nach erfolgreicher Pruefung kann dieser Sicherungsordner geloescht werden.
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd

import Fortlaufender_Lastgang_Strompool_V2 as lg

# =============================================================================
# KONFIGURATION
# =============================================================================

# True = nur anzeigen, nichts veraendern. Erst auf False setzen, wenn die
# Ausgabe des Testlaufs stimmt.
TESTLAUF = True

BACKUP_FOLDER_NAME = "_vor_Migration"


# =============================================================================

def _existing_folders(base: Path) -> list[Path]:
    if not base.exists():
        return []
    return sorted(
        p for p in base.iterdir()
        if p.is_dir() and not p.name.startswith("_") and p.name.lower() != "processed"
    )


def _merge_store_folder(src: Path, dst: Path, testlauf: bool):
    """Fuehrt die Messwert-CSVs aus src in dst zusammen (Upsert)."""
    for f in sorted(src.glob("*.csv")):
        target = dst / f.name
        if not target.exists():
            print(f"      {f.name}: wird verschoben")
            if not testlauf:
                dst.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), str(target))
            continue

        new = pd.read_csv(f, sep=";", index_col=0, parse_dates=True, date_format="%d.%m.%Y %H:%M:%S")
        new.index.name = "timestamp"
        if "Wdh" not in new.columns:
            new["Wdh"] = 0
        old = pd.read_csv(target, sep=";", index_col=0, parse_dates=True, date_format="%d.%m.%Y %H:%M:%S")
        if "Wdh" not in old.columns:
            old["Wdh"] = 0

        # Ueberschneidungen mit abweichenden Werten melden
        key_new = set(zip(new.index, new["Wdh"]))
        key_old = set(zip(old.index, old["Wdh"]))
        overlap = key_new & key_old
        print(f"      {f.name}: wird zusammengefuehrt ({len(new)} Zeilen, {len(overlap)} ueberschneidend)")
        if overlap:
            print("        HINWEIS: bei Ueberschneidungen gewinnen die Werte aus dem Ordner, "
                  "der zuletzt zusammengefuehrt wird.")
        if not testlauf:
            lg.upsert_csv_store(target, new)


def _merge_archive_folder(src: Path, dst: Path, testlauf: bool):
    files = sorted(p for p in src.iterdir() if p.is_file())
    print(f"      {len(files)} Archivdatei(en) werden verschoben")
    if testlauf:
        return
    dst.mkdir(parents=True, exist_ok=True)
    for f in files:
        target = dst / f.name
        if target.exists():
            target = dst / f"{f.stem}_{datetime.now():%Y%m%d%H%M%S}{f.suffix}"
        shutil.move(str(f), str(target))


def _backup(src: Path, base: Path, testlauf: bool):
    if testlauf or not src.exists():
        return
    backup_dir = base / BACKUP_FOLDER_NAME
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / src.name
    if target.exists():
        target = backup_dir / f"{src.name}_{datetime.now():%Y%m%d%H%M%S}"
    shutil.move(str(src), str(target))


def migrate(store_dir: Path, archive_dir: Path, mapping_file: Path, testlauf: bool = True):
    mapping = lg.CustomerMapping(mapping_file)
    evu_folders = {lg._safe_folder_name(e).lower() for _, e in mapping.rows if e}

    print(f"{'TESTLAUF - es wird nichts veraendert' if testlauf else 'MIGRATION'}\n")

    # Alle Ordnernamen aus Daten- und Archivordner sammeln
    names = {p.name for p in _existing_folders(store_dir)} | {p.name for p in _existing_folders(archive_dir)}

    offen = []
    geplant: set[Path] = set()  # Ordner, die im Testlauf "schon umbenannt" waeren
    for name in sorted(names, key=str.lower):
        evu = mapping.get_evu(name)
        if evu is None:
            if name.lower() in evu_folders:
                continue  # ist bereits ein EVU-Ordner
            if mapping.add_unknown(name):
                print(f"NEU IN TABELLE: '{name}' - bitte EVU eintragen")
            offen.append(name)
            continue

        folder = lg._safe_folder_name(evu)
        if folder.lower() == name.lower():
            continue  # Ordner heisst schon wie das EVU

        print(f"'{name}'  ->  '{folder}'")
        for base, kind in ((store_dir, "Daten"), (archive_dir, "Archiv")):
            src = base / name
            if not src.exists():
                continue
            dst = base / folder
            if not dst.exists() and dst not in geplant:
                print(f"    {kind}: Ordner wird umbenannt")
                geplant.add(dst)
                if not testlauf:
                    src.rename(dst)
                continue
            print(f"    {kind}: Ziel existiert bereits -> zusammenfuehren")
            if kind == "Daten" and not dst.exists():
                # nur im Testlauf moeglich: Ziel entsteht erst durch Umbenennen
                print(f"      {len(list(src.glob('*.csv')))} Messwert-Datei(en) werden zusammengefuehrt")
            elif kind == "Daten":
                _merge_store_folder(src, dst, testlauf)
            else:
                _merge_archive_folder(src, dst, testlauf)
            _backup(src, base, testlauf)

    if offen:
        print(f"\n{len(offen)} Ordner ohne EVU in {mapping_file} - bitte ergaenzen und erneut starten:")
        for n in offen:
            print(f"    {n}")
    print("\nFertig.")


if __name__ == "__main__":
    _archive_dir = lg.ARCHIVE_DIR or (lg.INPUT_DIR / "processed")
    migrate(lg.STORE_DIR, _archive_dir, lg.MAPPING_FILE, testlauf=TESTLAUF)
