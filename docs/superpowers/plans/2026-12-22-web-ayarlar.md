# Web'den Ayarlar Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bildirim kanallarını, takip ayarlarını ve cookie dosyalarını parolayla korunan bir web sekmesinden, yeniden başlatmadan yönetmek.

**Architecture:** `app/settings_store.py` web'den girilen değerleri ve parola özetini mevcut SQLite dosyasında tutar ve ortam değişkenlerinden gelen `Settings` üzerine uygular. `app/cookie_files.py` cookie dosyalarını doğrular ve yazar. `app/settings_api.py` bunları oturum korumalı uç noktalarla açar ve değişikliği çalışan `WatchService`'e iletir.

**Tech Stack:** Python 3.12+, FastAPI, sqlite3, `hashlib.scrypt`, `secrets`, `urllib.request`; mevcut düz JavaScript sayfa; pytest.

**Spec:** `docs/superpowers/specs/2026-12-22-web-ayarlar-design.md`

## Global Constraints

- Yeni bağımlılık yok. Dal: `web-ayarlar` (`profil-takibi` üzerine).
- Mevcut uç noktaların davranışı ve koruması değişmez; ayar parolası yalnızca `/settings/*` içindir.
- Hiçbir cevap, hata metni veya log; parola, oturum anahtarı, bot/ntfy anahtarı veya cookie değeri içermez.
- Parola en az 8 karakter; oturum 12 saat; 5 yanlış denemeden sonra 60 sn kilit (429).
- Aralık 15–1440 dk. Cookie metni en fazla 1 MB. Cookie dosyası `0600`, atomik yazım.
- Gruplar `ntfy`, `telegram`, `watch` bütün olarak web'den ya da ortamdan okunur.
- Sayfadaki metinler iki dilde; sunucudan gelen değerler `textContent` ile yazılır.
- Testler ağsız. Her görev sonunda `.venv/Scripts/python -m pytest -q` tamamen yeşil.

## Review Focus

1. Bütün sitelerin cookie'lerini içeren dosya yüklenirse yalnızca seçilen sitenin satırları diske yazılmalı. (Task 2)
2. Windows'tan gelen dosya: BOM, CRLF, `#HttpOnly_` satırları sorunsuz okunmalı. (Task 2)
3. Ortamda ntfy anahtarı varken web'den başka adres girilirse o anahtar yeni adrese gönderilmemeli. (Task 1)
4. Kontrol sürerken takip kapatılıp hemen açılırsa tek döngü kalmalı, bildirim tekrarlanmamalı. (Task 3)
5. Parola komutla sıfırlanınca açık sekmedeki eski oturum çalışmamalı. (Task 1, Task 4)

---

### Task 1: Ayar deposu, parola ve oturum

**Files:**
- Create: `app/settings_store.py`
- Test: `tests/test_settings_store.py`

**Interfaces:**
- Produces:
  - `class SettingsStore(db_path: Path)`: tablo `app_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)`; `get(key) -> str | None`, `set_group(group: str, values: dict[str, str | None]) -> None` (grubun eski anahtarlarını siler, `None` olmayanları tek işlemde yazar), `clear_group(group)`, `group(group) -> dict[str, str] | None` (kayıt yoksa `None`), `close()`. Anahtar biçimi `"ntfy.url"`. Grup alanları: ntfy `url, topic, token`; telegram `bot_token, chat_id`; watch `enabled` (`"1"/"0"`), `interval_minutes`.
  - `effective_settings(base: Settings, store: SettingsStore) -> Settings` — kayıtlı grubun bütün alanlarını `dataclasses.replace` ile değiştirir; kayıtta olmayan alan `None` olur.
  - `class SettingsAuth(store, *, clock=time.monotonic)`: `password_set() -> bool`; `set_password(password) -> str` (oturum anahtarı döner; parola varsa `PasswordAlreadySet`, kısaysa `ValueError`); `login(password) -> str | None` (kilitliyken `LoginLocked`); `valid(token: str | None) -> bool`. Oturum, açıldığı andaki parola özetine bağlıdır.
  - `python -m app.settings_store reset-password` — `load_settings().db_path` üzerinde parola özetini siler, sonucu yazar.

- [ ] **Step 1: Failing tests**

