# Profil Takibi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** StashNode'a X, Instagram ve TikTok profillerini düzenli kontrol edip yeni post/story için ntfy ve/veya Telegram bildirimi gönderen, indirmeden bağımsız bir "profil takibi" özelliği eklemek.

**Architecture:** Yeni `app/watch/` paketi: profil linki ayrıştırma, SQLite deposu (aynı veritabanı dosyası, yeni tablolar), gallery-dl ile dosya indirmeden içerik listeleme, yeni içerik kararı, bildirim kanalları ve bir asyncio döngüsü (`WatchService`). Döngü indirme kuyruğundan bağımsızdır; yalnızca gallery-dl'in global ayarları yüzünden indiricinin `_GALLERY_DL_LOCK` kilidini paylaşır. API bir `APIRouter` olarak `create_app` içine eklenir; web sayfasına yeni bir bölüm gelir.

**Tech Stack:** Python 3.13, FastAPI, sqlite3, asyncio, gallery-dl 1.32.21, `urllib.request` (yeni bağımlılık yok), pytest + FastAPI TestClient.

**Spec:** `docs/superpowers/specs/2026-12-21-profil-takibi-design.md`

## Global Constraints

- Yeni Python bağımlılığı eklenmez; HTTP istekleri `urllib.request` ile.
- Takip cookie'leri yalnızca `config/cookies/watch/` içinden okunur (`instagram.txt`, `x.txt`, `tiktok.txt`, mevcut `_COOKIE_CANDIDATES` adlarıyla). İndirme kodu bu klasörü hiç okumaz; takip `config/cookies/*.txt` dosyalarını hiç okumaz.
- Takipteki her gallery-dl çağrısı `app.downloader._GALLERY_DL_LOCK` alınarak yapılır ve çıkışta `gallery_dl.config.clear()` ile temizlenir.
- Dosya indirilmez; takip, indirme kuyruğuna iş eklemez; `jobs` tablosuna dokunulmaz.
- Profil başına kontrol başına en fazla **12** içerik okunur (`post-range` = `"1-12"`).
- Aralık: varsayılan **45** dk, en az **15** dk; her sonraki kontrol ±%10 rastgele. Kontroller arası **20–60 sn** rastgele bekleme. Açılışta mevcut akışlar en erken **120 sn** sonra kontrol edilir.
- Geri çekilme: `aralık × 2^(art arda hata)`, en fazla **6 saat**.
- Elle kontrol: aynı hesap için en fazla **2 dakikada bir**.
- Bir turda bir hesap+tür için **3'ten fazla** yeni içerik → tek özet bildirim.
- Hata bildirimi **3.** art arda hatada bir kez; giriş/cookie hatası platform başına tek uyarı.
- Bekleyen bildirim **24 saat** sonra bırakılır. Story kayıtları **7 gün** sonra silinir; post kayıtlarından hesap başına en yeni **200** tutulur.
- Bildirim metinleri Türkçe; web sayfasındaki her yeni metin `lang="tr"`/`lang="en"` çifti veya `TEXTS.tr`/`TEXTS.en` anahtarı.
- Yeni uç noktalar `API_KEY` doluysa anahtar ister.
- Tüm zamanlar UTC, ISO-8601 metin (`datetime.now(timezone.utc).isoformat(timespec="seconds")`); gallery-dl'in naive `date` değerleri UTC kabul edilip `tzinfo=timezone.utc` ile karşılaştırılır.
- Testler ağsız. Test dosyaları `tests/test_watch_*.py` (alt klasör yok; `tests/test_api.py` ile isim çakışmasın). Çalıştırma: `.venv/Scripts/python -m pytest`.

## Review Focus

