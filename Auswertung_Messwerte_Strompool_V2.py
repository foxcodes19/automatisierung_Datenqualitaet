# -*- coding: utf-8 -*-
"""
Created on Fri Sep 25 15:44:04 2026

@author: U007759
"""

import pandas as pd
from pathlib import Path
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np
import os
print("Arbeitsverzeichnis:", os.getcwd())

"""
Vergleich der Messdatenveränderung über die 5 Tage mit dem Ziel, Bestimmung ab welchem Tag die Datenqualität pro EVU auf einem guten Niveau ist"""

ZEITZONE = "Europe/Zurich"


def _eindeutiger_zeitindex(df):
    """Wandelt den Index (timestamp, Wdh) in einen eindeutigen Zeitindex mit
    Zeitzone um (Wdh=0 -> Sommerzeit, Wdh=1 -> Winterzeit).

    Je nach Export sind bei der Zeitumstellung 02:00-02:45 (Uhrzeit) oder
    02:15-03:00 (Intervall-Ende) doppelt - es wird die Variante verwendet,
    die einen eindeutigen Zeitindex ergibt.
    """
    ts = df.index.get_level_values("timestamp")
    sommerzeit = np.asarray(df.index.get_level_values("Wdh") == 0)

    for verschiebung in (pd.Timedelta(0), pd.Timedelta(minutes=15)):
        idx = (ts - verschiebung).tz_localize(
            ZEITZONE, ambiguous=sommerzeit, nonexistent="shift_forward") + verschiebung
        if idx.is_unique:
            df = df.copy()
            df.index = pd.DatetimeIndex(idx, name="timestamp")
            return df

    # Keine Variante eindeutig -> betroffene Zeitstempel anzeigen
    doppelt = df.index[df.index.duplicated(keep=False)]
    raise ValueError(f"Zeitindex nicht eindeutig, z.B.: {list(doppelt[:6])}")

def zusammenführung_lag(pfad, start, ende, spalte):
    pfad = Path(pfad)
    start, ende = pd.to_datetime(start, dayfirst=True), pd.to_datetime(ende, dayfirst=True)
    einlesen = {"sep": ";", "parse_dates": ["timestamp"], "date_format": "%d.%m.%Y %H:%M:%S",
                "usecols": ["timestamp", "Wdh", spalte]}
    dateien = {}
    for lag in range(1, 6):
        dateien[f"T-{lag}"] = pd.read_csv(pfad / f"Messwerte_T-{lag}.csv", **einlesen)
    dateien["Monatshistorie"] = pd.read_csv(pfad / "Messwerte_Monatshistorie.csv", **einlesen)

    # (timestamp, Wdh) als eindeutiger Schluessel
    for name, d in dateien.items():
        d["Wdh"] = d["Wdh"].fillna(0).astype(int)
        dateien[name] = d.set_index(["timestamp", "Wdh"])[spalte]

    gesamt = pd.concat(dateien, axis=1, join="inner")
    gesamt.columns = [f"Messwerte_{lag}" for lag in gesamt.columns]

    # Zeitraum filtern (start/ende ohne Zeitzone, wie bisher eingeben)
    ts = gesamt.index.get_level_values("timestamp")
    gesamt = gesamt[(ts >= start) & (ts < ende)]

    return _eindeutiger_zeitindex(gesamt).sort_index()

"""#Test der Funktion
dic = r"Q:\04_Aktuelle Produkte+Dienstleistungen\Strompool\21_Automatisierung\01_Kurzfristprognose\Daten\Localnet"
test = zusammenführung_lag(dic,"01.07.2026 00:15:00", "01.09.2026 00:00:00", "LGS")
test_egs = zusammenführung_lag(dic,"01.07.2026 00:15:00", "01.09.2026 00:00:00", "EGS")"""


def kurven_messwerte_lag (df,start,ende):
    fig, ax = plt.subplots(figsize=(14,6))
    for spalte in df.columns:
        ax.plot(df.index, df[spalte], label=spalte, linewidth=1)
    ax.set_title("Veränderungen Messdaten über die Zeit")
    ax.set_xlabel("Zeitintervall")
    ax.set_ylabel("Leistung [kW]")
    ax.legend(df.columns, bbox_to_anchor=(1.01, 1)) #mit bbox_to_anchor=(1.01, 1)) wird Legende Ausserhalb der Kurven dargestellt.
    ax.grid(True, alpha=0.3)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m.%Y"))
    fig.autofmt_xdate()
    plt.tight_layout()
    return plt.show()

