"""Search, names and article numbers."""

import re

import pytest

from custom_components.nl_supermarket_catalog.matching import (
    Product,
    ProductIndex,
    find_products,
    is_valid_search,
    protect_quantity,
)
from custom_components.nl_supermarket_catalog.source import SourceError, parse_source, product_id

from .conftest import source

PRODUCTS = [
    Product(str(number), name, "")
    for number, name in enumerate(
        [
            "AH Stokbrood",
            "AH Halfvolle melk",
            "AH Volle melk",
            "Tomaten",
            "Tomaten gepeld",
            "Coca-Cola Zero",
            "L'OR Espresso",
        ]
    )
]

# How Shopping List Catalog 0.5.0 finds a quantity at the end of a name.
_UNITS = (
    r"pcs?|pieces?|packs?|packets?|rolls?|bottles?|cans?|jars?|boxe?s?|bags?|cartons?|tubs?|tubes?|loaf|loaves|"
    r"bunch(?:es)?|heads?|dozens?|units?|servings?|slices?|kgs?|g|gr|grams?|lbs?|pounds?|oz|ounces?|l|liters?|"
    r"litres?|ml|cl"
)
QUANTITIES = (
    re.compile(r"^(?P<name>.*?)\s*\((?P<qty>\d+)(?:\s+[^()]+)?\)$"),
    re.compile(rf"^(?P<name>.*?\S)\s+(?P<qty>\d+)\s*(?:{_UNITS})?\.?$", re.IGNORECASE),
)


@pytest.mark.parametrize(
    ("search", "names"),
    [
        ("melk", ["AH Volle melk", "AH Halfvolle melk"]),
        ("volle MELK", ["AH Volle melk"]),
        ("*brood", ["AH Stokbrood"]),
        ("tomaten -gepeld", ["Tomaten"]),
        ("tomaten -ge*", ["Tomaten"]),
        ("*brood | volle melk", ["AH Stokbrood", "AH Volle melk"]),
        ("brood", []),
        ("coca-cola", ["Coca-Cola Zero"]),
        ("l'or", ["L'OR Espresso"]),
        ("cola | espresso -coca-cola", ["L'OR Espresso", "Coca-Cola Zero"]),
        ("zero -coca-cola", []),
        ("-melk", []),
    ],
)
def test_search(search, names):
    assert [product.name for product in find_products(PRODUCTS, search)] == names


def test_valid_search():
    assert is_valid_search("melk")
    assert not any(map(is_valid_search, ["", "  ", "|", "-melk", "- | -a"]))


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Campina Melk 1 L", "Campina Melk [1 L]"),
        ("Campina Melk 1L", "Campina Melk [1L]"),
        ("Cola 6 x 330 ml", "Cola [6 x 330 ml]"),
        ("Pampers maat 4", "Pampers maat [4]"),
        ("Eieren (6 stuks)", "Eieren [6 stuks]"),
        ("Campina Melk 1L Pak", "Campina Melk 1L Pak"),
        ("7up Regular", "7up Regular"),
        ("Melk 1,5 L", "Melk 1,5 L"),
    ],
)
def test_size_is_not_a_quantity(name, expected):
    assert protect_quantity(name) == expected
    assert not any(pattern.match(expected) for pattern in QUANTITIES)


def test_label_has_size_only_when_needed():
    index = ProductIndex([Product("1", "Melk", "1 l"), Product("2", "Melk", "2 l"), Product("3", "Kaas", "500 g")])
    assert [index.label(product) for product in index.products.values()] == ["Melk [1 l]", "Melk [2 l]", "Kaas"]


def test_article_numbers():
    assert product_id("ah", "wi61007/ah-biologisch-halfvolle-melk") == "wi61007"
    assert product_id("jumbo", "arla-bio-halfvolle-melk-1-l-47868DSL") == "47868DSL"
    assert product_id("plus", "bio-houdbare-halfvolle-melk-pak-1000-ml-786533") == "786533"
    assert product_id("ah", "new-format") == "new-format"


def test_parse_source():
    shops = parse_source(source().encode())
    assert {shop: len(products) for shop, products in shops.items()} == {"ah": 6, "jumbo": 3, "plus": 1}


@pytest.mark.parametrize("raw", [b"", b"<html>", b"{}x", b"[1]", b'[{"n": "ah"}]', b'[{"n": "ah", "d": [{}]}]'])
def test_unknown_source_format(raw):
    with pytest.raises(SourceError):
        parse_source(raw)
