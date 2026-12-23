"""Compare product registrations on a host before releasing any gateway."""
import argparse
from .deploy import checkout_home, validate
from .product import read, read_plan, require


def verify_fleet(pairs):
    products, occupied = set(), set()
    for plan, site in pairs:
        validate(site, plan)
        require(plan["product"] not in products, "Duplicate product")
        products.add(plan["product"])
        # The owner can span products. Bot accounts and channels cannot.
        resources = set(site["bots"].values()) | set(site["channels"].values())
        require(not resources & occupied, "A bot or channel ID belongs to two products")
        occupied |= resources
    return len(products)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifests", nargs="+")
    plans = [read_plan(p) for p in parser.parse_args().manifests]
    count = verify_fleet((p, read(checkout_home(p) / "site.json")) for p in plans)
    print(f"Checked {count} product registrations")