"""#Test der Funktion
kurven_abbildung = kurven_messwerte_lag(test_egs, "01.07.2026 00:15:00", "01.09.2026 00:00:00")"""

def veraenderung_lag_Referenz(df, referenz="Messwerte_Monatshistorie"):
    ref = df[referenz]
    lags = df.drop(columns=referenz)

    prozent = lags.sub(ref, axis=0).abs().div(ref.replace(0,np.nan), axis=0)*100
    prozent = prozent.round(2)
    zusammenfassung = (lags.sum() - ref.sum()) / ref.sum()*100
        
    #Zusammenfassung pro Tag - Intervall um 15 Minuten verschieben
    korrektur_zi = df.copy()
    korrektur_zi.index = korrektur_zi.index - pd.Timedelta(minutes=15)
    
    #Zusammenfassung pro Tag - Intervall um 15 Minuten verschieben für Abweichung
    lags.index = lags.index - pd.Timedelta(minutes=15)
    ref.index = ref.index - pd.Timedelta(minutes=15)
    
    abweichung_lag = lags.sub(ref, axis=0).abs()
    
    #Abweichung Tag absolut
    tagessumme_abweichung_abs = abweichung_lag.resample("D").sum()/4

    #resample spezialform an Befehl von groupby (pandas) für Zeitreihen, deshalb hier effizienter. Wichtigsten Zeitabschnitte sind "15min", "h", "D", "W", "MS"
    #Zeilen ohne Daten werden ebenfalls abgebildet und verschwinden nicht
    tagessumme = korrektur_zi.resample("D").sum()/4
    
    tagessumme_ref = tagessumme[referenz]
    
    zfs_tagesabweichung = tagessumme_abweichung_abs.div(tagessumme_ref, axis=0)*100
    zfs_tagesabweichung = zfs_tagesabweichung.round(2)
    
    return prozent , zusammenfassung, zfs_tagesabweichung, abweichung_lag

"""#Test der Funktion. Alle Auswertungen sind in Prozent!
test_proz, test_zusammenfassung, test_tag, test_lag = veraenderung_lag_Referenz(test)"""


#Auswertung der Datenqualität pro Lag

def kennzahlen_versaende_lag(lag, ref):
    #nur Werte vergleichen, wo die Lastgänge und Referenz einen Wert haben
    paar = pd.concat({"lag": lag, "ref": ref}, axis=1).dropna()
    n = len(paar)
    soll = len(ref)
    fehlend = int((lag.isna() & ref.notna()).sum())
    if n==0 or paar["ref"].sum()==0:
        return pd.Series({"Werte verglichen":n, "Fehlende Werte": fehlend})
    
    d = paar["lag"]-paar["ref"]
    ref_summe = paar["ref"].sum()
    
    return pd.Series({
        #Anzahl Werte die verglichen wurden
        "Werte verglichen [Anzahl 1/4 h]":n,
        #Wie viele Werte fehlen --> Anpassen!!!!!!!!!!!!
        "Fehlende Werte":fehlend,
        #Anteil der fehlenden Werte
        "Anteil": round(fehlend/soll*100,2),
        #Energie LGS / EGS im Zeitintervall der vorhandenen Daten im Monatsvesand
        "Energie referenz [MWh]": ref_summe/4,
        #Summe an Abweichung von Zeitreihe zum Monatsversand
        "Energie-Differenz [MWh]": d.sum()/4,
        #Prozentualer Unterschied der Summenabweichung zum Monatsversand
        "Energie Bias": round(d.sum()/ref_summe*100,2),
        #Prozentualer Unterschied der absolten Abweichung gegenüber der Monatsversand-Summe
        "WAPE": round(d.abs().sum() / ref_summe*100,2),
        #Wie viele Werte (Viertelstunden) sind grösser als 10% zum Monatslastgang --> oder Mindestleistung ergänzen!!
        "Anzahl starke Ausreisser": int((d/paar["ref"]>0.1).sum())
        })
    

