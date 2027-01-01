"""Offline tests of reading AWS's price list."""

import json
from collections.abc import Sequence

import pytest
from fakes import DEV1
from lib.common import InfraError
from lib.prices import describe_copy_price, describe_price


def product(usage: str, dollars: str) -> str:
    price = {"pricePerUnit": {"USD": dollars}}
    terms = {"OnDemand": {"a": {"priceDimensions": {"b": price}}}}
    return json.dumps({"product": {"attributes": {"usagetype": usage}}, "terms": terms})


def prices(*disks: str) -> str:
    def answer(arguments: Sequence[str]) -> str:
        is_disk = "volumeApiName" in arguments[-1]
        server = [product("EUN1-BoxUsage:t4g.large", "0.0700000000")]
        return json.dumps({"PriceList": disks if is_disk else server})

    return describe_price(answer, DEV1)


def test_the_price_names_the_hour_and_the_month() -> None:
    double = product("EUN1-EBS:VolumeUsage.MULTI_AZ_1.gp3", "0.2")
    text = prices(double, product("EUN1-EBS:VolumeUsage.gp3", "0.1"))
    assert "$0.07 an hour" in text
    assert "$8.00 a month" in text
    assert "$59 a month" in text


def test_an_unclear_price_is_an_error() -> None:
    with pytest.raises(InfraError, match="one clear price"):
        prices()


def test_the_price_of_copies_comes_with_examples() -> None:
    copies = product("EUN1-EBS:SnapshotUsage", "0.0475")
    other = product("EUN1-EBS:SnapshotArchiveStorage", "0.0119")
    text = describe_copy_price(
        lambda _arguments: json.dumps({"PriceList": [other, copies]}), DEV1
    )
    assert "$0.0475 a month for each GB" in text
    assert "40 GB together cost $1.90 a month, and 100 GB $4.75" in text
