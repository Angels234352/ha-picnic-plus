# Picnic Plus für Home Assistant

Erweitert die eingebaute **Picnic**-Integration um:

| Dienst | Was er macht |
|---|---|
| `picnic_plus.search` | Produkte bei Picnic suchen (Antwort mit ID, Name, Packung, Preis) |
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

`r.status` ist `added`, `unavailable` oder `not_in_history`; bei den letzten beiden
enthält `r.alternatives` passende Produkte aus der Picnic-Suche.
