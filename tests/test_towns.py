# Copyright (c) 2026 nm_health contributors
"""Reading the town off the end of an address, and writing one town one way. The addresses are made up."""

import pytest

from nm_health.agencies import towns

ZIP = "15010"
SPRINGFIELD = [
    "12 MAIN ST SPRINGFIELD, PA 15010",
    "9 OAK AVE SPRINGFIELD, PA 15010",
    "400 STATE RTE 8 SPRINGFIELD, PA 15010",
    "77 ELM DR STE 4 SPRINGFIELD, PA 15010",
]


def split(address: str, *others: str, zip_code: str = ZIP) -> tuple[str, str]:
    """The street and town of one address, read beside the others of its zip."""
    return towns.Reader((each, zip_code) for each in (address, *others)).split(address, zip_code)


@pytest.mark.parametrize(
    ("address", "street", "town"),
    [
        pytest.param("5 HILL RD SPRINGFIELD, PA 15010", "5 HILL RD", "Springfield", id="after_street_word"),
        pytest.param("HWY 80 EAST SPRINGFIELD, PA 15010", "HWY 80 EAST", "Springfield", id="direction_after_number"),
        pytest.param("8800 SW 72 ST SPRINGFIELD, PA 15010", "8800 SW 72 ST", "Springfield", id="numbered_street"),
        pytest.param("CITY PARK SPRINGFIELD, PA 15010", "CITY PARK", "Springfield", id="no_street_at_all"),
        pytest.param("5 HILL RD Springfield", "5 HILL RD", "Springfield", id="no_state_or_zip"),
    ],
)
def test_town_read_beside_others(address: str, street: str, town: str) -> None:
    """The town is what follows the ends of the streets, though one address alone may not show it."""
    assert split(address, *SPRINGFIELD) == (street, town)


@pytest.mark.parametrize(
    ("ending", "town"),
    [
        pytest.param("BIG BEAVER", "Big Beaver", id="two_words"),
        pytest.param("ST MARYS", "St Marys", id="saint_is_no_street"),
        pytest.param("EAST MONTPELIER", "East Montpelier", id="direction_in_name"),
        pytest.param("NEW KENSINGTON HEIGHTS", "New Kensington Heights", id="three_words"),
    ],
)
def test_longer_town_kept_whole(ending: str, town: str) -> None:
    """A town of several words isn't cut to its last."""
    addresses = [f"1 OAK AVE {ending}", f"2 HILL RD {ending}", f"3 ELM DR {ending}", f"4 MAIN ST {ending}"]
    assert {split(address, *addresses)[1] for address in addresses} == {town}


@pytest.mark.parametrize(
    "address", ["1 BROADWAY PLAIN CITY", "Mobile vendor", "", "12 MAIN ST [email removed]", "SPRINGFIELD"]
)
def test_doubtful_address_kept_whole(address: str) -> None:
    """With nothing to show where the street stops, the address stays as it is and no town is made up."""
    assert split(address) == (address, "")


@pytest.mark.parametrize(
    ("given", "written"),
    [
        ("ST LOUIS, MO", "St Louis"),
        ("Corolla,Nc", "Corolla"),
        ("Albion, New York", "Albion"),
        ("Port Washington", "Port Washington"),
        ("WASHINGTON, DC", "Washington"),
        ("Santa Fe", "Santa Fe"),
        ("MCKINNEY", "McKinney"),
        ("KING'S MOUNTAIN", "King's Mountain"),
        ("Fayetteville,", "Fayetteville"),
        ("Winst0N Salem", ""),
        ("0", ""),
        ("", ""),
    ],
)
def test_town_tidied(given: str, written: str) -> None:
    """The state goes, capitals are set right, and a slip with a digit in it is no town."""
    assert towns.tidy(given) == written


@pytest.mark.parametrize(
    "same",
    [("St. Louis", "ST LOUIS", "Saint Louis"), ("N. Charleston", "North Charleston"), ("Ft Smith", "Fort Smith")],
)
def test_one_key_per_town(same: tuple[str, ...]) -> None:
    """Every way of writing a town has one key."""
    assert len({towns.key(name) for name in same}) == 1


def test_different_towns_keep_their_keys() -> None:
    """A short word that ends a name isn't spelled out, and other towns stay apart."""
    assert towns.key("Avenue S") == "avenue-s"
    assert len({towns.key(name) for name in ("Portland", "South Portland", "Port Land")}) == len(("a", "b", "c"))


def test_commonest_writing_wins() -> None:
    """A town is shown as most of its places write it."""
    assert towns.one_writing(["St Louis", "St. Louis", "St. Louis", ""]) == {"saint-louis": "St. Louis"}
