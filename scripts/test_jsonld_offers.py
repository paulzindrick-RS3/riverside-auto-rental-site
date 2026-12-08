#!/usr/bin/env python3
"""JSON-LD offers must not look like invalid Google Product snippets.

Google's Product snippet rules (Search Central, updated 2026-09-08) require
an Offer to expose price or a single priceSpecification.price. A Service
that uses the property name "offers" is what Search Console reports as a
Product snippet. Rental rates belong on Service.hasOfferCatalog instead.

This test fails when:
- any Offer has priceSpecification without a numeric Offer.price and priceCurrency
- a priceSpecification uses a non-standard unitText such as "per day, from"
- a unitCode is present and is not a UN/CEFACT day or week code (DAY, WEE)
- any JSON-LD node is a Product, or still uses the "offers" property
"""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRICE = re.compile(r"^\d+(?:\.\d+)?$")
UNIT_CODES = {"DAY", "WEE"}
# Free-text units Google does not document. Standard codes belong in unitCode.
BAD_UNIT_TEXT = re.compile(r"per |from|,| ", re.I)


class LDParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self._on = False
        self._buf = []
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self._on = True
            self._buf = []

    def handle_endtag(self, tag):
        if tag == "script" and self._on:
            self._on = False
            self.blocks.append("".join(self._buf))

    def handle_data(self, data):
        if self._on:
            self._buf.append(data)


def pages():
    for path in sorted(ROOT.rglob("*")):
        if ".git" in path.parts or path.suffix not in {".html", ".scheduled"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "ld+json" not in text:
            continue
        parser = LDParser()
        parser.feed(text)
        for index, block in enumerate(parser.blocks):
            try:
                data = json.loads(block)
            except json.JSONDecodeError as exc:
                yield path, index, exc
                continue
            yield path, index, data


def types(node):
    value = node.get("@type")
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        return [value]
    return []


def as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def valid_price(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value >= 0
    if isinstance(value, str) and PRICE.fullmatch(value):
        return True
    return False


def price_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and PRICE.fullmatch(value):
        return float(value)
    return None


def walk(node, visit):
    if isinstance(node, dict):
        visit(node)
        for value in node.values():
            walk(value, visit)
    elif isinstance(node, list):
        for value in node:
            walk(value, visit)


def main():
    failures = []
    product_items = []
    offer_count = 0

    for path, index, data in pages():
        rel = path.relative_to(ROOT).as_posix()
        if isinstance(data, Exception):
            failures.append(f"{rel} block {index}: JSON-LD did not parse ({data})")
            continue

        def visit(node, rel=rel, index=index):
            nonlocal offer_count
            kind = types(node)
            if "Product" in kind:
                product_items.append(f"{rel} block {index}: @type Product")
            if "offers" in node:
                product_items.append(
                    f"{rel} block {index}: {kind or ['(no type)']} still has offers"
                )
            if "Offer" not in kind:
                return
            offer_count += 1
            specs = as_list(node.get("priceSpecification"))
            if not specs:
                return
            where = f"{rel} block {index} Offer {node.get('name') or ''}".rstrip()
            if not valid_price(node.get("price")) or not node.get("priceCurrency"):
                failures.append(
                    f"{where}: priceSpecification without a valid Offer price and priceCurrency"
                )
            spec_prices = []
            for spec in specs:
                if not isinstance(spec, dict):
                    failures.append(f"{where}: priceSpecification entry is not an object")
                    continue
                if not valid_price(spec.get("price")) or not spec.get("priceCurrency"):
                    failures.append(f"{where}: priceSpecification missing price or priceCurrency")
                number = price_number(spec.get("price"))
                if number is not None:
                    spec_prices.append(number)
                unit_text = spec.get("unitText")
                if isinstance(unit_text, str) and (
                    BAD_UNIT_TEXT.search(unit_text) or unit_text not in UNIT_CODES
                ):
                    failures.append(
                        f"{where}: non-standard unitText {unit_text!r}"
                    )
                unit_code = spec.get("unitCode")
                if unit_code is not None and unit_code not in UNIT_CODES:
                    failures.append(
                        f"{where}: unitCode {unit_code!r} is not DAY or WEE"
                    )
            offer_price = price_number(node.get("price"))
            if spec_prices and offer_price is not None and offer_price != min(spec_prices):
                failures.append(
                    f"{where}: Offer.price {offer_price} is not the lowest listed rate {min(spec_prices)}"
                )

        walk(data, visit)

    print(f"checked {offer_count} Offer node(s)")
    if product_items:
        print(f"product snippet candidates: {len(product_items)}")
        for item in product_items:
            print(f"  PRODUCT {item}")
            failures.append(item)
    else:
        print("product snippet candidates: 0")

    if failures:
        print(f"{len(failures)} JSON-LD offer check(s) failed:")
        for failure in failures:
            print(f"  FAIL {failure}")
        return 1
    print("JSON-LD offer checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
