# -*- coding: utf-8 -*-
"""
Created on Fri Sep 25 15:44:04 2026

@author: U007759
"""

import pandas as pd
from pathlib import Path
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.colors import LinearSegmentedColormap
import numpy as np
import os
print("Arbeitsverzeichnis:", os.getcwd())

"""
Vergleich der Messdatenveränderung über die 5 Tage mit dem Ziel, Bestimmung ab welchem Tag die Datenqualität pro EVU auf einem guten Niveau ist"""


def zusammenführung_lag(pfad, start, ende, spalte):
    pfad = Path(pfad)
    start, ende = pd.to_datetime(start,dayfirst=True), pd.to_datetime(ende,dayfirst=True)
    einlesen = {"sep": ";", "index_col":"timestamp", "parse_dates":["timestamp"], "date_format": "%d.%m.%Y %H:%M:%S", "usecols":["timestamp", spalte]}
    dateien = {}
    for lag in range(1,6):
        dateien[f"T-{lag}"] = pd.read_csv(pfad/f"Messwerte_T-{lag}.csv",**einlesen)
    dateien["Monatshistorie"] = pd.read_csv(pfad/"Messwerte_Monatshistorie.csv", **einlesen)
    gesamt = pd.concat(dateien, axis=1, join="inner").sort_index()
    gesamt.columns = [f"Messwerte_{lag}" for lag, sp in gesamt.columns]
    gesamt = gesamt[(gesamt.index >= start) & (gesamt.index < ende)]
    return gesamt

#Test der Funktion
#dic = r"Q:\04_Aktuelle Produkte+Dienstleistungen\Strompool\21_Automatisierung\01_Kurzfristprognose\Daten\VP_Youtility_LOCALNET_AG-ST"
#test = zusammenführung_lag(dic,"01.07.2026 00:15:00", "01.09.2026 00:00:00", "LGS")
#test_egs = zusammenführung_lag(dic,"06.08.2026 00:15:00", "01.09.2026 00:00:00", "EGS")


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

#Test der Funktion
#kurven_abbildung = kurven_messwerte_lag(test_egs, "01.07.2026 00:15:00", "01.09.2026 00:00:00") 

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
    
    return prozent , zusammenfassung, zfs_tagesabweichung

#Test der Funktion
#test_proz, test_zusammenfassung, test_tag = veraenderung_lag_Referenz(test)



#Auswertung der Datenqualität pro Lag

def kennzahlen_versaende_lag(lag, ref):
    #nur Werte vergleichen, wo die Lastgänge und Referenz einen Wert haben
    paar = pd.concat({"lag": lag, "ref": ref}, axis=1).dropna()
    n = len(paar)
    fehlend = int((lag.isna() & ref.notna()).sum())
    if n==0 or paar["ref"].sum()==0:
        return pd.Series({"Werte verglichen":n, "Fehlende Werte": fehlend})
    
    d = paar["lag"]-paar["ref"]
    ref_summe = paar["ref"].sum()
    
    return pd.Series({
        "Werte verglichen":n,
        "Anzahl Tage":n/96,
        "Fehlende Werte":fehlend,
        "Energie referenz": ref_summe/4000,
        "Energie-Differenz": d.sum()/4000,
        #Prozentuale Abweichung im Vergleich zum Referenzwert (nicht absolute Werte)
        "Energie Bias": round(d.sum()/ref_summe*100,2),
        #Prozentuale absolute Abweichung über die gesamte Zeitperiode
        "WAPE": round(d.abs().sum() / ref_summe*100,2),
        "Anzahl starke Ausreisser": int((d/paar["ref"]>0.1).sum())
        })
    
def kennzahlen_alle_lags(df, referenz="Messwerte_Monatshistorie"):
    ref = df[referenz]
    ergebnisse = {}
    for spalte in df.columns:
        if spalte == referenz:
            continue
        ergebnisse[spalte] = kennzahlen_versaende_lag(df[spalte], ref)
    return pd.DataFrame(ergebnisse).T    

  
#Auswertung der Abweichungen pro Tag und Lag --> Heatmap pro Tag erstellen

AMPEL = LinearSegmentedColormap.from_list(
    "ampel", ["#1a9641", "#a6d96a", "#fdae61", "#d7191c"])
def heatmap_abweichungen(df):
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
 
    ax.set_title("Abweichung zum Monatsversand")
    ax.set_xlabel("Tage")
    ax.set_ylabel("Datenversand")
    fig.colorbar(im, ax=ax, label="Abweichung (%)")
    fig.tight_layout()
    plt.show()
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
    
#Auswertung Evolon

dic = r"Q:\04_Aktuelle Produkte+Dienstleistungen\Strompool\21_Automatisierung\01_Kurzfristprognose\Daten\VP_Youtility_EVOLON ab 1.4.2026 ESAG-LYSS-ST"
EVO_LGS = zusammenführung_lag(dic,  "01.07.2026 00:15:00", "01.11.2026 00:00:00", "LGS")
#EVO_EGS = zusammenführung_lag(dic, "01.11.2026 00:15:00", "01.11.2026 00:00:00", "EGS")

EVO_Lags_LGS = kennzahlen_alle_lags(EVO_LGS)

evo_prozent, evo_zusammenfassung, evo_tag = veraenderung_lag_Referenz(EVO_LGS)

fig, ax = heatmap_abweichungen(evo_tag)

#Auswertung Sumiswald

dic = r"Q:\04_Aktuelle Produkte+Dienstleistungen\Strompool\21_Automatisierung\01_Kurzfristprognose\Daten\VP_Youtility_E_SUMISWALD-ST"
SUM_LGS = zusammenführung_lag(dic,  "01.09.2026 00:15:00", "01.11.2026 00:00:00", "LGS")
#SUM_EGS = zusammenführung_lag(dic, "01.11.2026 00:15:00", "01.11.2026 00:00:00", "EGS")

SUM_Lags_LGS = kennzahlen_alle_lags(SUM_LGS)

SUM_prozent, SUM_zusammenfassung, SUM_tag = veraenderung_lag_Referenz(SUM_LGS)

fig, ax = heatmap_abweichungen(SUM_tag)



#EVO_Lags_EGS = kennzahlen_alle_lags(EVO_EGS)

#Kallnach
dic = r"Q:\04_Aktuelle Produkte+Dienstleistungen\Strompool\21_Automatisierung\01_Kurzfristprognose\Daten\VP_Youtility_EV_KALLNACH-ST"

KAL_LGS = zusammenführung_lag(dic, "01.07.2026 00:15:00", "01.11.2026 00:00:00", "LGS")
    
kal_Lags_LGS = kennzahlen_alle_lags(KAL_LGS)

#Werden diese änderungen angezeigt?

#ist das sogar live?