"""test_lag = kennzahlen_versaende_lag(test["Messwerte_T-1"], test["Messwerte_Monatshistorie"])

ergebnisse = {}
for i in range(1,6):
    ergebnisse[f'test_lag{i}'] = kennzahlen_versaende_lag(test[f"Messwerte_T-{i}"],test["Messwerte_Monatshistorie"])
    
tabelle = pd.DataFrame(ergebnisse).T
print(tabelle)"""
    
    
'''------------------------------------Funktionen für alle Strompool-EVU------------------------------------'''

#Funktion für alle Ordner in Daten erstellen:
def durchlauf_strompool_zusammenführung(basispfad,start,ende,spalte):
    basis = Path(basispfad)
    ergebnisse = {}
    for ordner in sorted(basis.iterdir()):
        #Befehl is_dir schaut ob in Ordner weitere Unterordner vorhanden sind (True, false output), wenn false --> continue
        if not ordner.is_dir():
            continue
        try:
            df = zusammenführung_lag(ordner,start,ende,spalte)
        except (FileNotFoundError, ValueError) as fehler:
            print(f"{ordner.name} übersprungen: {fehler}")
            continue
        if df.empty:
            print(f"Hinweis: {ordner} hat im bestimmten Zeitraum vom ",start," bis ",ende,"keine Daten")
        ergebnisse[ordner.name] = df
    return ergebnisse

daten_strompool = Path(r"Q:\04_Aktuelle Produkte+Dienstleistungen\Strompool\21_Automatisierung\01_Kurzfristprognose\Daten")
startzeit = "01.10.2026 00:15:00"
endzeit = "01.11.2026 00:00:00"
richtung = "LGS"


Zusammenführung_Strompool_LGS = durchlauf_strompool_zusammenführung(daten_strompool, startzeit, endzeit, richtung)



'''------------ Auswertung Strompool Veränderung Lag Referenz (Erste Auswertung) ------------'''
#Auswertung der prozentualen Abweichung pro Viertelstunde
prozent_alle ={}
#Auswertung der prozentualen Abweichung auf Summe des gesamte Zeitinterval
zfs_strompool_zi = {}
#Auswertung der prozentualen Abweichung auf Tagessumme
zfs_strompool_tag = {}
#Auswertung der viertelstündlichen Abweichung 
zfs_strompool_lastgang = {}

for name, df in Zusammenführung_Strompool_LGS.items():
    if df.empty:
        print(f"{name} übersprungen: Keine Daten von ",startzeit," bis ", endzeit,"vorhanden")
        continue
    prozent, zusammenfassung, zfs_tagesabweichung, abweichung_lag = veraenderung_lag_Referenz(df)
    prozent_alle[name] = prozent
    zfs_strompool_zi[name]= zusammenfassung
    zfs_strompool_tag[name] = zfs_tagesabweichung
    zfs_strompool_lastgang[name] = abweichung_lag

uebersicht = pd.DataFrame(zfs_strompool_zi).T.round(2)
print(uebersicht)

for name, df in zfs_strompool_zi.items():
    print(name, df.shape)
    

'''------------ Auswertung Strompool Deep dive (Tiefere Auswertung) ------------'''

#Zusammenfassung Deep Dive von allen EVU
deep_dive_strompool = {}

#Durchläuft alle Namen und DF pro EVU im Ordner
for name, df in Zusammenführung_Strompool_LGS.items():
    if df.empty:
        print(f"{name} übersprungen: Keine Daten von ",startzeit," bis ", endzeit,"vorhanden")
        continue
    deep_dive_evu = {}
    for i in range(1,6):
        deep_dive_evu[f'test_lag{i}'] = kennzahlen_versaende_lag(df[f"Messwerte_T-{i}"],df["Messwerte_Monatshistorie"])
    deep_dive_strompool[name] = pd.DataFrame(deep_dive_evu).T





from matplotlib.colors import LinearSegmentedColormap

AMPEL = LinearSegmentedColormap.from_list(
    "ampel", ["#1a9641", "#a6d96a", "#fdae61", "#d7191c"])
