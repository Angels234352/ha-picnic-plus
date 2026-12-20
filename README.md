# Picnic Plus für Home Assistant

Erweitert die eingebaute **Picnic**-Integration um:

| Dienst | Was er macht |
|---|---|
| `picnic_plus.search` | Produkte bei Picnic suchen (Antwort mit ID, Name, Packung, Preis, Bild). Mit `publish: true` landen die Treffer im Sensor `sensor.picnic_auswahl` fürs Dashboard |
| `picnic_plus.sync_history` | Gelieferte Bestellungen lesen und jedes Produkt in `todo.bestellhistorie` schreiben |
| `picnic_plus.history` | Bereits bestellte Produkte abfragen, z. B. Stichwort „Milch“ |
| `picnic_plus.reorder` | „Milch“ → zuletzt bestellte Milch in den Warenkorb. Gibt es sie nicht mehr, kommen Alternativen zurück (`status: unavailable`) |
| `picnic_plus.add_product` | Produkt per ID in den Warenkorb, z. B. eine gewählte Alternative |

Es wird **keine eigene Anmeldung** gespeichert: Picnic Plus nutzt den Login der
eingerichteten Picnic-Integration.

## Installation

1. HACS → ⋮ → *Benutzerdefinierte Repositories* → diese URL, Typ *Integration*.
2. „Picnic Plus“ installieren, Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → *Integration hinzufügen* → „Picnic Plus“.

## Beispiel

```yaml
action: picnic_plus.reorder
data:
  keyword: Milch
  amount: 2
response_variable: r
```

`r.status` ist `added`, `unavailable`, `not_in_history` oder `unclear` (mehrere Produkte in einem Eintrag, z. B. „Reis oder Quinoa“); bei den letzten drei
enthält `r.alternatives` passende Produkte aus der Picnic-Suche.

## Bereinigung von Listeneinträgen

Suche und Nachbestellen bereinigen Einträge automatisch: Mengen und Einheiten
(„Cashews 100 g“, „Olivenöl 0,5 l“), Hinweise in Klammern („Forelle (frisch)“)
und „falls nicht da“ werden ignoriert.
