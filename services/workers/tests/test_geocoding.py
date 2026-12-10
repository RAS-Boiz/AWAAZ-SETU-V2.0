import pytest

from workers.geocoding import BengaluruGeocoder


@pytest.mark.parametrize(
    "place",
    ["Indiranagar, Bengaluru", "near Indira Nagar, Bangalore.", "ಇಂದಿರಾನಗರ, ಬೆಂಗಳೂರು"],
)
async def test_recognizes_bengaluru_area_aliases(place: str) -> None:
    result = await BengaluruGeocoder().geocode(place)
    assert result is not None
    assert (result.lat, result.lng) == (12.978, 77.639)


@pytest.mark.parametrize(
    "place",
    ["Bengaluru", "Indiranagar, Lucknow", "somewhere near a park", "Bellandur near Whitefield"],
)
async def test_unknown_or_ambiguous_place_remains_unlocated(place: str) -> None:
    assert await BengaluruGeocoder().geocode(place) is None


@pytest.mark.parametrize(
    ("place", "lat", "lng"),
    [
        ("Idnria Nagar, Benaglore", 12.978, 77.639),
        ("பெங்களூரு பெல்லந்தூரில்", 12.927, 77.679),
        ("எச் எஸ் ஆர் லேஅவுட், பெங்களூர்", 12.914, 77.665),
        ("Near Majestic bus stand, Bengaluru", 12.978, 77.573),
        ("Marathali, Bangalore", 12.956, 77.701),
        ("Near the lake in Bellandur, Bengaluru", 12.927, 77.679),
        ("Bengaluru, Belandur.", 12.927, 77.679),
        ("Belandur, Bengaluru.", 12.927, 77.679),
        ("Belandur bus stop, Bangalore.", 12.927, 77.679),
        ("Indiranagar Stop Bengaluru.", 12.978, 77.639),
        ("Area is Belandur, Bengaluru.", 12.927, 77.679),
        ("My location is near Belandur, Bangalore.", 12.927, 77.679),
    ],
)
async def test_recognizes_spoken_place_variants(place: str, lat: float, lng: float) -> None:
    result = await BengaluruGeocoder().geocode(place)
    assert result is not None
    assert (result.lat, result.lng) == (lat, lng)
