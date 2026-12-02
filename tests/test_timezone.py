from zoneinfo import ZoneInfo

from saw.config import Settings, device_timezone


def test_blank_or_unknown_timezone_is_this_devices(monkeypatch):
    monkeypatch.setattr("tzlocal.get_localzone_name", lambda: "Europe/London")
    assert device_timezone() == "Europe/London"
    assert Settings(timezone="").timezone == "Europe/London"
    assert Settings(timezone="Mars/Olympus_Mons").timezone == "Europe/London"
    assert Settings(timezone="Australia/Perth").timezone == "Australia/Perth"  # set on purpose: kept


def test_falls_back_to_utc(monkeypatch):
    def broken():
        raise RuntimeError("no idea")

    monkeypatch.setattr("tzlocal.get_localzone_name", broken)
    assert device_timezone() == "UTC"
    ZoneInfo(Settings(timezone="").timezone)

def test_english_follows_the_device_region(monkeypatch):
    import saw.config as config

    for loc, english in (("en-AU", "Australian English"), ("en-GB", "British English"), ("en-US", "American English"),
                         ("de-DE", "British English"), ("", "British English")):
        monkeypatch.setattr(config, "device_locale", lambda loc=loc: loc)
        assert config.device_english() == english
        assert Settings(english="").english == english
    assert Settings(english="Irish English").english == "Irish English"  # set on purpose: kept