```python
def test_group_overrides_every_field_of_the_group(store):
    base = make_settings(ntfy_url="https://old", ntfy_topic="t", ntfy_token="old-token")
    store.set_group("ntfy", {"url": "https://new", "topic": "n", "token": None})
    s = effective_settings(base, store)
    assert (s.ntfy_url, s.ntfy_topic, s.ntfy_token) == ("https://new", "n", None)   # Review Focus 3

def test_cleared_group_returns_to_the_environment(store): ...
def test_watch_group_types(store): ...                       # "0"/"60" → False, 60 (int)
def test_settings_survive_reopen(tmp_path): ...
def test_password_is_not_stored_in_clear(tmp_path): ...      # dosya baytlarında parola yok
def test_login_wrong_right_and_short_password(auth): ...
def test_second_set_password_is_refused(auth): ...
def test_five_wrong_logins_lock_for_a_minute(auth, clock): ... # doğru parola da kilitliyken LoginLocked; 60 sn sonra girer
def test_session_expires_after_12_hours(auth, clock): ...
def test_reset_password_command_drops_sessions(tmp_path, monkeypatch): ...  # Review Focus 5; ayar grupları kalır
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_settings_store.py -q` → FAIL (modül yok).
- [ ] **Step 3:** Modülü yaz. scrypt `n=2**14, r=8, p=1`, 16 bayt tuz; karşılaştırma `hmac.compare_digest`; SQLite deseni `app/watch/store.py` ile aynı.
- [ ] **Step 4:** Aynı komut → PASS; tüm testler → PASS.
- [ ] **Step 5:** Commit: `"Store web settings, the settings password and its sessions"`

---

### Task 2: Cookie dosyaları

**Files:**
- Create: `app/cookie_files.py`
- Test: `tests/test_cookie_files.py`

**Interfaces:**
- Consumes: `app.downloader.find_cookie_file`, `_COOKIE_CANDIDATES`.
- Produces:
  - `class CookieFileError(ValueError)` — Türkçe, dosya içeriği taşımaz.
  - `SITES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]]` — alan adları ve **hepsi gereken** giriş cookie'leri: instagram `instagram.com` / `sessionid`; x `x.com, twitter.com` / `auth_token`; tiktok `tiktok.com` / `sessionid`; facebook `facebook.com` / `c_user, xs`; youtube `youtube.com` / `LOGIN_INFO`.
  - `clean_cookie_text(platform: str, text: str, now: float) -> str` — yalnızca sitenin (ve alt alanlarının) satırları, Netscape başlığıyla, LF ile.
  - `save_cookie(platform, text, folder: Path, now: float) -> None`, `delete_cookie(platform, folder: Path) -> bool` (platformun bütün aday adlarını siler)
  - `cookie_state(platform, folder: Path, now: float) -> dict` — `{"state": "missing"|"ok"|"expired"|"invalid", "expires_at": ISO | None}`; bitiş, giriş cookie'lerinin en erkeni; `0` (oturum cookie'si) → `None`.

- [ ] **Step 1: Failing tests**

```python
def test_only_the_sites_own_lines_are_kept(): ...      # bank.com, notinstagram.com atılır; .www.instagram.com kalır (Review Focus 1)
def test_bom_crlf_and_httponly_lines(): ...            # Review Focus 2
@pytest.mark.parametrize("text", ["", "merhaba", ONLY_OTHER_SITES, NO_SESSIONID, EXPIRED_SESSIONID])
def test_bad_files_are_refused_and_keep_the_old_one(tmp_path, text): ...
def test_saved_file_is_found_by_the_downloader(tmp_path): ...   # find_cookie_file → instagram.txt; geçici dosya kalmaz
def test_error_does_not_quote_the_file(): ...
def test_state_missing_ok_expired_invalid(tmp_path): ...
def test_delete_removes_every_candidate_name(tmp_path): ...
@pytest.mark.skipif(os.name == "nt", reason="POSIX izinleri")
def test_file_is_private(tmp_path): ...
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_cookie_files.py -q` → FAIL.
- [ ] **Step 3:** Modülü yaz. Yazım: aynı klasörde `tempfile.mkstemp` (zaten `0600`) + `os.replace`; hata olursa geçici dosya silinir.
- [ ] **Step 4:** Aynı komut ve tüm testler → PASS.
- [ ] **Step 5:** Commit: `"Validate and store uploaded cookie files"`

---

### Task 3: Çalışan takibe ayar uygulama

**Files:**
- Modify: `app/watch/service.py`, `app/watch/store.py`
- Test: `tests/test_watch_service.py`, `tests/test_watch_store.py`

**Interfaces:**
- Produces:
  - `WatchStore.cap_next_checks(at: str) -> None` — `failures = 0` olan ve `next_check_at > at` olan akışları `at`'e çeker.
  - `WatchStore.recheck_login(platform: Platform, at: str) -> None` — o platformda `needs_login = 1` veya `last_error_auth = 1` olan akışlara `next_check_at = at`.
  - `async WatchService.apply(settings: Settings, channels: list[Channel]) -> None`
  - `WatchService.cookie_changed(platform: Platform) -> None` — `recheck_login(now)` ve döngüyü uyandırma.
