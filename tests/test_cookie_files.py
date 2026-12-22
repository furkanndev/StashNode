"""Uploaded cookies.txt files: checked, cut down to one site, written safely."""

import os
from pathlib import Path

import pytest

from app.cookie_files import CookieFileError, clean_cookie_text, cookie_state, delete_cookie, save_cookie
from app.downloader import find_cookie_file

NOW = 1_800_000_000.0
LATER = 1_900_000_000
PAST = 1_700_000_000


def line(domain: str, name: str, value: str = "v", expires: int = LATER) -> str:
    return "\t".join([domain, "TRUE", "/", "TRUE", str(expires), name, value])


HEADER = "# Netscape HTTP Cookie File\n"
GOOD = HEADER + line(".instagram.com", "sessionid", "gizli-deger") + "\n" + line(".instagram.com", "csrftoken") + "\n"
ONLY_OTHER_SITES = HEADER + line(".bank.com", "sessionid") + "\n"
NO_SESSIONID = HEADER + line(".instagram.com", "csrftoken") + "\n"
EXPIRED = HEADER + line(".instagram.com", "sessionid", expires=PAST) + "\n"


def names(text: str) -> list[tuple[str, str]]:
    rows = [r.removeprefix("#HttpOnly_").split("\t") for r in text.splitlines() if "\t" in r]
    return [(r[0], r[5]) for r in rows]


def test_only_the_sites_own_lines_are_kept() -> None:
    text = "\n".join([
        HEADER.strip(), line(".bank.com", "sessionid", "banka"), line("notinstagram.com", "sessionid"),
        line(".instagram.com.evil.com", "sessionid"), line(".instagram.com", "sessionid"),
        line(".www.instagram.com", "mid"), line("i.instagram.com", "x"),
    ])
    cleaned = clean_cookie_text("instagram", text, NOW)
    assert names(cleaned) == [(".instagram.com", "sessionid"), (".www.instagram.com", "mid"), ("i.instagram.com", "x")]
    assert "banka" not in cleaned and cleaned.startswith("# Netscape HTTP Cookie File\n")


def test_x_keeps_both_of_its_domains() -> None:
    text = line(".twitter.com", "ct0") + "\n" + line(".x.com", "auth_token")
    assert names(clean_cookie_text("x", text, NOW)) == [(".twitter.com", "ct0"), (".x.com", "auth_token")]


def test_bom_crlf_and_httponly_lines() -> None:
    text = "\ufeff" + (HEADER + "#HttpOnly_" + line(".instagram.com", "sessionid") + "\n# not\n\n").replace("\n", "\r\n")
    cleaned = clean_cookie_text("instagram", text, NOW)
    assert "\r" not in cleaned and "\ufeff" not in cleaned
    assert "#HttpOnly_.instagram.com\t" in cleaned


def test_a_session_cookie_without_expiry_is_accepted() -> None:
    assert clean_cookie_text("instagram", line(".instagram.com", "sessionid", expires=0), NOW)


def test_facebook_needs_both_login_cookies() -> None:
    with pytest.raises(CookieFileError):
        clean_cookie_text("facebook", line(".facebook.com", "c_user"), NOW)
    assert clean_cookie_text("facebook", line(".facebook.com", "c_user") + "\n" + line(".facebook.com", "xs"), NOW)


@pytest.mark.parametrize("text", ["", "merhaba", ONLY_OTHER_SITES, NO_SESSIONID, EXPIRED,
                                  line(".instagram.com", "sessionid", value="")])
def test_bad_files_are_refused_and_keep_the_old_one(tmp_path: Path, text: str) -> None:
    save_cookie("instagram", GOOD, tmp_path, NOW)
    before = (tmp_path / "instagram.txt").read_bytes()
    with pytest.raises(CookieFileError):
        save_cookie("instagram", text, tmp_path, NOW)
    assert [f.name for f in tmp_path.iterdir()] == ["instagram.txt"]
    assert (tmp_path / "instagram.txt").read_bytes() == before


def test_saved_file_is_found_by_the_downloader(tmp_path: Path) -> None:
    folder = tmp_path / "watch"  # not there yet
    save_cookie("x", line(".x.com", "auth_token"), folder, NOW)
    assert find_cookie_file("x", folder) == folder / "x.txt"
    assert [f.name for f in folder.iterdir()] == ["x.txt"]


