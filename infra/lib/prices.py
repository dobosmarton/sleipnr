"""What a server costs, from AWS's own price list."""

import json
from typing import Final

from pydantic import BaseModel, Field

from lib.aws import RunAws
from lib.common import InfraError, parse
from lib.server_config import Server

# AWS has this list in a few regions only. It covers all regions.
PRICE_LIST_REGION: Final = "us-east-1"
HOURS_PER_MONTH: Final = 730
# For an example of what copies of a disk cost.
EXAMPLE_GB: Final = 20


class Price(BaseModel):
    dollars: float = Field(alias="USD")


class Dimension(BaseModel):
    price: Price = Field(alias="pricePerUnit")


class Term(BaseModel):
    dimensions: dict[str, Dimension] = Field(alias="priceDimensions")


class Terms(BaseModel):
    on_demand: dict[str, Term] = Field(alias="OnDemand")


class Attributes(BaseModel):
    usage: str = Field(alias="usagetype")


class Details(BaseModel):
    attributes: Attributes


class Product(BaseModel):
    details: Details = Field(alias="product")
    terms: Terms


class PriceList(BaseModel):
    products: list[str] = Field(alias="PriceList")


def _price(aws: RunAws, usage: str, filters: dict[str, str]) -> float:
    """AWS puts a short region code before the usage, such as EUN1-BoxUsage:t4g.large."""
    rows = [
        {"Type": "TERM_MATCH", "Field": name, "Value": value}
        for name, value in filters.items()
    ]
    asked = ["pricing", "get-products", "--service-code", "AmazonEC2"]
    found = parse(PriceList, aws([*asked, "--filters", json.dumps(rows)])).products
    prices = {
        dimension.price.dollars
        for product in (parse(Product, text) for text in found)
        if product.details.attributes.usage.split("-", 1)[-1] == usage
        for term in product.terms.on_demand.values()
        for dimension in term.dimensions.values()
    }
    if len(prices) != 1:
        raise InfraError(f"AWS did not give one clear price for {usage}.")
    return prices.pop()


def describe_price(aws: RunAws, server: Server) -> str:
    hour = _price(
        aws,
        f"BoxUsage:{server.instance_type}",
        {
            "instanceType": server.instance_type,
            "regionCode": server.region,
            "operatingSystem": "Linux",
            "tenancy": "Shared",
            "preInstalledSw": "NA",
            "capacitystatus": "Used",
        },
    )
    gib_month = _price(
        aws,
        "EBS:VolumeUsage.gp3",
        {"volumeApiName": "gp3", "regionCode": server.region},
    )
    disk = gib_month * server.disk_gib
    return (
        f"about ${hour:.2f} an hour while it runs, and ${disk:.2f} a month for its "
        f"disk. If it never paused, that would be ${hour * HOURS_PER_MONTH + disk:.0f} "
        "a month. VAT and about half a cent an hour for its internet address come on top."
    )


def describe_copy_price(aws: RunAws, server: Server) -> str:
    gb_month = _price(
        aws,
        "EBS:SnapshotUsage",
        {"productFamily": "Storage Snapshot", "regionCode": server.region},
    )
    return (
        f"AWS charges ${gb_month:.4f} a month for each GB. The first copy takes the space "
        "that is in use, and each later one only what changed. If that is "
        f"{EXAMPLE_GB} GB together, it costs ${EXAMPLE_GB * gb_month:.2f} a month, "
        "before VAT."
    )