- Döngü `while self.enabled` olur; `run_due_once` kapalıyken sıradaki akışa geçmez. `apply` görevi iptal etmez: ayarları değiştirir, uyandırır, açık ve görev bitmişse `start()` çağırır.

- [ ] **Step 1: Failing tests**

```python
def test_apply_uses_the_new_channels(env): ...
def test_shorter_interval_pulls_checks_in_but_not_backoff(env): ...
def test_disable_lets_the_running_check_finish_and_stops(env): ...   # fetch sürerken kapat → sonuç kaydedilir, sonraki akış çekilmez
def test_disable_then_enable_keeps_one_loop(env): ...                # Review Focus 4: tek görev, tek bildirim
def test_enable_when_started_disabled(env): ...
def test_cookie_changed_makes_waiting_feeds_due(env): ...            # başka platform etkilenmez
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_service.py tests/test_watch_store.py -q` → yeni testler FAIL.
- [ ] **Step 3:** Metotları yaz.
- [ ] **Step 4:** Tüm testler → PASS.
- [ ] **Step 5:** Commit: `"Apply watch settings without a restart"`

---

### Task 4: Ayarlar API'si

**Files:**
- Create: `app/settings_api.py`
- Modify: `app/main.py`, `app/watch/notify.py`
- Test: `tests/test_settings_api.py`, `tests/test_watch_notify.py`

**Interfaces:**
- Consumes: Task 1–3; `build_channels`, `_require_api_key`.
- Produces:
  - `notify.find_telegram_chats(bot_token: str, opener: Opener | None = None) -> list[dict[str, str]]` — `getUpdates`; `[{"id", "name"}]`, yeniden eskiye, tekrarsız; hata `NotifyError`, anahtarsız metinle.
  - `build_settings_router(require_api_key) -> APIRouter`, `/settings` altında. Oturum gerektirmeyenler:
    - `GET /settings/status` → `{"password_set": bool}`
    - `POST /settings/password {"password"}` → `{"token"}`; varsa 409, kısaysa 400
    - `POST /settings/login {"password"}` → `{"token"}`; yanlış 401, kilit 429
  - Oturum gerektirenler (`X-Settings-Token`; geçersizse 401):
    - `GET /settings` → `{"ntfy": {"url", "topic", "token_saved", "source"}, "telegram": {"chat_id", "token_saved", "source"}, "watch": {"enabled", "interval_minutes", "source"}, "cookies": {"watch": {platform: state}, "download": {platform: state}}}`; `source`: `"web" | "env" | null` (hiç ayarlı değil)
    - `PUT` / `DELETE /settings/{ntfy|telegram|watch}` → güncel `GET /settings` gövdesi
    - `POST /settings/telegram/chats {"bot_token"?}` → `{"chats": [...]}`; boşsa kayıtlı anahtar
    - `PUT /settings/cookies/{watch|download}/{platform} {"text"}`, `DELETE` aynı yol → güncel gövde; bilinmeyen platform 404
  - Gizli alan boş gelirse **geçerli** (`effective_settings`) değer kullanılır ve web grubuna yazılır; ortamdan gelen anahtar da buna dahildir. ntfy'da yalnızca adres değişmediyse; adres değiştiyse anahtar `None` olur.
  - Kaydetme sırası: doğrula → depoya yaz → `effective_settings(taban)` → `watch.apply(...)`; `asyncio.Lock` altında. `app.state.settings` değişmez. Açılışta takip servisi `effective_settings` ile kurulur; testte verilen `watch_channels` ilk değer olarak kalır.
  - Parola özeti ve cookie işlemleri `run_in_threadpool` ile.
- Test bildirimi için mevcut `POST /watch/test-notification` kullanılır.

- [ ] **Step 1: Failing tests**

