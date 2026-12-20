"""Assign groceries to a small, fixed set of categories by keyword.

Works on product names from any shop (Picnic, Flaschenpost, ...) and on
Picnic's own category names, so both shops end up in the same groups.
Each keyword is a regular expression searched in the lower-cased name;
``\\b`` marks word boundaries for short or ambiguous words.
"""

from __future__ import annotations

import re

SONSTIGES = "Sonstiges"

# Display order. Categories are tried top to bottom, so the order also
# settles names that match several (e.g. "Hühnereier" -> Milch, Käse & Eier).
CATEGORIES: list[tuple[str, list[str]]] = [
    ("Tiefkühl", [r"tiefkühl", r"\btk\b", r"\beis\b", r"eiscreme", r"gefrier",
                  r"rahmspinat", r"pizza", r"pommes"]),
    ("Getränke", [
        r"\bmate\b", r"club-mate", r"spezi", r"\bcola\b", r"cola\b", r"fanta",
        r"sprite", r"limo", r"wasser\b", r"\bmedium\b", r"\bspritzig\b",
        r"\bstill\b", r"saft\b", r"schorle", r"\bbier", r"radler", r"\bpils",
        r"helles\b", r"weizen\b", r"\bweine?\b", r"rotwein", r"weißwein",
        r"\bsekt\b", r"kaffee", r"espresso", r"\btee\b", r"eistee",
        r"energy", r"getränk", r"sirup", r"smoothie", r"kokoswasser",
        r"mio mio", r"fritz", r"kombucha", r"alkoholfrei", r"0,0 ?%",
    ]),
    ("Süßes & Snacks", [
        r"schoko", r"riegel", r"keks", r"cookie", r"oreo", r"milka",
        r"\bkinder\b", r"bonbon", r"gummi", r"haribo", r"chips", r"flips",
        r"nüsse", r"erdnuss", r"cashew", r"mandeln\b", r"walnuss", r"pistazie",
        r"studentenfutter", r"reiswaffel", r"waffel", r"praline", r"lakritz",
        r"süßigkeit", r"popcorn", r"salzstangen", r"cracker", r"hitschies",
    ]),
    ("Obst & Gemüse", [
        r"apfel", r"äpfel", r"banane", r"birne", r"orange", r"mandarine",
        r"clementine", r"zitrone", r"limette", r"granatapfel", r"traube",
        r"beere", r"kiwi", r"mango", r"ananas", r"melone", r"avocado",
        r"dattel", r"feige", r"pfirsich", r"nektarine", r"pflaume", r"kirsch",
        r"tomate(?!nmark)", r"gurke", r"paprika(?!pulver)", r"zwiebel",
        r"lauch", r"porree", r"knoblauch", r"kartoffel", r"möhre", r"karotte",
        r"brokkoli", r"blumenkohl", r"kohl", r"spinat", r"salat", r"rucola",
        r"zucchini", r"aubergine", r"kürbis", r"pilz", r"champignon",
        r"sellerie", r"fenchel", r"radieschen", r"rettich", r"ingwer",
        r"petersilie", r"basilikum", r"minze", r"koriander", r"schnittlauch",
        r"\bdill\b", r"\bkräuter\b", r"\berbsen?\b", r"zuckererbse",
        r"zuckerschote", r"\bbohnen?\b", r"\bmais\b", r"spargel", r"rote bete",
        r"obst", r"gemüse",
    ]),
    ("Milch, Käse & Eier", [
        r"(?<!kokos)(?<!mandel)(?<!hafer)milch", r"joghurt", r"jogurt", r"skyr",
        r"quark", r"sahne", r"schmand", r"crème fraîche", r"creme fraiche",
        r"butter", r"käse", r"gouda", r"edamer", r"emmentaler", r"mozzarella",
        r"\bfeta\b", r"parmesan", r"grana padano", r"camembert", r"\bbrie\b",
        r"halloumi", r"\beier?\b", r"eier\b", r"kefir", r"pudding",
        r"grießbrei", r"griessbrei", r"margarine",
    ]),
    ("Fleisch & Fisch", [
        r"hähnchen", r"huhn", r"\bpute", r"\brind", r"steak", r"hack",
        r"schwein", r"schnitzel", r"wurst", r"salami", r"schinken", r"speck",
        r"bacon", r"aufschnitt", r"lachs", r"forelle", r"thunfisch", r"fisch",
        r"garnele", r"shrimp", r"kabeljau", r"hering", r"fleisch", r"geflügel",
        r"\blamm", r"chorizo", r"mortadella",
    ]),
    ("Brot & Backwaren", [
        r"brot\b", r"brötchen", r"toast", r"baguette", r"croissant", r"laugen",
        r"brezel", r"knäcke", r"\bwraps?\b", r"tortilla", r"kuchen",
        r"ciabatta",
    ]),
    ("Vorrat & Konserven", [
        r"nudel", r"pasta", r"spaghetti", r"penne", r"fusilli", r"reis\b",
        r"quinoa", r"couscous", r"bulgur", r"linsen", r"kichererbse",
        r"haferflocken", r"müsli", r"cornflakes", r"\bmehl", r"zucker\b",
        r"salz\b", r"pfeffer", r"gewürz", r"paprikapulver", r"curry", r"zimt",
        r"lorbeer", r"essig", r"öl\b", r"senf", r"ketchup", r"mayo", r"sauce",
        r"soße", r"brühe", r"\bfond", r"\bdosen?\b", r"konserve", r"passata",
        r"tomatenmark", r"pesto", r"honig", r"marmelade", r"konfitüre",
        r"nutella", r"aufstrich", r"hummus", r"oliven", r"kapern", r"\bglas\b",
        r"backpulver", r"hefe", r"kokosmilch", r"hafermilch", r"mandelmilch",
    ]),
    ("Drogerie & Haushalt", [
        r"spülmittel", r"waschmittel", r"spülmaschine", r"\btabs\b",
        r"reiniger", r"toilettenpapier", r"küchenrolle", r"taschentü",
        r"müllbeutel", r"shampoo", r"duschgel", r"seife", r"zahnpasta",
        r"zahnbürste", r"\bdeo\b", r"windel", r"folie", r"backpapier",
        r"schwamm", r"batterie", r"pfand", r"kerze",
    ]),
]

# Checked before CATEGORIES: names whose keywords would otherwise point to
# the wrong group (e.g. "Pudding Schokolade", "Passata Tomatenpüree").
PRIORITY: list[tuple[str, list[str]]] = [
    ("Milch, Käse & Eier", [r"pudding", r"grießbrei", r"griessbrei", r"milchreis"]),
    ("Vorrat & Konserven", [r"passata", r"tomatenpüree", r"tomatenmark",
                            r"meerrettich", r"polenta", r"grieß\b", r"in olivenöl\b(?!.*fisch)"]),
    ("Obst & Gemüse", [r"broccoli", r"brokkoli"]),
]

CATEGORY_ORDER = [name for name, _ in CATEGORIES] + [SONSTIGES]
_COMPILED = [
    (name, [re.compile(w) for w in words]) for name, words in PRIORITY + CATEGORIES
]


def categorize(name: str) -> str:
    """Category for a product name, or ``Sonstiges``."""
    text = (name or "").lower()
    for category, patterns in _COMPILED:
        if any(p.search(text) for p in patterns):
            return category
    return SONSTIGES


def category_rank(category: str) -> int:
    try:
        return CATEGORY_ORDER.index(category)
    except ValueError:
        return len(CATEGORY_ORDER)