1. Profil linki çeşitleri: büyük harf, nokta/alt çizgi içeren ad, `instagram.com/ayse/reels/`, `x.com/ayse/media`, `twitter.com/Ayse?s=20`, `m.tiktok.com/@ayse` → aynı profil, küçük harf ad. (Task 2'de test.)
2. gallery-dl'in `date` alanı naive datetime; eklenme zamanı aware. Karşılaştırma `TypeError` atmamalı. (Task 4'te test.)
3. Türkçe karakter, emoji ve çok uzun açıklama: ntfy JSON gövdesi UTF-8, Telegram fotoğraf açıklaması 1024 karakteri aşmamalı, açıklama 120 karakterde kesilmeli. (Task 5'te test.)
4. Sunucu yeniden başlarken bekleyen (`pending`) içerikler kaybolmamalı ve sonraki turda gönderilmeli. (Task 3'te test.)
5. Kontrol sürerken hesap silinirse sonucun yazılması çökmemeli, sessizce atlanmalı. (Task 3 ve Task 7'de test.)

---

### Task 1: Ayarlar, takip cookie klasörü, ortam değişkenleri

**Files:**
- Modify: `app/config.py`, `.gitignore`, `.env.example`, `docker-compose.yml`
- Test: `tests/test_watch_config.py`

**Interfaces:**
- Produces: `Settings` alanları `watch_enabled: bool = True`, `watch_interval_minutes: int = 45`, `ntfy_url: str | None = None`, `ntfy_topic: str | None = None`, `ntfy_token: str | None = None`, `telegram_bot_token: str | None = None`, `telegram_chat_id: str | None = None`; özellik `Settings.watch_cookies_dir -> Path` (= `cookies_dir / "watch"`).

- [ ] **Step 1: Failing tests**

```python
def test_watch_defaults(monkeypatch):
    for name in ("WATCH_ENABLED", "WATCH_INTERVAL_MINUTES", "NTFY_URL", "TELEGRAM_BOT_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    s = load_settings()
    assert s.watch_enabled is True and s.watch_interval_minutes == 45
    assert s.ntfy_url is None and s.telegram_bot_token is None
    assert s.watch_cookies_dir == s.cookies_dir / "watch"

def test_watch_interval_floor_and_disable(monkeypatch):
    monkeypatch.setenv("WATCH_INTERVAL_MINUTES", "5")
    monkeypatch.setenv("WATCH_ENABLED", "false")
    monkeypatch.setenv("NTFY_URL", " https://ntfy.sh/ ")
    s = load_settings()
    assert s.watch_interval_minutes == 15 and s.watch_enabled is False
    assert s.ntfy_url == "https://ntfy.sh"   # kırpılır, sondaki / atılır

def test_ensure_directories_creates_watch_cookie_dir(tmp_path):
    s = Settings(downloads_dir=tmp_path / "d", config_dir=tmp_path / "c", data_dir=tmp_path / "x")
    s.ensure_directories()
    assert (tmp_path / "c" / "cookies" / "watch").is_dir()
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_config.py -q` → FAIL (alanlar yok).
- [ ] **Step 3:** Alanları, `watch_cookies_dir` özelliğini ve `load_settings` okumasını ekle (`WATCH_ENABLED`, `WATCH_INTERVAL_MINUTES` en az 15, `NTFY_URL`, `NTFY_TOPIC`, `NTFY_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`; boş metin → `None`). `ensure_directories` listesine `watch_cookies_dir` ekle. `.gitignore`'a `config/cookies/watch/*.txt` ekle. `.env.example` ve `docker-compose.yml` `environment` listesine yedi değişkeni mevcut Türkçe yorum stiliyle ekle (`WATCH_ENABLED=true`, `WATCH_INTERVAL_MINUTES=45`, diğerleri boş).
- [ ] **Step 4:** Aynı komut → PASS; ardından `.venv/Scripts/python -m pytest -q` → hepsi PASS.
- [ ] **Step 5:** Commit: `git commit -m "Add profile watch settings and watch cookie folder" -- app/config.py .gitignore .env.example docker-compose.yml tests/test_watch_config.py`

---

### Task 2: Profil linki ayrıştırma ve akış tanımları

**Files:**
- Create: `app/watch/__init__.py` (boş), `app/watch/profiles.py`
- Test: `tests/test_watch_profiles.py`

**Interfaces:**
- Produces:
  - `Platform = Literal["instagram", "x", "tiktok"]`, `FeedKind = Literal["posts", "stories"]`
  - `@dataclass(frozen=True) class ProfileRef: platform: Platform; username: str`
  - `class ProfileURLError(ValueError)` — mesajı kullanıcıya gösterilir.
  - `parse_profile_url(raw: str) -> ProfileRef`
  - `feeds_for(platform: Platform) -> tuple[FeedKind, ...]` — instagram `("posts","stories")`, x `("posts",)`, tiktok `("posts","stories")`
  - `feed_requires_cookie(platform: Platform, feed: FeedKind) -> bool` — yalnız instagram/stories ve x/posts `True`
  - `profile_url(platform, username) -> str` — `https://www.instagram.com/{u}/`, `https://x.com/{u}`, `https://www.tiktok.com/@{u}`
  - `feed_source_url(platform, username, feed) -> str` — gallery-dl girdisi: `https://www.instagram.com/{u}/posts/`, `https://www.instagram.com/stories/{u}/`, `https://x.com/{u}/tweets`, `https://www.tiktok.com/@{u}/posts`, `https://www.tiktok.com/@{u}/stories`
  - `PLATFORM_LABEL = {"instagram": "Instagram", "x": "X", "tiktok": "TikTok"}`

- [ ] **Step 1: Failing tests** (parametrize)

```python
@pytest.mark.parametrize("raw,expected", [
    ("https://www.instagram.com/Ayse.K_1/", ("instagram", "ayse.k_1")),
    ("instagram.com/ayse/reels/", ("instagram", "ayse")),
    ("https://x.com/Mehmet/media", ("x", "mehmet")),
    ("https://twitter.com/mehmet?s=20", ("x", "mehmet")),
    ("https://m.tiktok.com/@zeynep", ("tiktok", "zeynep")),
    ("  https://www.tiktok.com/@zeynep?lang=tr ", ("tiktok", "zeynep")),
])
def test_parse_profile_url_variants(raw, expected): ...

@pytest.mark.parametrize("raw", [
    "https://www.instagram.com/p/C8abc/", "https://www.instagram.com/reel/C8abc/",
    "https://www.instagram.com/stories/ayse/123/", "https://x.com/mehmet/status/1",
    "https://www.tiktok.com/@zeynep/video/1", "https://x.com/home", "https://youtube.com/@a", "merhaba",
])
def test_parse_profile_url_rejects(raw):
    with pytest.raises(ProfileURLError):
        parse_profile_url(raw)

def test_feed_tables():
    assert feeds_for("x") == ("posts",)
    assert feed_requires_cookie("instagram", "stories") and not feed_requires_cookie("instagram", "posts")
    assert feed_source_url("instagram", "ayse", "stories") == "https://www.instagram.com/stories/ayse/"
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_profiles.py -q` → FAIL.
- [ ] **Step 3:** `app/watch/profiles.py` yaz. Reddedilecek ilk yol parçaları: Instagram `p, reel, reels, tv, stories, explore, accounts`; X `home, i, search, explore, settings, messages, notifications` ve ikinci parçası `status` olanlar; TikTok `@ad/video|photo/...`. Kullanıcı adı deseni `^[a-z0-9._]{1,30}$` (X için `^[a-z0-9_]{1,15}$`). Hata mesajı: `"Profil linki girin (ör. instagram.com/kullanici, x.com/kullanici, tiktok.com/@kullanici)."` Mevcut `url_utils._extract_first_url` ve `_strip_host_prefix` yeniden kullanılır.
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** Commit (`app/watch/__init__.py app/watch/profiles.py tests/test_watch_profiles.py`): `"Parse profile links for profile watch"`

---

### Task 3: Takip deposu (SQLite)

**Files:**
- Create: `app/watch/store.py`
- Test: `tests/test_watch_store.py`

**Interfaces:**
- Consumes: `ProfileRef`, `Platform`, `FeedKind`, `feeds_for` (Task 2).
- Produces:
  - `ItemState = Literal["silent", "pending", "notified", "dropped", "logged"]` — `silent`: taban çizgisi/eski içerik; `logged`: kanal yokken bulundu.
  - `@dataclass(frozen=True) class Profile: id, platform, username, added_at: str, paused: bool`
  - `@dataclass(frozen=True) class Feed: id, profile_id, platform, username, kind: FeedKind, baseline_done: bool, last_checked_at, last_success_at, next_check_at: str, failures: int, last_error: str | None, last_error_auth: bool, needs_login: bool, error_notified: bool, profile_added_at: str`
  - `@dataclass(frozen=True) class Item: id, profile_id, key, kind: FeedKind, url, caption, thumbnail, item_date: str | None, first_seen_at: str, state: ItemState, notified_at: str | None`
  - `@dataclass(frozen=True) class NewItem: key, kind, url, caption, thumbnail, item_date: str | None`
  - `class DuplicateProfileError(Exception)`
  - `class WatchStore(db_path: Path)` — kendi `sqlite3` bağlantısı (`check_same_thread=False`, `RLock`, WAL), `close()`. Metotlar:
    - `add_profile(ref: ProfileRef, now: str) -> Profile` — `feeds_for` kadar `watch_feeds` satırı, `next_check_at=now`.
    - `get_profile(id) -> Profile | None`, `list_profiles() -> list[Profile]`, `delete_profile(id) -> bool` (akış ve içerikleri de siler), `set_paused(id, paused: bool) -> Profile | None`
    - `feeds_of(profile_id) -> list[Feed]`, `get_feed(id) -> Feed | None`
    - `due_feeds(now: str) -> list[Feed]` — duraklatılmamış hesap, `next_check_at <= now`, `next_check_at` sırasıyla.
    - `delay_feeds_until(at: str) -> None` — `next_check_at < at` olanları `at`'e çeker (açılış gecikmesi).
    - `reschedule_profile(profile_id, at: str) -> None` (elle kontrol)
    - `save_check(feed_id, *, now, next_check_at, failures, last_error, last_error_auth, needs_login, error_notified, baseline_done, success: bool) -> Feed | None` — tek UPDATE; `success` ise `last_success_at=now`. Akış yoksa `None`, hata atmaz.
    - `known_keys(profile_id, kind) -> set[str]`
    - `add_items(profile_id, items: list[NewItem], state: ItemState, now: str) -> list[Item]` — `(profile_id, key)` çakışmasında yok sayar; hesap yoksa `[]`.
    - `pending_items() -> list[Item]` (eskiden yeniye), `set_state(item_ids: list[int], state: ItemState, now: str | None) -> None` (`notified` ise `notified_at=now`)
    - `recent_items(profile_id, limit: int) -> list[Item]` (yeniden eskiye, `silent` dahil değil)
    - `prune(now: datetime) -> None` — `stories` için `first_seen_at` 7 günden eski olanlar; `posts` için hesap başına en yeni 200 dışındakiler silinir.
- Tablolar: `watched_profiles`, `watch_feeds`, `watch_items`; spec §6'daki alanlar + yukarıdaki dataclass alanları. `UNIQUE(platform, username)`, `UNIQUE(profile_id, kind)`, `UNIQUE(profile_id, key)`; `ON DELETE` yerine `delete_profile` içinde açık silme.

- [ ] **Step 1: Failing tests**

```python
def test_add_profile_creates_feeds_due_now(store):
    p = store.add_profile(ProfileRef("instagram", "ayse"), NOW)
    assert [f.kind for f in store.feeds_of(p.id)] == ["posts", "stories"]
    assert [f.kind for f in store.due_feeds(NOW)] == ["posts", "stories"]

def test_duplicate_profile_rejected(store):
    store.add_profile(ProfileRef("x", "mehmet"), NOW)
    with pytest.raises(DuplicateProfileError):
        store.add_profile(ProfileRef("x", "mehmet"), NOW)

def test_paused_profile_not_due(store): ...                      # set_paused(True) → due_feeds boş
def test_delay_feeds_until_only_moves_earlier(store): ...
def test_items_dedup_and_known_keys(store): ...                    # aynı key iki kez → bir kayıt
def test_pending_survives_reopen(tmp_path):                        # Review Focus 4
    s1 = WatchStore(tmp_path / "db.sqlite"); p = s1.add_profile(ProfileRef("tiktok", "z"), NOW)
    s1.add_items(p.id, [NewItem("posts:1", "posts", "u", None, None, None)], "pending", NOW); s1.close()
    s2 = WatchStore(tmp_path / "db.sqlite")
    assert [i.key for i in s2.pending_items()] == ["posts:1"]
def test_save_check_and_add_items_on_deleted_profile_are_noops(store):   # Review Focus 5
    p = store.add_profile(ProfileRef("tiktok", "z"), NOW); feed = store.feeds_of(p.id)[0]
    store.delete_profile(p.id)
    assert store.save_check(feed.id, now=NOW, next_check_at=NOW, failures=0, last_error=None,
        last_error_auth=False, needs_login=False, error_notified=False, baseline_done=True, success=True) is None
    assert store.add_items(p.id, [NewItem("posts:1", "posts", "u", None, None, None)], "pending", NOW) == []
def test_prune_stories_after_7_days_and_posts_keep_200(store): ...
def test_delete_profile_removes_items(store): ...
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_store.py -q` → FAIL.
- [ ] **Step 3:** `app/watch/store.py` yaz (mevcut `app/db.py` desenini izle).
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** Commit: `"Add SQLite store for profile watch"`

---

### Task 4: Yeni içerik kararı ve zamanlama hesabı

**Files:**
- Create: `app/watch/detect.py`
- Test: `tests/test_watch_detect.py`

**Interfaces:**
- Consumes: `FeedEntry` (bu task tanımlar; Task 6 üretir).
- Produces:
  - `@dataclass(frozen=True) class FeedEntry: key: str; kind: FeedKind; url: str; caption: str | None; thumbnail: str | None; date: datetime | None` (`date` aware UTC veya `None`)
  - `SUMMARY_THRESHOLD = 3`, `FETCH_LIMIT = 12`
  - `@dataclass(frozen=True) class Classified: new: list[FeedEntry]; silent: list[FeedEntry]`
  - `classify(entries: list[FeedEntry], known: set[str], *, baseline_done: bool, added_at: datetime) -> Classified` — baseline yoksa hepsi `silent`; `known` içindekiler hiçbir listeye girmez; `date < added_at` → `silent`; geri kalan `new`. Aynı `key` iki kez gelirse bir kez sayılır.
  - `as_utc(value: datetime) -> datetime` — naive → `replace(tzinfo=timezone.utc)`.
  - `next_check_at(now: datetime, interval_minutes: int, failures: int, rand: random.Random) -> datetime` — `failures == 0`: `interval × uniform(0.9, 1.1)`; aksi halde `min(interval × 2**failures, 360 dk)` (rastgelesiz).

- [ ] **Step 1: Failing tests**

```python
def test_no_baseline_everything_silent(): ...
def test_known_keys_ignored_and_new_detected(): ...
def test_pinned_old_post_is_silent():
    added = datetime(2026, 12, 22, tzinfo=timezone.utc)
    old = FeedEntry("posts:9", "posts", "u", None, None, datetime(2025, 1, 1, tzinfo=timezone.utc))
    assert classify([old], set(), baseline_done=True, added_at=added).silent == [old]
def test_naive_date_compared_as_utc():                      # Review Focus 2
    added = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
    e = FeedEntry("posts:1", "posts", "u", None, None, as_utc(datetime(2026, 12, 22, 11)))
    assert classify([e], set(), baseline_done=True, added_at=added).new == [e]
def test_entry_without_date_is_new_after_baseline(): ...
def test_duplicate_keys_counted_once(): ...
def test_next_check_jitter_bounds():
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)
    for seed in range(50):
        delta = next_check_at(now, 45, 0, random.Random(seed)) - now
        assert timedelta(minutes=40.5) <= delta <= timedelta(minutes=49.5)
def test_backoff_doubles_and_caps_at_6h():
    assert next_check_at(NOW, 45, 2, random.Random(0)) - NOW == timedelta(minutes=180)
    assert next_check_at(NOW, 45, 5, random.Random(0)) - NOW == timedelta(hours=6)
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_detect.py -q` → FAIL.
- [ ] **Step 3:** `app/watch/detect.py` yaz.
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** Commit: `"Decide new watch items and next check times"`

---

### Task 5: Bildirim kanalları ve mesaj metinleri

**Files:**
- Create: `app/watch/notify.py`
- Test: `tests/test_watch_notify.py`

**Interfaces:**
- Consumes: `Settings` (Task 1), `PLATFORM_LABEL`, `profile_url` (Task 2), `Item`, `Profile` (Task 3).
- Produces:
  - `@dataclass(frozen=True) class Notification: title: str; body: str; click_url: str | None; image_url: str | None = None`
  - `class NotifyError(Exception)`
  - `Opener = Callable[[urllib.request.Request, float], Any]` (varsayılan: `urllib.request.urlopen(req, timeout=…)`), zaman aşımı 15 sn.
  - `class NtfyChannel(url, topic, token, opener=None)`; `class TelegramChannel(bot_token, chat_id, opener=None)`; ikisinde `name: str` (`"ntfy"`, `"telegram"`) ve `send(n: Notification) -> None` (hata → `NotifyError`).
  - `build_channels(settings: Settings) -> list[Channel]` — ntfy için `ntfy_url` ve `ntfy_topic`, Telegram için token ve chat id dolu olmalı.
  - `deliver(channels: list[Channel], n: Notification) -> dict[str, str | None]` — kanal adı → `None` (başarılı) veya hata metni; hata loglanır, istisna atmaz.
  - Mesaj kurucuları: `item_notification(profile: Profile, item: Item) -> Notification`, `summary_notification(profile: Profile, kind: FeedKind, count: int) -> Notification`, `failing_notification(profile: Profile, reason: str) -> Notification`, `recovered_notification(profile: Profile) -> Notification`, `auth_notification(platform: Platform) -> Notification`, `auth_recovered_notification(platform: Platform) -> Notification`, `test_notification() -> Notification`.
- İstek biçimi:
  - ntfy: `POST {ntfy_url}` JSON `{"topic", "title", "message", "click", "attach"?}`, `Content-Type: application/json; charset=utf-8`, token varsa `Authorization: Bearer …`. (JSON gövde, HTTP başlıklarındaki Türkçe karakter sorununu önler.)
  - Telegram: resim varsa `POST https://api.telegram.org/bot{token}/sendPhoto` JSON `{"chat_id", "photo", "caption"}` (caption ≤ 1024); yoksa `sendMessage` `{"chat_id", "text"}`; `parse_mode` yok. Metin: `f"{title}\n{body}\n{click_url}"`.
  - Resimli gönderim hata verirse aynı bildirim resimsiz bir kez daha denenir (iki kanal için de).
- Metinler (aynen):
  - Başlık: `"@{u} · Instagram post"`, `"@{u} · Instagram story"`, `"@{u} · X"`, `"@{u} · TikTok"`, `"@{u} · TikTok story"`
  - Gövde: post → açıklamanın ilk 120 karakteri (fazlaysa sonuna `…`), açıklama yoksa `"Yeni post"`; story → `"Yeni story"`
  - Tıklama: içeriğin `url`'i, yoksa `profile_url`
  - Özet: başlık `"@{u} · {Platform}"`, gövde `"{n} yeni story"` / `"{n} yeni post"`, tıklama profil
  - Hata: `"@{u} ({Platform}) kontrol edilemiyor: {reason}"`; düzelme: `"@{u} ({Platform}) tekrar çalışıyor"`
  - Cookie: `"{Platform} cookie'si geçersiz olabilir: config/cookies/watch/{dosya}"` (`instagram.txt`/`x.txt`/`tiktok.txt`); düzelme: `"{Platform} cookie'si yeniden çalışıyor"`
  - Test: başlık `"StashNode"`, gövde `"StashNode test bildirimi"`

- [ ] **Step 1: Failing tests** (sahte `opener` isteği kaydeder)

```python
def test_ntfy_posts_json_utf8_with_token(): ...         # gövde json.loads ile "Çiçek 🌸" içerir, Authorization başlığı
def test_telegram_photo_caption_capped_1024(): ...       # Review Focus 3: 2000 karakter açıklama → caption ≤ 1024
def test_image_failure_retries_without_image(): ...      # ilk çağrı hata, ikincisi resimsiz
def test_deliver_reports_per_channel(): ...              # biri hata → {"ntfy": None, "telegram": "…"}
def test_build_channels_requires_all_fields(): ...
def test_item_notification_texts():
    n = item_notification(profile("instagram", "ayse"), item(kind="posts", caption="a" * 200))
    assert n.title == "@ayse · Instagram post" and n.body == "a" * 120 + "…"
    assert item_notification(profile("instagram", "ayse"), item(kind="stories")).body == "Yeni story"
def test_summary_and_error_texts(): ...
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_notify.py -q` → FAIL.
- [ ] **Step 3:** `app/watch/notify.py` yaz.
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** Commit: `"Add ntfy and Telegram notifications for profile watch"`

---

### Task 6: gallery-dl ile içerik listeleme

**Files:**
- Create: `app/watch/fetch.py`
- Modify: `app/downloader.py` (yalnızca giriş hatası belirteçlerini ortak fonksiyona çıkarmak)
- Test: `tests/test_watch_fetch.py`

**Interfaces:**
- Consumes: `feed_source_url`, `feed_requires_cookie` (Task 2), `FeedEntry`, `as_utc`, `FETCH_LIMIT` (Task 4), `find_cookie_file`, `_GALLERY_DL_LOCK`, `_invalidate_gdl_memory_cache_if_needed` (downloader).
- Produces:
  - `app/downloader.py`: `looks_like_auth_error(raw: str) -> bool` — `_friendly_download_error` içindeki belirteç listesi buraya taşınır, `_friendly_download_error` onu kullanır (davranış aynı kalır).
  - `class FeedFetchError(Exception)`: `auth: bool`, mesaj kısa sebep.
  - `Fetcher = Callable[[Platform, str, FeedKind, Path | None], list[FeedEntry]]`
  - `entries_from_kwdicts(platform: Platform, username: str, kind: FeedKind, kwdicts: list[dict]) -> list[FeedEntry]` — saf fonksiyon. Aynı post'un birden çok dosyası (karusel) tek `FeedEntry`. Anahtar: `f"{kind}:{id}"` (Instagram `post_id`/`media_id`, X `tweet_id`, TikTok `id`). Link: Instagram post `https://www.instagram.com/p/{post_shortcode}/`, story `https://www.instagram.com/stories/{username}/{media_id}/`; X `https://x.com/{username}/status/{tweet_id}`; TikTok `https://www.tiktok.com/@{username}/video/{id}`. Açıklama: `description` / `content` / `desc`. Önizleme: varsa `display_url` / `thumbnail` / `cover`, yoksa `None`. Tarih: `date` → `as_utc`. Kesin alan adları kurucunun kontrolüne açık; testler aşağıdaki örnek sözlüklerle sabitlenir.
  - `fetch_feed(platform, username, kind, cookie_file: Path | None, *, cache_path: Path) -> list[FeedEntry]` — gerçek uygulama. `_GALLERY_DL_LOCK` altında `gallery_dl.config` kurulur (`cache.file`, `output.mode=null`, `extractor.post-range="1-12"`, `cookies-update=False`, X için `text-tweets=True`, `retweets=False`, `replies=False`, cookie varsa `extractor.cookies`), `gallery_dl.job.Job` alt sınıfı `handle_url(url, kwdict)` ile kwdict toplar, dosya indirmez, `handle_queue` yok sayar; çıkışta `config.clear()`. Hata/log mesajları `downloader._ScopedLogCapture` ile toplanır; içerik yoksa ve hata mesajı varsa `FeedFetchError(auth=looks_like_auth_error(msg))`. Boş profil hata değildir.
  - `make_fetcher(cache_path: Path) -> Fetcher`

- [ ] **Step 1: Failing tests**

```python
def test_downloader_auth_wording_unchanged(): ...       # _friendly_download_error("Login required") eski metni verir
def test_looks_like_auth_error(): assert looks_like_auth_error("HTTP 429") and not looks_like_auth_error("user not found")
def test_instagram_carousel_collapses_to_one_entry():
    kw = [{"post_id": "1", "post_shortcode": "C8a", "description": "Merhaba", "date": datetime(2026, 12, 22, 9)},
          {"post_id": "1", "post_shortcode": "C8a", "description": "Merhaba", "date": datetime(2026, 12, 22, 9)}]
    [e] = entries_from_kwdicts("instagram", "ayse", "posts", kw)
    assert e.key == "posts:1" and e.url == "https://www.instagram.com/p/C8a/" and e.date.tzinfo is timezone.utc
def test_instagram_story_url(): ...
def test_x_tweet_url_and_text(): ...
def test_tiktok_entry(): ...
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_fetch.py tests/test_downloader.py -q` → yeni testler FAIL.
- [ ] **Step 3:** `looks_like_auth_error`'ı çıkar; `app/watch/fetch.py` yaz.
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5: Elle doğrulama (ağ gerekir).** Açık bir TikTok profiliyle:
  `.venv/Scripts/python -c "from pathlib import Path; from app.watch.fetch import fetch_feed; print(fetch_feed('tiktok','tiktok','posts',None,cache_path=Path('data/gdl-watch-test.sqlite3'))[:2])"`
  Beklenen: en fazla 12 `FeedEntry`, dolu `key` ve `url`; `downloads/` altında yeni dosya yok. Instagram postları için cookie'siz aynı deneme; giriş isterse `FeedFetchError(auth=True)` geldiğini not et (spec'te kurucuya bırakılan soru). Alan adları farklıysa `entries_from_kwdicts`'i ve testlerini düzelt. Deneme cache dosyasını sil.
- [ ] **Step 6:** Commit: `"List profile feeds with gallery-dl without downloading"`

---

### Task 7: WatchService (kontrol, teslim, hata, döngü)

**Files:**
- Create: `app/watch/service.py`
- Test: `tests/test_watch_service.py`

**Interfaces:**
- Consumes: Task 1–6'daki her şey.
- Produces:
  - `class WatchService(settings: Settings, store: WatchStore, fetcher: Fetcher, channels: list[Channel], *, clock: Callable[[], datetime] = utcnow, rand: random.Random | None = None, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep)`
  - `async start() -> None` — `settings.watch_enabled` değilse hiçbir şey yapmaz; `store.delay_feeds_until(now + 120 sn)`; döngü görevini başlatır. `async stop() -> None`.
  - `add_profile(raw_url: str) -> Profile` — `ProfileURLError`/`DuplicateProfileError` yukarı geçer; döngüyü uyandırır (`asyncio.Event`).
  - `request_check(profile_id: int) -> bool` — 2 dakika içinde ikinci istek `False`; aksi halde `store.reschedule_profile(id, now)` + uyandırma.
  - `async check_feed(feed: Feed) -> None` — bir akışın tam kontrolü (aşağıdaki kurallar).
  - `async deliver_pending() -> None`
  - `async run_due_once() -> None` — `due_feeds` sırayla `check_feed`, aralarda `sleep(rand.uniform(20, 60))`, sonra `deliver_pending()`; saatte bir `store.prune`.
  - `send_test() -> dict[str, str | None]`
  - `cookie_status() -> dict[str, bool]` (`instagram`, `x`, `tiktok`; `watch_cookies_dir` üzerinden)
  - `feed_status(feed: Feed, paused: bool) -> Literal["paused", "login_required", "error", "waiting", "ok"]`
- `check_feed` kuralları:
  1. Cookie zorunlu ve `watch_cookies_dir`'de yok → fetch yok; `needs_login=True`, `failures` değişmez, `next_check_at = now + interval`.
  2. Cookie zorunlu değil → önce `cookie_file=None` ile; `FeedFetchError(auth=True)` ve cookie varsa cookie ile bir kez daha; cookie yoksa `needs_login=True`, başarısızlık sayılmaz.
  3. Fetch `asyncio.to_thread` ile.
  4. Başarı: `classify(...)`; `silent` → `add_items(..., "silent")`; `new` → kanal varsa `"pending"`, yoksa `"logged"`; `baseline_done=True`, `failures=0`, `needs_login=False`. Önceden `error_notified` ise: `last_error_auth` değilse `recovered_notification`; auth ise ve aynı platformda `error_notified and last_error_auth` başka akış kalmadıysa `auth_recovered_notification`. Sonra `error_notified=False`.
  5. Hata (auth olmayan veya cookie ile denenmiş auth): `failures += 1`, `next_check_at(now, interval, failures)`; `failures >= 3` ve `error_notified` değilse: auth ise aynı platformda `error_notified and last_error_auth` başka akış yoksa `auth_notification`, auth değilse `failing_notification`; `error_notified=True` (gönderim başarısız olsa bile — tekrar etmesin).
  6. Sonuç `store.save_check(...)`; `None` dönerse (hesap silinmiş) kalan adımlar atlanır.
- `deliver_pending` kuralları: `first_seen_at` 24 saatten eski bekleyenler → `dropped`. Kalanlar `(profile_id, kind)` ile gruplanır; grup > 3 ise tek `summary_notification`, değilse içerik başına `item_notification`. En az bir kanal başarılıysa ilgili içerikler `notified`; hiçbiri başarılı değilse `pending` kalır.

- [ ] **Step 1: Failing tests** (geçici `WatchStore`, sahte fetcher sözlüğü `{(platform, user, kind, cookie_is_set): entries | FeedFetchError}`, kayıt tutan sahte kanal, sabit saat, `sleep` no-op)

```python
async def test_baseline_sends_nothing(): ...
async def test_new_post_notified_once(): ...                 # iki tur → bir bildirim
async def test_more_than_three_new_items_one_summary(): ...  # 5 story → "5 yeni story"
async def test_missing_required_cookie_skips_fetch_and_marks_login(): ...
async def test_optional_cookie_retry_on_auth(): ...          # cookie'siz auth hatası → cookie ile ikinci deneme
async def test_auth_without_cookie_sets_needs_login_not_failure(): ...
async def test_third_failure_notifies_once_then_recovers(): ...
async def test_auth_failures_one_alert_per_platform(): ...    # iki Instagram hesabı → tek cookie uyarısı
async def test_channel_failure_keeps_pending_then_delivers(): ...
async def test_pending_dropped_after_24h(): ...
async def test_no_channels_items_logged_not_pending(): ...
async def test_profile_deleted_during_check_is_ignored(): ...  # Review Focus 5: fetcher içinde delete_profile
async def test_request_check_rate_limited_2_minutes(): ...
async def test_start_delays_existing_feeds_120s(): ...
async def test_backoff_schedule_after_failures(): ...
```

  (Testler `asyncio.run(...)` ile sarılır; projede pytest-asyncio yok.)

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_service.py -q` → FAIL.
- [ ] **Step 3:** `app/watch/service.py` yaz. Döngü: `while True: await run_due_once(); await wait(wake_event, timeout=min(60, en yakın next_check_at'e kalan))`. Döngü içindeki her istisna loglanır, döngü sürer.
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** Commit: `"Add profile watch service"`

---

### Task 8: API uç noktaları ve uygulamaya bağlama

**Files:**
- Create: `app/watch/api.py`
- Modify: `app/main.py`
- Test: `tests/test_watch_api.py`

**Interfaces:**
- Consumes: `WatchService`, `WatchStore`, `make_fetcher`, `build_channels`, `_require_api_key`.
- Produces:
  - `build_router(require_api_key: Callable) -> APIRouter` — tüm rotalar `dependencies=[Depends(require_api_key)]`, `tags=["watch"]`; servis `request.app.state.watch`.
  - `create_app(settings=None, downloader=None, watch_fetcher: Fetcher | None = None, watch_channels: list | None = None)` — lifespan'de `WatchStore(settings.db_path)`, `WatchService(settings, store, watch_fetcher or make_fetcher(settings.gallery_dl_cache_path), build_channels(settings) if watch_channels is None else watch_channels)`, `await watch.start()` / `await watch.stop()`, `store.close()`.
  - Rotalar (spec §7):
    - `GET /watch` → `{"enabled": bool, "interval_minutes": int, "channels": ["ntfy", …], "cookies": {"instagram": bool, "x": bool, "tiktok": bool}, "profiles": [ProfileOut]}`
    - `ProfileOut = {"id", "platform", "username", "profile_url", "paused", "added_at", "feeds": [{"kind", "status", "last_checked_at", "last_success_at", "failures", "error"}], "last_item": {"kind", "url", "first_seen_at"} | None}`
    - `POST /watch/profiles {"url"}` → 201 `ProfileOut`; `ProfileURLError` → 400 (mesaj aynen); tekrar → 409 `"Bu hesap zaten takipte."`
    - `DELETE /watch/profiles/{id}` → `{"deleted": true}`; yoksa 404 `"Hesap bulunamadı."`
    - `POST /watch/profiles/{id}/{action}` (`pause|resume|check`) → `ProfileOut`; `check` 2 dk içinde → 429 `"Bu hesap en fazla 2 dakikada bir kontrol edilebilir."`
    - `GET /watch/profiles/{id}/items?limit=20` (1–100) → `[{"kind", "url", "caption", "item_date", "first_seen_at", "state"}]`
    - `POST /watch/test-notification` → `{"results": {"ntfy": null | "hata"}}` (kanal yoksa `{"results": {}}`)
  - `/health` cevabına `"watch": {"enabled", "profiles": int, "channels": [...]}`.

- [ ] **Step 1: Failing tests** (TestClient, sahte fetcher/kanal, `api_key` hem boş hem dolu)

```python
def test_watch_crud_flow(tmp_path): ...            # ekle → listede, duraklat → status "paused", sil → 404
def test_add_rejects_post_link_400(tmp_path): ...
def test_add_duplicate_409(tmp_path): ...
def test_check_rate_limit_429(tmp_path): ...
def test_items_endpoint_limits(tmp_path): ...
def test_test_notification_results(tmp_path): ...
def test_watch_requires_api_key(tmp_path): ...      # her rota anahtarsız 401
def test_health_includes_watch(tmp_path): ...
def test_existing_download_api_untouched(tmp_path): ...  # mevcut test_api.py ayrıca tamamen geçmeli
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_api.py -q` → FAIL.
- [ ] **Step 3:** `app/watch/api.py` yaz, `app/main.py`'ye bağla.
- [ ] **Step 4:** `.venv/Scripts/python -m pytest -q` → hepsi PASS.
- [ ] **Step 5:** Commit: `"Expose profile watch API"`

---

### Task 9: Web sayfası bölümü ve README

**Files:**
- Modify: `app/web/index.html`, `README.md`
- Test: `tests/test_watch_api.py` (sayfa metni kontrolü)

**Interfaces:**
- Consumes: Task 8 rotaları; sayfadaki mevcut `api()`, `t()`, `TEXTS`, `$()`.

- [ ] **Step 1: Failing test**

```python
def test_home_page_has_watch_section(tmp_path):
    html = client.get("/").text
    assert 'id="watch"' in html and 'id="watchform"' in html and "/watch" in html
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_api.py::test_home_page_has_watch_section -q` → FAIL.
- [ ] **Step 3:** `web` panelinde "Son indirmeler" bölümünün hemen altına `<section id="watch">`: başlık "Profil takibi" / "Profile watch"; `<form id="watchform">` (link girişi + Ekle); kanal satırı (`ntfy ✓/✗`, `Telegram ✓/✗`, "Test bildirimi gönder"); kanal yoksa README'ye yönlendiren uyarı; `WATCH_ENABLED=false` ise "kapalı" notu; hesap listesi (spec §1 taslağı: ad · platform, akış durumları, son kontrol, son bulunan, Şimdi kontrol et / Duraklat / Devam et / Sil, "son bulunanlar" açılır listesi). Durum metinleri `TEXTS`'e (`paused`, `login_required`, `error`, `waiting`, `ok` için tr/en). `loadWatch()` sayfa açılışında ve her işlemden sonra çağrılır; otomatik yenileme 60 sn. Mevcut stil sınıfları (`plain`, `muted`, `ok`, `bad`) kullanılır.
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** README'ye "Profile watch" bölümü (İngilizce): ne yaptığı (yalnızca bildirim), ntfy kurulumu (`NTFY_URL`, `NTFY_TOPIC`, tahmin edilmesi zor konu, isteğe bağlı `NTFY_TOKEN`), Telegram kurulumu (BotFather, `TELEGRAM_BOT_TOKEN`, chat id öğrenme), `WATCH_INTERVAL_MINUTES`, platform/cookie tablosu (spec §3), takip cookie'lerinin `config/cookies/watch/` içine konduğu, **ikincil hesap kullanın** uyarısı ve bu dosyaların indirmeleri etkilemediği, platform kurallarına aykırılık notu. "Features" listesine bir madde.
- [ ] **Step 6:** Tarayıcıda elle kontrol: `uvicorn app.main:app --port 8484` (veya proje içi launch), sayfada bölüm görünür; sahte olmayan bir TikTok profili ekle, liste "waiting" → "ok" olur; Türkçe/İngilizce geçişte metinler değişir.
- [ ] **Step 7:** `.venv/Scripts/python -m pytest -q` → hepsi PASS. Commit: `"Add profile watch section to web page and README"`
