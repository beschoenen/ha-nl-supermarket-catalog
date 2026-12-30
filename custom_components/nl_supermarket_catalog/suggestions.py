"""Standard tiles to choose from when a shop is added."""

from __future__ import annotations

from collections.abc import Container
from typing import Any

from .const import CONF_CATEGORY, CONF_MAX_PRODUCTS, CONF_MODE, CONF_SEARCH, CONF_TITLE, MODE_FOLLOW
from .matching import ProductIndex

SUGGESTED_PRODUCTS = 6

# Field in the setup dialog: category, and the search of each tile. {brand} is the key of the shop,
# which is also the word for its own brand.
_TILES: dict[str, tuple[str, dict[str, str]]] = {
    "produce": (
        "Groente en fruit",
        {
            "Bananen": "{brand} bananen -melk -*soesjes -brood -vriesverse -appels",
            "Appels": "appels -*box -bananen -gedroogd* -peren | {brand} handappels",
            "Sinaasappels": "{brand} *sinaasappelen | {brand} *sinaasappels",
            "Druiven": "{brand} druiven",
            "Tomaten": "{brand} *tomaten -gepeld* -*soep -passata -*gedroogd* -gezeefd* -*saus -*blokjes",
            "Komkommer": "{brand} komkommer -*salade -*rauwkost -*tomaatjes -*spread -dressing -roomkaas -smoothie",
            "Paprika": "{brand} paprika rood | {brand} paprika geel | {brand} paprika groen | {brand} paprika mix",
            "Uien": "{brand} *uien -gebakken -gefrituurde",
            "Knoflook": (
                "{brand} knoflook -*garnal* -zalm* -croutons -dip -scrocchi -olijven -tomatenpuree -champignons -bbq "
                "-crackers -*chips -*saus -*brood -*mayo* -wok* -tomatenblokjes"
            ),
            "Aardappelen": "{brand} *aardappelen -*schotel",
            "Broccoli": "{brand} broccoli -kaas -pluche -*bloemkool* -wortel -*soep",
            "Sla": "{brand} *sla -olie",
        },
    ),
    "dairy": (
        "Zuivel en eieren",
        {
            "Melk": "{brand} halfvolle melk | {brand} volle melk | {brand} magere melk",
            "Eieren": "{brand} eieren -gevulde -gekookte",
            "Yoghurt": "{brand} volle yoghurt -aardbei -straccia* | {brand} halfvolle yoghurt | {brand} magere yoghurt",
            "Kwark": "magere kwark | volle kwark | halfvolle kwark | franse kwark",
            "Boter": "{brand} roomboter gezouten | {brand} roomboter ongezouten",
            "Kaas": "{brand} goudse plakken | {brand} kaas plakken -feta -tosti",
        },
    ),
    "bread": (
        "Brood en beleg",
        {
            "Brood": (
                "{brand} heel -*vlaai -tulband -*bonen -*taart -nootmuskaat | "
                "{brand} half -*vlaai -tulband -*gehakt -*taart"
            ),
            "Crackers": "{brand} crackers",
            "Pindakaas": "{brand} pindakaas | calvé pindakaas",
            "Hagelslag": "{brand} *hagelslag -varianten | venz *hagelslag",
        },
    ),
    "meat": (
        "Vlees en vis",
        {
            "Kipfilet": "{brand} kipfilet -gerookt* -roasted -bieslook -wortel -honing",
            "Gehakt": "{brand} rundergehakt | {brand} gemengd gehakt | {brand} kipgehakt",
            "Zalm": "{brand} *zalmfilet | {brand} gerookte zalm -bagel -wrap -*salade -plantaardig",
        },
    ),
    "pantry": (
        "Voorraad",
        {
            "Pasta": "{brand} spaghetti | {brand} penne | {brand} fusilli | {brand} macaroni",
            "Rijst": "{brand} *rijst -*brokken* -kip -bloemkool* -broccoli* -*mix -drink",
            "Tomatenblokjes": "{brand} tomatenblokjes | {brand} passata",
            "Olijfolie": "{brand} olijfolie -in -spray -zon",
            "Koffie": "aroma *koffiebonen | aroma *filterkoffie | aroma *snelfilter*",
            "Thee": "{brand} *thee -ijsthee",
        },
    ),
    "drinks": (
        "Dranken",
        {
            "Water": "{brand} *mineraalwater -munt -citroen",
            "Sinaasappelsap": "{brand} sinaasappelsap",
            "Frisdrank": "{brand} cola | {brand} sinas -ijsjes | coca cola zero -cherry -lemon -vanilla",
        },
    ),
    "household": (
        "Huishouden",
        {
            "Toiletpapier": "{brand} toiletpapier -vochtig",
            "Keukenpapier": "{brand} keukenpapier | {brand} keukenrol",
            "Afwasmiddel": "{brand} afwasmiddel | dreft afwasmiddel",
            "Vaatwastabletten": "{brand} vaatwastabletten | sun vaatwastabletten",
            "Wasmiddel": "{brand} wasmiddel -pakket | robijn wasmiddel -pakket",
        },
    ),
}


def suggested_tiles(shop: str, index: ProductIndex, taken: Container[str]) -> dict[str, list[dict[str, Any]]]:
    """Return the tile settings to suggest, for each field in the setup dialog. Runs in the executor.

    Tiles without products in this shop, and tiles with a name in taken (in lower case), are left out.
    """
    result = {}
    for field, (category, searches) in _TILES.items():
        tiles = []
        for title, template in searches.items():
            search = template.format(brand=shop)
            if title.casefold() not in taken and index.find(search):
                tiles.append(
                    {
                        CONF_CATEGORY: category,
                        CONF_TITLE: title,
                        CONF_SEARCH: search,
                        CONF_MODE: MODE_FOLLOW,
                        CONF_MAX_PRODUCTS: SUGGESTED_PRODUCTS,
                    }
                )
        if tiles:
            result[field] = tiles
    return result