```python
def test_first_password_then_login(client): ...
def test_every_settings_route_needs_a_session(client): ...
def test_downloads_and_watch_do_not_need_the_password(client): ...  # /jobs, /watch parola belirliyken de 200
def test_api_key_is_still_required_when_set(tmp_path): ...
def test_secrets_never_come_back(client, caplog): ...               # her cevapta ve logda anahtar/cookie/parola yok
def test_saved_channel_works_at_once_and_after_restart(tmp_path): ...
def test_blank_token_keeps_the_saved_one_only_for_the_same_server(client): ...
def test_blank_secret_keeps_the_one_from_the_environment(tmp_path): ...  # ntfy (aynı adres) ve Telegram; yalnız konu/sohbet değişir, kanal çalışmaya devam eder
def test_delete_returns_to_env(tmp_path): ...
@pytest.mark.parametrize(...)
def test_bad_values_are_refused(client, path, body): ...            # adres, konu, bot anahtarı, sohbet, 14 ve 1441 dk
def test_find_telegram_chats(...): ...                              # özel + grup, tekrarsız; boş liste; hata metninde anahtar yok
def test_cookie_upload_status_delete(client, tmp_path): ...         # watch yüklemesi download klasörünü değiştirmez, tersi de
def test_watch_cookie_upload_makes_waiting_feeds_due(client): ...
def test_oversized_cookie_is_refused(client): ...
def test_reset_password_ends_open_sessions(client): ...             # Review Focus 5
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_settings_api.py tests/test_watch_notify.py -q` → FAIL.
- [ ] **Step 3:** Rotaları yaz ve `create_app`'e bağla. Doğrulama hataları istek değerini geri yazmaz (Pydantic 422 gövdesi `input` alanı taşır; bu rotalarda gizli alan hataları 400 ve sabit metinle verilir).
- [ ] **Step 4:** Tüm testler → PASS.
- [ ] **Step 5:** Commit: `"Expose password-protected settings API"`

---

### Task 5: Ayarlar sekmesi, README, sürüm ve elle deneme

**Files:**
- Modify: `app/web/index.html`, `README.md`, `app/version.py` (`VERSION = "1.4.0"`)
- Test: `tests/test_settings_api.py`

**Interfaces:**
- Consumes: Task 4 rotaları; sayfadaki `api()`, `t()`, `$()`, `showTab()`, `loadWatch()`.

- [ ] **Step 1: Failing test**

```python
def test_home_page_has_settings_tab(client):
    html = client.get("/").text
    assert 'data-tab="settings"' in html and 'data-panel="settings"' in html
    assert '"/settings/login"' in html and "X-Settings-Token" in html
    assert "Ana hesabınızın cookie'sini yüklemeyin" in html and "Do not upload your main account's cookie" in html
    assert "Instagram indirmeleri bu hesapla yapılmaya başlar" in html and "Instagram downloads will start using this account" in html
```

- [ ] **Step 2:** Testi çalıştır → FAIL.
- [ ] **Step 3:** Sekmeyi yaz: parola belirleme / giriş formu, `http` uyarısı, Bildirimler (ntfy, Telegram, "Bul", "Test bildirimi gönder"), Takip, Cookie'ler (dosya seçerek yükleme, durum, silme). Hesap güvenliği metinleri zorunlu ve yükleme düğmesinin yanında hep görünür: Instagram'ın takip **ve** indirme satırında "Ana hesabınızın cookie'sini yüklemeyin, ikincil bir hesap kullanın."; indirme satırında ayrıca "Instagram indirmeleri bu hesapla yapılmaya başlar." (İngilizceleri testteki gibi). Oturum anahtarı `sessionStorage` `"stashnode-settings-token"`; ayar isteği 401 dönerse giriş formu açılır. Gizli kutular kayıttan sonra boşalır, "kayıtlı" yer tutucusu görünür. Silmeler onay ister. Kayıttan sonra `loadWatch()`.
- [ ] **Step 4:** README: "Settings page" bölümü (ilk parola, sıfırlama komutu, web/ortam önceliği, veritabanının şifresiz olduğu, yalnızca ilgili sitenin cookie'lerinin saklandığı); "Profile Watch" ve "Adding Cookies" bölümlerinde yönlendirme; API tablosuna satırlar.
- [ ] **Step 5:** Tüm testler → PASS.
- [ ] **Step 6: Tarayıcıda elle deneme** (yerel sunucu, geçici klasörler): parola belirleme, sayfayı yenileyince oturumun sürmesi, ntfy kaydı, sahte Instagram cookie dosyası yükleme/silme, yanlış dosyada hata, TR/EN geçişi, dar ekran, konsolda hata olmaması.
- [ ] **Step 7:** Commit: `"Add the settings tab to the web page"`
- [ ] **Step 8: Kullanıcıyla kalan denemeler** (sonuç mesajında açıkça yazılır): gerçek ntfy/Telegram'a test bildirimi ve "Bul" kullanıcının kendi bilgileriyle denenir; sunucuya gönderildikten sonra `ls -l` ile yüklenen cookie dosyasının `-rw-------` olduğu görülür (izin testi Windows'ta atlanıyor).
