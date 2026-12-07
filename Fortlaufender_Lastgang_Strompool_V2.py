"""
Fortlaufender_Lastgang_Strompool.py
===================================

Verarbeitet taegliche Lastgang-Exportdateien (Format wie
"Test_Partner_LGS_EGS_...-D_YYYYMMDD_HHMMSS.csv") und pflegt daraus
5 separate, ueber die Zeit wachsende Zeitreihen - eine pro "Lag"
(T-1, T-2, T-3, T-4, T-5).

Jede Eingabedatei enthaelt die letzten 5 Kalendertage (T-1 .. T-5)
bezogen auf das Erstellungsdatum der Datei. Beim taeglichen Einlesen
wird pro Datei genau 1 neuer Kalendertag in jede der 5 Lag-Zeitreihen
eingetragen (der Tag, der an diesem Tag genau den Lag i hat).

Ergebnis: 5 Speicher-Dateien pro EVU (CSV, Semikolon-getrennt, Spalten
timestamp;EGS;LGS), die bei jedem Lauf um einen Tag wachsen:
    <STORE_DIR>/<EVU>/Messwerte_T-1.csv
    <STORE_DIR>/<EVU>/Messwerte_T-2.csv
    <STORE_DIR>/<EVU>/Messwerte_T-3.csv
    <STORE_DIR>/<EVU>/Messwerte_T-4.csv
    <STORE_DIR>/<EVU>/Messwerte_T-5.csv

Zusaetzlich kommt einmal im Monat eine deutlich groessere Datei mit den
letzten 3 Monaten (statt 5 Tagen). Diese wird automatisch anhand der
Anzahl enthaltener Kalendertage erkannt (siehe MONTHLY_MIN_DAYS) und
NICHT nach Lag aufgeteilt, sondern in einen eigenen, fortlaufenden
Monats-Lastgang eingepflegt:
    <STORE_DIR>/<EVU>/Messwerte_Monatshistorie.csv
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import shutil



# =============================================================================
# KONFIGURATION - hier deine eigenen Pfade eintragen
# =============================================================================

MAX_LAG = 5

# Enthaelt eine Datei mindestens so viele unterschiedliche Kalendertage, wird
# sie als monatliche 3-Monats-Datei (statt taegliche 5-Tage-Datei) erkannt.
# 5-Tage-Dateien haben ca. 5-6 Tage, 3-Monats-Dateien ca. 90 Tage -
# 10 Tage ist ein sicherer Schwellenwert dazwischen.
MONTHLY_MIN_DAYS = 10

# Dateiname des separaten, fortlaufenden Monats-Lastgangs (pro Kunde)
MONTHLY_STORE_FILENAME = "Messwerte_Monatshistorie.csv"

# Zeitstempel koennen mit oder ohne Sekunden vorkommen, je nach Export
_TIMESTAMP_FORMATS = ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M")


# Wo sind die Dateien abgelegt

# Ordner, in dem die taeglich neuen Lastgang-CSVs abgelegt werden
INPUT_DIR = Path(r"Q:/04_Aktuelle Produkte+Dienstleistungen/Strompool/21_Automatisierung/01_Kurzfristprognose/Input")

# Ordner, in den verarbeitete Rohdateien nach dem Einlesen verschoben werden
# (None = automatisch INPUT_DIR/processed verwenden)
ARCHIVE_DIR = None

# Basisordner fuer die 5 rollierenden Lag-Zeitreihen (T-1 .. T-5)
STORE_DIR = Path(r"Q:/04_Aktuelle Produkte+Dienstleistungen/Strompool/21_Automatisierung/01_Kurzfristprognose/Daten")

# Zuordnungstabelle Instanz -> EVU (Semikolon-getrennt, in Excel pflegbar).
# Spalten: Instanz;EVU. Pro EVU wird ein Ordner in STORE_DIR angelegt.
# Unbekannte Instanzen traegt das Skript automatisch mit leerer EVU-Spalte
# ein; die zugehoerige Datei bleibt im Input-Ordner liegen, bis das EVU
# eingetragen ist.
MAPPING_FILE = STORE_DIR / "Kundenzuordnung.csv"


# =============================================================================
# AB HIER: PROGRAMMLOGIK - normalerweise nichts aendern
# =============================================================================

def _parse_timestamp(value: str) -> datetime:
    for fmt in _TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    raise ValueError(f"Zeitstempel '{value}' entspricht keinem der bekannten Formate {_TIMESTAMP_FORMATS}")


# ---------------------------------------------------------------------------
# 1. Einlesen der Rohdatei
# ---------------------------------------------------------------------------

# Spalte A (Index 0) = Zeitstempel. Danach werden alle Spalten ohne einen
# einzigen Wert (ab Zeile 6 bis Dateiende) uebersprungen.
# Die 1. Spalte mit Werten ist EGS, die 2. ist LGS.


def _select_columns(path: Path, lines: list[str]) -> tuple[int, int]:
    """Sucht nach der Datumsspalte die ersten beiden Spalten, die mindestens
    einen Wert enthalten. Eine Spalte gilt nur dann als leer, wenn sie ueber
    alle Datenzeilen leer ist (fehlende Werte am Anfang sind erlaubt).

    Rueckgabe: (Spaltenindex EGS, Spaltenindex LGS)
    """
    data_lines = [l.split(";") for l in lines[5:] if l.strip()]
    n_cols = max((len(p) for p in data_lines), default=0)

    def has_data(c: int) -> bool:
        return any(len(p) > c and p[c].strip() != "" for p in data_lines)

    filled = [c for c in range(1, n_cols) if has_data(c)]
    if len(filled) < 2:
        raise ValueError(
            f"Datei {path.name}: weniger als 2 Spalten mit Werten gefunden "
            f"(Spalten mit Werten: {filled}) - bitte Export pruefen."
        )
    if len(filled) > 2:
        print(
            f"WARNUNG ({path.name}): {len(filled)} Spalten mit Werten gefunden, "
            f"verwendet werden Spalte {filled[0]} (EGS) und {filled[1]} (LGS)."
        )
    return filled[0], filled[1]


def _customer_id_from_header(path: Path, header: list[str], col_egs: int, col_lgs: int) -> str:
    """Bildet die Kunden-ID aus den Bezeichnungen (Zeile 1) der verwendeten
    EGS/LGS-Spalten, ohne Endung "_EGS"/"_EIN" bzw. "_LGS"
    (z.B. "VP_Test_EG_Ort-ST"). Wird ueber die Zuordnungstabelle einem EVU
    zugeordnet.
    """
    def strip_suffix(s: str, suffixes: tuple[str, ...]) -> str:
        for suffix in suffixes:
            if s.upper().endswith(suffix):
                return s[: -len(suffix)]
        return s

    name_egs = strip_suffix(header[col_egs].strip(), ("_EGS", "_EIN"))
    name_lgs = strip_suffix(header[col_lgs].strip(), ("_LGS",))

    customer_id = name_egs if name_egs == name_lgs else (name_egs or name_lgs)
    if not customer_id:
        raise ValueError(f"Leere Kunden-ID aus Zeile 1 von {path.name}: {';'.join(header)!r}")

    return customer_id


#Richtige Reihenfolge für die Umstellung von Sommer auf Winterzeit
def _sort_ts(df: pd.DataFrame) -> pd.DataFrame:
    """Sortiert nach Zeitstempel. Die doppelte Stunde der Zeitumstellung im
    Herbst wird als Block sortiert: zuerst alle Werte der Sommerzeit (Wdh=0),
    danach alle Werte der Winterzeit (Wdh=1)."""
    d = df.reset_index()
    d["Wdh"] = d["Wdh"].fillna(0).astype(int)

    # Zeitstempel, die doppelt vorkommen (es gibt dazu einen Wert mit Wdh=1)
    doppelt = d["timestamp"].isin(d.loc[d["Wdh"] > 0, "timestamp"])

    # Hilfsschluessel: doppelte Zeitstempel bekommen alle den Beginn ihres
    # Blocks (z.B. 02:15), damit sie zusammen bleiben; danach entscheidet Wdh
    tag = d["timestamp"].dt.normalize()
    d["_block"] = d["timestamp"]
    d.loc[doppelt, "_block"] = (
        d.loc[doppelt].groupby(tag[doppelt])["timestamp"].transform("min")
    )

    return (
        d.sort_values(["_block", "Wdh", "timestamp"], kind="stable")
        .drop(columns="_block")
        .set_index("timestamp")
    )

def read_lastgang_file(path: Path) -> tuple[pd.DataFrame, str]:
    """Liest eine Lastgang-CSV ein und gibt (Daten, Kunden-ID) zurueck.

    Format:
        Zeile 1-5: Metadaten (Instanz, Zaehlpunkt, Datenaustauschnummer,
                   Zeitreihe, Spaltentitel)
        ab Zeile 6: "DD.MM.YYYY HH:MM;<Wert>;<Wert>[;<Wert>;<Wert>...]"

    
    Encoding ist cp1252 (Windows-1252), Zeilenenden CRLF, Dezimaltrennzeichen
    Punkt, leere Werte = noch nicht gemessen.
    """
    lines = path.read_bytes().decode("cp1252").replace("\r\n", "\n").split("\n")
    if len(lines) < 6:
        raise ValueError(f"Datei {path.name} hat weniger als 6 Zeilen - unerwartetes Format.")

    col_egs, col_lgs = _select_columns(path, lines)
    customer_id = _customer_id_from_header(path, lines[0].split(";"), col_egs, col_lgs)
    min_cols = max(col_egs, col_lgs) + 1

    data_lines = [l for l in lines[5:] if l.strip()]

    rows = []
    skipped = []
    seen: dict[datetime, int] = {}  # Zaehler je Zeitstempel fuer die Wdh-Spalte
    for line_no, line in enumerate(data_lines, start=6):
        parts = line.split(";")
        if len(parts) < min_cols:
            skipped.append(line_no)
            continue
        dt = _parse_timestamp(parts[0].strip())
        v_egs = parts[col_egs].strip()
        v_lgs = parts[col_lgs].strip()
        # Zeitumstellung Herbst: die doppelte Stunde kommt im Export zweimal
        # vor (erst Sommerzeit, dann Winterzeit). 1. Vorkommen -> Wdh=0,
        # 2. Vorkommen -> Wdh=1. Alle anderen Zeitstempel haben Wdh=0.
        wdh = seen.get(dt, 0)
        seen[dt] = wdh + 1
        rows.append(
            {
                "timestamp": dt,
                "EGS": float(v_egs) if v_egs != "" else pd.NA,
                "LGS": float(v_lgs) if v_lgs != "" else pd.NA,
                "Wdh": wdh,
            }
        )

    if skipped:
        beispiele = ", ".join(str(n) for n in skipped[:5])
        print(
            f"WARNUNG ({path.name}): {len(skipped)} Zeile(n) mit zu wenigen Spalten "
            f"uebersprungen (z.B. Zeile {beispiele})"
        )

    if not rows:
        raise ValueError(f"Datei {path.name} enthaelt keine Datenzeilen (nur Kopfzeilen).")

    df = _sort_ts(pd.DataFrame(rows).set_index("timestamp"))
    df["EGS"] = pd.to_numeric(df["EGS"], errors="coerce")
    df["LGS"] = pd.to_numeric(df["LGS"], errors="coerce")
    return df, customer_id


def read_lastgang_csv(path: Path) -> pd.DataFrame:
    """Wie read_lastgang_file, liefert aber nur die Daten."""
    return read_lastgang_file(path)[0]


# ---------------------------------------------------------------------------
# 2. Zuordnung Zeitstempel -> Liefertag  &  Erstellungsdatum ermitteln
# ---------------------------------------------------------------------------

def delivery_day(ts: pd.Timestamp) -> date:
    """Ordnet einen 15-Minuten-Zeitstempel seinem Liefertag zu.

    Konvention: Intervall-Ende-Zeitstempel, d.h. der Wert um 00:00 gehoert
    noch zum Vortag (letztes Viertelstundenintervall 23:45-00:00).
    """
    if ts.time() == datetime.min.time():
        return (ts - timedelta(days=1)).date()
    return ts.date()


FILENAME_DATE_RE = re.compile(r"_(\d{8})_(\d{6})")


def infer_creation_date(path: Path, df: pd.DataFrame) -> date:
    """Ermittelt das Erstellungsdatum der Datei.

    1. Bevorzugt aus dem Dateinamen (Muster ..._YYYYMMDD_HHMMSS.csv).
    2. Fallback: juengster Liefertag in den Daten + 1 Tag.
    """
    m = FILENAME_DATE_RE.search(path.stem)
    if m:
        return datetime.strptime(m.group(1), "%Y%m%d").date()

    days = sorted({delivery_day(ts) for ts in df.index})
    if not days:
        raise ValueError("Konnte Erstellungsdatum weder aus Dateiname noch aus Daten ermitteln.")
    return days[-1] + timedelta(days=1)


# ---------------------------------------------------------------------------
# 3. Aufteilen nach Lag  &  in Lag-Speicher (Pickle) einpflegen
# ---------------------------------------------------------------------------

def split_by_lag(df: pd.DataFrame, creation_date: date, max_lag: int = MAX_LAG) -> dict[int, pd.DataFrame]:
    """Teilt die eingelesenen Daten nach Lag (1..max_lag) auf.

    Tage, die komplett ohne Messwerte sind (z.B. der frischeste, noch nicht
    gemessene Tag), werden uebersprungen - sie werden erst in einer
    spaeteren Datei (mit hoeherem Lag) mit echten Werten auftauchen.
    """
    df = df.copy()
    df["_lag"] = [(creation_date - delivery_day(ts)).days for ts in df.index]

    result: dict[int, pd.DataFrame] = {}
    for lag in range(1, max_lag + 1):
        subset = df[df["_lag"] == lag].drop(columns="_lag")
        if subset.empty:
            continue
        # Tage ohne jeglichen Messwert (alles NaN) nicht speichern
        if subset[["EGS", "LGS"]].isna().all(axis=None):
            continue
        result[lag] = subset
    return result


def store_path(store_dir: Path, lag: int) -> Path:
    # Flache Struktur: store_dir/Messwerte_T-1.csv ... Messwerte_T-5.csv
    return store_dir / f"Messwerte_T-{lag}.csv"


def monthly_store_path(store_dir: Path) -> Path:
    # Separater, fortlaufender Lastgang aus den monatlichen 3-Monats-Dateien
    return store_dir / MONTHLY_STORE_FILENAME


def upsert_csv_store(path: Path, new_data: pd.DataFrame) -> pd.DataFrame:
    """Fuegt neue Zeitreihen-Werte in eine persistente CSV-Zeitreihe ein.

    Ein Wert ist eindeutig durch (timestamp, Wdh) bestimmt - so bleibt die
    doppelte Stunde bei der Zeitumstellung im Herbst erhalten. Bereits
    vorhandene Werte werden durch die neuen ersetzt (idempotent).
    """
    new_data = new_data.copy()
    if "Wdh" not in new_data.columns:
        new_data["Wdh"] = 0

    if path.exists():
        existing = pd.read_csv(path, sep=";", index_col=0, parse_dates=True,
                               date_format="%d.%m.%Y %H:%M:%S")
        existing.index.name = "timestamp"
        if "Wdh" not in existing.columns:          # aeltere Speicherdateien ohne Wdh
            existing["Wdh"] = 0
        existing["Wdh"] = existing["Wdh"].fillna(0).astype(int)
        combined = pd.concat([existing, new_data])
    else:
        combined = new_data

    combined = (
        combined.reset_index()
        .drop_duplicates(subset=["timestamp", "Wdh"], keep="last")
        .set_index("timestamp")
    )
    combined = _sort_ts(combined)

    path.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(path, sep=";", decimal=".", date_format="%d.%m.%Y %H:%M:%S")
    return combined

def upsert_lag_store(store_dir: Path, lag: int, new_data: pd.DataFrame) -> pd.DataFrame:
    """Fuegt neue Tageswerte in die persistente Lag-Zeitreihe T-{lag} ein."""
    return upsert_csv_store(store_path(store_dir, lag), new_data)

# ---------------------------------------------------------------------------
# Customer Mapping
# ---------------------------------------------------------------------------
MAPPING_COLUMNS = ("Instanz", "EVU")


def _safe_folder_name(name: str) -> str:
    """Ersetzt fuer Ordnernamen ungeeignete Zeichen (Windows-sicher)."""
    for bad_char in '<>:"/\\|?*':
        name = name.replace(bad_char, "_")
    return name.strip().rstrip(".")


def _read_mapping_text(path: Path) -> tuple[str, str]:
    """Liest die Zuordnungstabelle; Excel speichert je nach Variante als
    UTF-8 (mit BOM) oder als Windows-1252. Rueckgabe: (Text, Encoding)."""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Zuordnungstabelle {path} hat ein unbekanntes Encoding.")


class CustomerMapping:
    """Zuordnung Instanz-Bezeichnung -> EVU aus MAPPING_FILE.

    - Gross-/Kleinschreibung und Leerzeichen am Rand der Instanz werden
      beim Vergleich ignoriert.
    - Instanzen ohne eingetragenes EVU gelten als unbekannt.
    - Unbekannte Instanzen werden mit add_unknown() als neue Zeile (EVU
      leer) angehaengt, damit man sie nur noch ausfuellen muss.
    """

    def __init__(self, path: Path):
        self.path = path
        self.encoding = "utf-8-sig"
        self.rows: list[tuple[str, str]] = []
        if path.exists():
            text, self.encoding = _read_mapping_text(path)
            lines = [l for l in text.replace("\r\n", "\n").split("\n") if l.strip()]
            for line_no, line in enumerate(lines[1:], start=2):  # Zeile 1 = Kopfzeile
                parts = [p.strip() for p in line.split(";")]
                instanz = parts[0] if parts else ""
                evu = parts[1] if len(parts) > 1 else ""
                if instanz:
                    self.rows.append((instanz, evu))

        self._lookup: dict[str, str] = {}
        for instanz, evu in self.rows:
            key = instanz.strip().lower()
            if evu and key in self._lookup and self._lookup[key] != evu:
                raise ValueError(
                    f"Zuordnungstabelle {path}: Instanz '{instanz}' ist mehrfach mit "
                    f"unterschiedlichem EVU eingetragen ('{self._lookup[key]}' / '{evu}')."
                )
            if evu:
                self._lookup[key] = evu

    def get_evu(self, instanz: str) -> str | None:
        return self._lookup.get(instanz.strip().lower())

    def is_listed(self, instanz: str) -> bool:
        key = instanz.strip().lower()
        return any(i.strip().lower() == key for i, _ in self.rows)

    def add_unknown(self, instanz: str) -> bool:
        """Haengt eine unbekannte Instanz mit leerem EVU an. Gibt True zurueck,
        wenn die Tabelle geaendert wurde."""
        if self.is_listed(instanz):
            return False
        self.rows.append((instanz, ""))
        self.save()
        return True

    def save(self):
        lines = [";".join(MAPPING_COLUMNS)] + [f"{i};{e}" for i, e in self.rows]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.path.write_bytes(("\r\n".join(lines) + "\r\n").encode(self.encoding))
        except PermissionError:
            print(
                f"WARNUNG: Zuordnungstabelle {self.path} konnte nicht geschrieben werden "
                f"(evtl. in Excel geoeffnet). Neue Instanzen bitte von Hand nachtragen."
            )


# ---------------------------------------------------------------------------
# 4. Orchestrierung
# ---------------------------------------------------------------------------

def _verarbeitungs_reihenfolge(path: Path):
    """Aelteste Dateien zuerst (Datum+Uhrzeit aus dem Dateinamen), damit bei
    Ueberschneidungen immer die neueste Datei das letzte Wort hat.
    Dateien ohne Datum im Namen kommen am Schluss."""
    m = FILENAME_DATE_RE.search(path.stem)
    if m:
        return (0, m.group(1) + m.group(2), path.name)
    return (1, "", path.name)


def _archivieren(path: Path, archive_dir: Path) -> None:
    archive_dir.mkdir(parents=True, exist_ok=True)
    ziel = archive_dir / path.name
    if ziel.exists():          # gleiche Datei erneut verarbeitet -> ueberschreiben
        ziel.unlink()
    shutil.move(str(path), str(ziel))


def process_file(path: Path, mapping: CustomerMapping, store_root: Path,
                 archive_dir: Path | None, archivieren: bool = True) -> str:
    """Verarbeitet eine Rohdatei. Rueckgabe: Status
    ("taeglich", "monatlich", "unbekannt")."""
    df, instanz = read_lastgang_file(path)

    # --- Zuordnung Instanz -> EVU ---
    evu = mapping.get_evu(instanz)
    if evu is None:
        if mapping.add_unknown(instanz):
            print(f"NEU: Instanz '{instanz}' in {mapping.path.name} eingetragen - bitte EVU ergaenzen.")
        print(f"  {path.name}: Instanz '{instanz}' ohne EVU -> bleibt im Input-Ordner.")
        return "unbekannt"

    evu_dir = store_root / _safe_folder_name(evu)

    # --- Tagesdatei oder Monatsdatei? ---
    n_tage = len({delivery_day(ts) for ts in df.index})

    if n_tage >= MONTHLY_MIN_DAYS:
        upsert_csv_store(monthly_store_path(evu_dir), df)
        status = "monatlich"
        print(f"  {path.name}: Monatsdatei ({n_tage} Tage) -> {evu}/{MONTHLY_STORE_FILENAME}")
    else:
        erstellt = infer_creation_date(path, df)
        teile = split_by_lag(df, erstellt)
        for lag, teil in teile.items():
            upsert_lag_store(evu_dir, lag, teil)
        status = "taeglich"
        lags = ", ".join(f"T-{l}" for l in teile) or "keine (nur leere Tage)"
        print(f"  {path.name}: Tagesdatei vom {erstellt:%d.%m.%Y} -> {evu}: {lags}")

    if archivieren:
        _archivieren(path, archive_dir)
    return status


def run(input_dir: Path = INPUT_DIR, store_root: Path = STORE_DIR,
        archive_dir: Path | None = ARCHIVE_DIR, archivieren: bool = True) -> dict:
    """Verarbeitet alle CSV-Dateien im Input-Ordner.

    archivieren=False: Dateien bleiben im Input-Ordner liegen (zum Testen).
    """
    archive_dir = Path(archive_dir) if archive_dir is not None else input_dir / "processed"
    mapping = CustomerMapping(MAPPING_FILE)

    dateien = sorted(input_dir.glob("*.csv"), key=_verarbeitungs_reihenfolge)
    print(f"{len(dateien)} Datei(en) in {input_dir} gefunden.")

    zusammenfassung = {"taeglich": 0, "monatlich": 0, "unbekannt": 0, "fehler": 0}
    fehler_liste = []

    for path in dateien:
        try:
            status = process_file(path, mapping, store_root, archive_dir, archivieren)
            zusammenfassung[status] += 1
        except PermissionError as e:
            # typisch: Speicher-CSV ist gerade in Excel geoeffnet
            zusammenfassung["fehler"] += 1
            fehler_liste.append((path.name, f"Datei gesperrt (in Excel offen?): {e.filename}"))
        except Exception as e:
            zusammenfassung["fehler"] += 1
            fehler_liste.append((path.name, f"{type(e).__name__}: {e}"))

    print("\n=== Zusammenfassung ===")
    print(f"Tagesdateien:   {zusammenfassung['taeglich']}")
    print(f"Monatsdateien:  {zusammenfassung['monatlich']}")
    print(f"Ohne EVU:       {zusammenfassung['unbekannt']}  (bleiben im Input-Ordner)")
    print(f"Fehler:         {zusammenfassung['fehler']}  (bleiben im Input-Ordner)")
    for name, grund in fehler_liste:
        print(f"  - {name}: {grund}")

    return zusammenfassung


# ---------------------------------------------------------------------------
# 5. Ausfuehrung
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    run()        
