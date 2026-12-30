"""Search syntax and catalog names for supermarket products."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from fnmatch import fnmatchcase
from typing import NamedTuple

# Shopping List Catalog reads a number with one of these units at the end of a name as a quantity.
_UNITS = (
    r"pcs?|pieces?|packs?|packets?|rolls?|bottles?|cans?|jars?|boxe?s?|bags?|cartons?|tubs?|tubes?|loaf|loaves|"
    r"bunch(?:es)?|heads?|dozens?|units?|servings?|slices?|kgs?|g|gr|grams?|lbs?|pounds?|oz|ounces?|l|liters?|"
    r"litres?|ml|cl"
)
_TRAILING_SIZE = re.compile(rf"^(?P<name>.*?\S)\s+(?P<size>(?:\d+\s*x\s*)?\d+\s*(?:{_UNITS})?\.?)$", re.IGNORECASE)
_TRAILING_PARENTHESES = re.compile(r"^(?P<name>.*?\S)\s*\((?P<size>\d+(?:\s+[^()]+)?)\)$")


class Product(NamedTuple):
    """One product of a shop."""

    id: str
    name: str
    size: str


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _patterns(term: str) -> list[str]:
    """Split a term in the same words as a name, so that coca-cola finds the words coca and cola."""
    return re.findall(r"[\w*]+", term)


def _alternatives(search: str) -> list[tuple[list[str], list[list[str]]]]:
    parsed = []
    for alternative in search.casefold().split("|"):
        terms = alternative.split()
        required = [pattern for term in terms if not term.startswith("-") for pattern in _patterns(term)]
        excluded = [patterns for term in terms if term.startswith("-") and (patterns := _patterns(term))]
        if required:
            parsed.append((required, excluded))
    return parsed


def is_valid_search(search: str) -> bool:
    """Return whether the search has at least one word to look for."""
    return bool(_alternatives(search))


def find_products(products: Iterable[Product], search: str) -> list[Product]:
    """Return the products that match a search, shortest names first.

    word: the name has this word. -word: it does not. *: any letters. a | b: search a or search b.
    """
    alternatives = _alternatives(search)

    def matches(name: str) -> bool:
        name_words = _words(name)

        def has(pattern: str) -> bool:
            return any(fnmatchcase(word, pattern) for word in name_words)

        return any(
            all(map(has, required)) and not any(all(map(has, patterns)) for patterns in excluded)
            for required, excluded in alternatives
        )

    return sorted(
        (product for product in products if matches(product.name)),
        key=lambda product: (len(product.name), product.name, product.size, product.id),
    )


def protect_quantity(name: str) -> str:
    """Put a size at the end of a name in brackets, so that it is not read as a quantity."""
    for pattern in (_TRAILING_PARENTHESES, _TRAILING_SIZE):
        if match := pattern.match(name):
            return f"{match['name']} [{match['size']}]"
    return name


class ProductIndex:
    """The products of one shop, with the names to show in the catalog."""

    def __init__(self, products: Iterable[Product]) -> None:
        self.products = {product.id: product for product in products}
        self._names = Counter(product.name for product in self.products.values())

    def label(self, product: Product) -> str:
        """Return the catalog name, with the size when the shop sells several products with this name."""
        if product.size and self._names[product.name] > 1:
            return f"{product.name} [{product.size}]"
        return protect_quantity(product.name)

    def has_name(self, name: str) -> bool:
        """Return whether the shop sells a product with exactly this name."""
        return name in self._names

    def by_name(self) -> Mapping[str, list[Product]]:
        """Group the products by name."""
        result: dict[str, list[Product]] = {}
        for product in self.products.values():
            result.setdefault(product.name, []).append(product)
        return result

    def find(self, search: str) -> list[Product]:
        """Return the products that match a search."""
        return find_products(self.products.values(), search)