def heatmap_abweichungen(name, df):
    daten = df.T  # jede Spalte wird eine horizontale Linie
    grenze = 5  # Skala symmetrisch um 0
 
    fig, ax = plt.subplots(figsize=(12, 4))
    im = ax.imshow(daten, cmap=AMPEL, vmin=0, vmax=grenze, aspect="auto",
                   interpolation="nearest")  # scharfe Grenzen zwischen den Linien
 
    # ca. 10 Beschriftungen auf der x-Achse, egal wie viele Zeilen das df hat
    schritt = max(1, len(df) // 10)
    labels = df.index[::schritt]
    if hasattr(labels, "strftime"):  # Datum kurz darstellen
        labels = labels.strftime("%d.%m. %H:%M")
    ax.set_xticks(range(0, len(df), schritt), labels, rotation=45, ha="right")
    ax.set_yticks(range(len(df.columns)), df.columns)
 
    ax.set_title(f"Abweichung zum Monatsversand - {name}")
    ax.set_xlabel("Tage")
    fig.colorbar(im, ax=ax, label="Abweichung (%)")
    fig.tight_layout()
    return fig, ax
        

''' ---------------------- Inputs-----------------'''
#Zusammenfassung Funktionen einzelne EVU
#Grundlagen:
    # zusammenführung_lag --> Zusammenführen der Dateien Lag und Referenz Inputs(pfad, start, ende, spalte)
    # dic = r"Q:\04_Aktuelle Produkte+Dienstleistungen\Strompool\21_Automatisierung\01_Kurzfristprognose\Daten\VP_Youtility_LOCALNET_AG-ST"
    # test = zusammenführung_lag(dic,"01.07.2026 00:15:00", "01.09.2026 00:00:00", "LGS")
    # test_egs = zusammenführung_lag(dic,"06.08.2026 00:15:00", "01.09.2026 00:00:00", "EGS")
    
#Auswertung Dateien
    # veraenderung_lag_Referenz --> vereinfachter Vergleich --> Wohl nicht aussagekräftig genug
    # kennzahlen_versaende_lag --> ausführliche Auswertung der Lastgänge, inputs(lag, ref)
    


daten_strompool = Path(r"Q:\04_Aktuelle Produkte+Dienstleistungen\Strompool\21_Automatisierung\01_Kurzfristprognose\Daten")
startzeit = "01.07.2026 00:15:00"
endzeit = "01.10.2026 00:00:00"
richtung = "LGS"

Zusammenführung_Strompool = durchlauf_strompool_zusammenführung(daten_strompool, startzeit, endzeit, richtung)

#Zusammenfassung Deep Dive von allen EVU
deep_dive_strompool = {}

#Durchläuft alle Namen und DF pro EVU im Ordner
for name, df in Zusammenführung_Strompool.items():
    if df.empty:
        print(f"{name} übersprungen: Keine Daten von ",startzeit," bis ", endzeit,"vorhanden")
        continue
    deep_dive_evu = {}
    for i in range(1,6):
        deep_dive_evu[f'test_lag{i}'] = kennzahlen_versaende_lag(df[f"Messwerte_T-{i}"],df["Messwerte_Monatshistorie"])
    deep_dive_strompool[name] = pd.DataFrame(deep_dive_evu).T


"Grafik für alle erstellen lassen"
#Soll die Grafik gespeichert werden oder nicht?
grafik_speichern = True
heute = pd.Timestamp.today().strftime("%Y%m%d") 

for name, df in zfs_strompool_tag.items():
    if df.empty:
        print(f"{name} übersprungen: Keine Daten von ",startzeit," bis ", endzeit,"vorhanden")
        continue
    fig, ax  = heatmap_abweichungen(name, df)    
    
    if grafik_speichern:
        ordner_abb = daten_strompool/name/"Auswertung"
        ordner_abb.mkdir(parents=True, exist_ok=True)
        datei = ordner_abb / f"{heute}_Heatmap_abweichung_{richtung}_{name}.png"
        fig.savefig(datei, dpi=150, bbox_inches="tight")
        print("Gespeichert:", datei)



#Test, ob alles LGS Zeitreihen sind, sprich immer zuerst die EGS kommt

for name, df in Zusammenführung_Strompool_LGS.items():
    plt.figure(figsize=(15, 5))
    plt.plot(df.index,df["Messwerte_T-1"],linewidth=0.5)
    plt.xlabel("Zeit")
    plt.ylabel("Leistung [kW]")
    plt.title(f"Lastgang {name}")
    plt.grid(True)
    plt.tight_layout()
    plt.show()