def test_a_failed_write_leaves_the_old_file_and_no_leftover(tmp_path: Path, monkeypatch) -> None:
    save_cookie("instagram", GOOD, tmp_path, NOW)
    monkeypatch.setattr("app.cookie_files.os.replace", lambda *_: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        save_cookie("instagram", GOOD, tmp_path, NOW)
    assert [f.name for f in tmp_path.iterdir()] == ["instagram.txt"]


def test_error_does_not_quote_the_file() -> None:
    with pytest.raises(CookieFileError) as caught:
        clean_cookie_text("instagram", line(".instagram.com", "sessionid", "gizli-deger", PAST), NOW)
    assert "gizli-deger" not in str(caught.value) and "süresi" in str(caught.value)


def test_state_missing_ok_expired_invalid(tmp_path: Path) -> None:
    assert cookie_state("instagram", tmp_path, NOW) == {"state": "missing", "expires_at": None}
    save_cookie("instagram", GOOD, tmp_path, NOW)
    assert cookie_state("instagram", tmp_path, NOW) == {"state": "ok", "expires_at": "2030-03-17T17:46:40+00:00"}
    assert cookie_state("instagram", tmp_path, LATER + 1)["state"] == "expired"
    (tmp_path / "instagram.txt").write_text("bozuk", encoding="utf-8")
    assert cookie_state("instagram", tmp_path, NOW) == {"state": "invalid", "expires_at": None}
    (tmp_path / "instagram.txt").write_bytes(b"\xff\xfe\x00bozuk")
    assert cookie_state("instagram", tmp_path, NOW)["state"] == "invalid"
    (tmp_path / "x_cookies.txt").write_text(line(".x.com", "auth_token", expires=0), encoding="utf-8")
    assert cookie_state("x", tmp_path, NOW) == {"state": "ok", "expires_at": None}


def test_facebook_expiry_is_the_earlier_of_the_two(tmp_path: Path) -> None:
    save_cookie("facebook", line(".facebook.com", "c_user") + "\n" + line(".facebook.com", "xs", expires=LATER - 86400), tmp_path, NOW)
    assert cookie_state("facebook", tmp_path, NOW)["expires_at"] == "2030-03-16T17:46:40+00:00"


def test_delete_removes_every_candidate_name(tmp_path: Path) -> None:
    for name in ("x.txt", "twitter_cookies.txt", "instagram.txt"):
        (tmp_path / name).write_text("a", encoding="utf-8")
    assert delete_cookie("x", tmp_path) is True
    assert [f.name for f in tmp_path.iterdir()] == ["instagram.txt"]
    assert delete_cookie("x", tmp_path) is False


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_file_is_private(tmp_path: Path) -> None:
    save_cookie("instagram", GOOD, tmp_path, NOW)
    assert (tmp_path / "instagram.txt").stat().st_mode & 0o777 == 0o600


def test_stored_lines_load_cleanly_in_the_strict_readers(tmp_path: Path, capfd) -> None:
    """Exporters differ; a line a reader rejects is quoted, cookie and all, in its error."""
    import http.cookiejar

    from yt_dlp.cookies import YoutubeDLCookieJar

    def odd(domain: str, sub: str, expires: str, name: str) -> str:
        return "\t".join([domain, sub, "/", "true", expires, name, "gizli-deger"])

    text = "\n".join([
        odd("www.youtube.com", "TRUE", "1900000000", "PREF"), odd(".youtube.com", "FALSE", "1900000000.75", "SID"),
        odd(".youtube.com", "TRUE", "-1", "YSC"), odd(".youtube.com", "TRUE", "1900000000000", "LOGIN_INFO"),
        odd(".youtube.com", "TRUE", "nan", "BAD1"), odd(".youtube.com", "TRUE", "1e300", "BAD2"),
    ])
    save_cookie("youtube", text, tmp_path, NOW)
    file = tmp_path / "youtube.txt"
    assert cookie_state("youtube", tmp_path, NOW) == {"state": "ok", "expires_at": "2030-03-17T17:46:40+00:00"}
    for jar in (YoutubeDLCookieJar(str(file)), http.cookiejar.MozillaCookieJar(str(file))):
        jar.load(ignore_discard=True, ignore_expires=True)
        assert {c.name for c in jar} == {"PREF", "SID", "YSC", "LOGIN_INFO"}
    assert "gizli-deger" not in "".join(capfd.readouterr())


# A download works on its own copy of the cookie file


def test_working_copy_is_clean_and_separate(tmp_path: Path) -> None:
    from app.cookie_files import WorkingCopy

    original = tmp_path / "x.txt"
    original.write_text("\t".join(["www.x.com", "TRUE", "/", "TRUE", "-1", "auth_token", "v"]) + "\nbozuk satır\n", encoding="utf-8")
    before = original.read_bytes()
    copy = WorkingCopy("x", original, tmp_path / "job" / "cookies.txt")
    assert copy.path.read_text(encoding="utf-8").splitlines()[1:] == ["\t".join(["www.x.com", "FALSE", "/", "TRUE", "0", "auth_token", "v"])]
    copy.give_back()  # nothing changed: the original is not touched
    assert original.read_bytes() == before


def _refreshed(tmp_path: Path):
    from app.cookie_files import WorkingCopy

    save_cookie("x", line(".x.com", "auth_token", "eski"), tmp_path, NOW)
    copy = WorkingCopy("x", tmp_path / "x.txt", tmp_path / "job" / "cookies.txt")
    copy.path.write_text(line(".x.com", "auth_token", "yenilenen") + "\n" + line(".tracker.com", "id") + "\n", encoding="utf-8")
    return copy


def test_refreshed_cookies_are_given_back_without_other_sites(tmp_path: Path) -> None:
    _refreshed(tmp_path).give_back()
    text = (tmp_path / "x.txt").read_text(encoding="utf-8")
    assert "yenilenen" in text and "tracker" not in text


def test_a_download_cannot_undo_an_upload_or_a_deletion(tmp_path: Path) -> None:
    copy = _refreshed(tmp_path)
    save_cookie("x", line(".x.com", "auth_token", "yeni-yuklenen"), tmp_path, NOW)
    copy.give_back()
    assert "yeni-yuklenen" in (tmp_path / "x.txt").read_text(encoding="utf-8")

    copy = _refreshed(tmp_path)
    delete_cookie("x", tmp_path)
    copy.give_back()
    assert find_cookie_file("x", tmp_path) is None


def test_a_read_only_cookie_folder_does_not_fail_the_download(tmp_path: Path, monkeypatch) -> None:
    copy = _refreshed(tmp_path)
    monkeypatch.setattr("app.cookie_files.os.replace", lambda *_: (_ for _ in ()).throw(PermissionError("ro")))
    copy.give_back()
    assert "eski" in (tmp_path / "x.txt").read_text(encoding="utf-8")


def test_a_logged_out_copy_does_not_replace_the_login(tmp_path: Path) -> None:
    copy = _refreshed(tmp_path)
    copy.path.write_text(line(".x.com", "guest_id") + "\n", encoding="utf-8")
    copy.give_back()
    assert "eski" in (tmp_path / "x.txt").read_text(encoding="utf-8")
