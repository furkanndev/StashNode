# İki Sekmeli Eklenti ve Çerezsiz Takip Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eklentide İndirme ve Takip sekmeleri; sunucuda platform anahtarları, son 5 gönderi, YouTube takibi ve yalnızca Instagram story için cookie.

**Architecture:** Kontroller sunucuda kalır. Takip anahtarları sunucuda saklanır ve `GET /watch` ile eklentiye gider. Eklentinin penceresi ve ayarlar sayfası aynı paneli (`lib/panel.js`) çizer.

**Tech Stack:** Python 3 / FastAPI / SQLite / gallery-dl 1.32.21; Manifest V3, düz JavaScript; pytest, `node:test`.

**Spec:** `docs/superpowers/specs/2026-12-23-iki-sekme-cerezsiz-takip-design.md`

## Global Constraints

- Yeni bağımlılık yok. YouTube istekleri `urllib.request` ile, 20 sn zaman aşımıyla, `_GALLERY_DL_LOCK` dışında.
- Eklenti yalnızca StashNode sunucusuyla konuşur; platformlara kendi isteğini atmaz.
- Ana Instagram hesabının cookie'si hiçbir metinde istenmez.
- Her yeni metin iki dilde (`tr`, `en`); web sayfasında `lang` çiftiyle.
- Mevcut takip listesi korunur; güncelleme eski içerik için bildirim göndermez.
- Facebook takibe eklenmez. İndirme cookie'leri (`config/cookies/`) değişmez.
- Sürümler: sunucu 1.5.0, eklenti 0.10.0.
- Dal: `iki-sekme` (`web-ayarlar` üstünde).

**Test komutu** (her görevin sonunda; dosyalar bağımsız, dördü aynı anda çalışır):

```bash
ls tests/test_*.py | xargs -P 4 -I{} .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider {} & node --test tests/extension/*.test.js & wait
```

Beklenen: her dosya `passed`, `fail 0`.

## Review Focus

1. Kontrol sürerken platform kapatılırsa: bulunanlar kaydedilmez, bildirim gitmez (Görev 3).
2. Yeni eklenti eski sunucuyla: `platforms` alanı yoktur; liste ve düğme çalışır, anahtarlar gizlenir (Görev 6, 7).
3. Anahtar değişikliği sunucuya ulaşmazsa: anahtar eski konumuna döner, hata yazılır (Görev 7).
4. Aynı YouTube kanalının `/videos` sekmesi ve `%C3%BC` gibi kodlanmış adı aynı hesap sayılır (Görev 5).
5. Bir gönderi silinince listeye giren 6. gönderi yeni diye bildirilmez (Görev 2).

---

### Task 1: Instagram gönderilerinin girişsiz yolunu kanıtla (kapı)

Kod değişikliği yok. Sonuç, Görev 4'teki Instagram bölümünün yapılıp yapılmayacağını belirler.

- [ ] **Step 1:** Kullanıcının izniyle, herkese açık 3 resmi hesapta girişsiz gönderi listesini dene. Hesap başına yol başına tek istek.
- [ ] **Step 2:** Geçme ölçütü: 3 hesabın 3'ünde en az 5 gönderi; her birinde kimlik, link ve tarih. Sonucu spec §6'ya yaz.
- [ ] **Step 3:** Geçerse çalışan yolu Görev 4'e ekle. Geçmezse Instagram gönderilerinin bugünkü davranışına dokunma, diğer görevlere devam et ve kullanıcıya seçenekleri sor.

### Task 2: En yeni 5 gönderi

**Files:** Modify `app/watch/detect.py` · Test `tests/test_watch_detect.py`

**Interfaces:** Produces `RECENT_POSTS = 5`, `newest_posts(entries: list[FeedEntry]) -> set[str]` (anahtarlar). `classify` imzası değişmez. `FETCH_LIMIT` 12 kalır.

- [ ] **Step 1: Failing tests**
  - `test_only_five_newest_posts_are_new`: tarihleri farklı 8 görülmemiş gönderi → `new` en yeni 5, `silent` diğer 3.
  - `test_pinned_old_posts_do_not_take_a_place`: listenin başında 3 eski sabitlenmiş, sonra 5 yeni → `new` 5 yeninin hepsi.
  - `test_undated_posts_come_last`: `date=None` olanlar tarihlilerden sonra, kendi sıralarıyla.
  - `test_all_stories_count`: 8 story → `new` 8.
  - `test_sixth_post_is_not_news_after_a_deletion`: ilk listede 6 gönderi, ikinci listede en yenisi yok → `new` boş.
- [ ] **Step 2:** Çalıştır → FAIL.
- [ ] **Step 3:** `classify` içinde: gönderi `newest_posts` dışında kalıyorsa her zaman `silent`. Böylece sonradan öne çıkınca da bildirilmez.
- [ ] **Step 4:** Test komutu → PASS. **Step 5:** Commit `Notify only about the five newest posts`.

### Task 3: Sunucuda platform anahtarları

**Files:** Modify `app/watch/profiles.py`, `store.py`, `service.py`, `api.py`, `app/main.py`, `app/settings_store.py`, `app/web/index.html` · Test `tests/test_watch_store.py`, `test_watch_service.py`, `test_watch_api.py`

**Interfaces:** Produces
- `SettingsStore.watch_off() -> frozenset[str]`, `set_watch_platform(platform: str, enabled: bool) -> None`. Anahtar `watch_platforms.off`, değer virgülle ayrık. `GROUPS["watch"]` içine **konmaz**: aralığı kaydetmek grubu silip yeniden yazıyor.
- `WatchStore.due_feeds(now, off=frozenset())`, `next_due_at(off=frozenset())`, `drop_pending(platform)`.
- `WatchService(..., off: frozenset[str] = frozenset())`, `platform_on(platform) -> bool`, `set_platform(platform, enabled) -> None`.
- `FeedStatus` yeni değer `"off"`; `paused` ondan önce gelir.
- `GET /watch` yeni alan `"platforms": {"instagram": true, …}`.
- `PUT /watch/platforms/{platform}`, gövde `{"enabled": bool}` → `GET /watch` ile aynı cevap; bilinmeyen platform 404.

- [ ] **Step 1: Failing tests**
  - Store: kapalı platform `due_feeds` ve `next_due_at` sonucunda yok. (Yoksa döngü saniyede bir uyanır.)
  - Service: kapalı platform için fetcher çağrılmaz; kontrol sürerken kapatılınca içerik kaydedilmez ve durum değişmez; kapatınca o platformun `pending` içerikleri `dropped` olur; açınca gecikmiş akış kontrol edilir.
  - API: varsayılan hepsi `true`; kapatma yeniden başlatmadan sonra ve `PUT /settings/watch` sonrasında korunur; API anahtarı ister; kapalı platformda `check` → 409 "Bu platformun takibi kapalı."
- [ ] **Step 2:** Çalıştır → FAIL. **Step 3:** Uygula. Web listesinde `off` durumu: "kapalı" / "off".
- [ ] **Step 4:** Test komutu → PASS. **Step 5:** Commit `Add per-platform watch switches`.

### Task 4: Takipte cookie yalnızca Instagram story için

**Files:** Modify `app/watch/profiles.py`, `service.py`, `notify.py`, `app/settings_api.py`, `app/web/index.html` · Test `tests/test_watch_service.py`, `test_watch_api.py`, `test_settings_api.py`, `test_watch_profiles.py`, `test_watch_notify.py`

**Interfaces:** Produces `COOKIE_PLATFORMS: tuple[Platform, ...] = ("instagram",)` (`profiles.py`). `cookie_status()` ve ayarların takip cookie listesi bunu kullanır; `WATCHED_PLATFORMS` yalnızca takip edilenlerdir. `feed_requires_cookie` yalnızca `("instagram", "stories")` için `True`.

- [ ] **Step 1: Failing tests**
  - `watch/x.txt` ve `watch/tiktok.txt` varken fetcher `cookie_file=None` ile çağrılır; dosyalar diskte kalır.
  - X giriş isterse: `failures` 1 artar, `needs_login` `False`, geri çekilme uygulanır.
  - TikTok story'si girişsiz alınamazsa hata bildirimi gitmez, gönderi akışı `ok` kalır.
  - `GET /watch` → `cookies == {"instagram": False}`; `PUT /settings/cookies/watch/x` → 404; `download/x` çalışır.
  - Eski `last_error_auth=True` X akışı düzelince "cookie'si yeniden çalışıyor" değil, "tekrar çalışıyor" bildirimi gider.
- [ ] **Step 2:** Bilerek değişecek mevcut testler: `test_optional_cookie_retry_on_auth`, `test_auth_without_cookie_sets_needs_login_not_failure`, `test_auth_failures_one_alert_per_platform`, `test_rate_limit_does_not_retry_with_cookie`, `test_missing_required_cookie_skips_fetch_and_marks_login`, `test_required_cookie_used_when_present`, `test_watch_api.py:49`, `test_settings_api.py:103,116-117,244`. X üzerinden cookie sınayanlar Instagram story'ye taşınır.
- [ ] **Step 3:** X ve TikTok için uygula. **Instagram gönderileri yalnızca Görev 1 geçtiyse**: bulunan yolu `app/watch/fetch.py`'ye ekle, story cookie'sine geri dönüşü kaldır.
- [ ] **Step 4:** Test komutu → PASS. **Step 5:** Commit `Ask for a watch cookie only for Instagram stories`.
- [ ] **Step 6:** Sunucuda elle: 3 herkese açık X hesabı cookie'siz `ok` olmalı. Bugünkü kanıt tek hesap ve tek bilgisayar; bu geçmeden README "X cookie istemez" demez.

### Task 5: YouTube takibi

**Files:** Create `app/watch/youtube.py`, `tests/test_watch_youtube.py` · Modify `app/watch/profiles.py`, `fetch.py`, `notify.py`, `extension/lib/profile-link.js`, `tests/profile-links.json` · Test `tests/test_watch_profiles.py`, `tests/extension/profile-link.test.js`

**Interfaces:** Produces
- `Platform` ve `WATCHED_PLATFORMS` içine `"youtube"`; akışı yalnızca `posts`.
- Saklanan ad: `@Ad` → `ad`; `/channel/UC…` → `channel/UC…` (harf büyüklüğü korunur); `/c/Ad` → `c/ad`; `/user/Ad` → `user/ad`. Aynı kanalın iki farklı biçimi iki hesap sayılır (kabul).
- `display_name(platform, username) -> str`: `@ad`, YouTube'un diğer biçimlerinde addan önceki bölüm atılır. `/watch` cevabına `display_name` alanı eklenir; bildirimler bunu kullanır.
- `fetch_youtube(username: str, *, opener=…, channel_ids: dict[str, str]) -> list[FeedEntry]`. Kanal numarası ilk kontrolde bulunur ve bellekte tutulur; veritabanı değişmez.

- [ ] **Step 1: Failing tests**
  - `profile-links.json` geçerli: `https://www.youtube.com/@ORNEK/videos` → `ornek`; `https://m.youtube.com/@%C3%BCnl%C3%BC` → `ünlü`; `/channel/UCLA_DiR1FfKNvjuUpBHmylQ` → `channel/UCLA_DiR1FfKNvjuUpBHmylQ`; `/c/Ornek` → `c/ornek`; `/user/Ornek` → `user/ornek`. Geçersiz: `/watch?v=blvm-NcYuoA`, `/shorts/blvm-NcYuoA`, `/playlist?list=a`, `/feed/subscriptions`, `/`. `https://youtube.com/@a` geçersizlerden geçerlilere taşınır.
  - Akış örneği → anahtar `posts:<videoId>`, link, başlık, küçük resim, UTC tarih.
  - Kanal sayfası iki kontrolde bir kez istenir; `/channel/UC…` için hiç istenmez.
  - 404, bozuk XML ve kanal numarasız sayfa → `FeedFetchError(auth=False)`.
- [ ] **Step 2:** Çalıştır → FAIL.
- [ ] **Step 3:** Uygula. Numara `<link rel="canonical" href="https://www.youtube.com/channel/UC…">`, yoksa `"externalId":"UC…"`. Akış: `https://www.youtube.com/feeds/videos.xml?channel_id=<id>`.
- [ ] **Step 4:** Test komutu → PASS. Bir kanalda gerçek kontrol dene. **Step 5:** Commit `Watch YouTube channels through their public feed`.

### Task 6: Takip düğmesi sunucudaki anahtara bağlansın

**Files:** Modify `extension/background.js`, `extension/content/watch-button.js`, `extension/manifest.json` · Test `tests/extension/background.test.js`, `watch-button.test.js`, `manifest.test.js`

**Interfaces:** Consumes `platforms` (Görev 3). Produces `watchButtonState(href, status, busy = false)`; `siteEnabled` parametresi kalkar.

- [ ] **Step 1: Failing tests**
  - `platforms.x === false` → `visible: false`; `platforms` yoksa (eski sunucu) `visible: true`.
  - İndirme anahtarı kapalıyken takip düğmesi görünür. `watch-button.test.js` içindeki "hidden when the site is switched off" bununla değişir.
  - `noteLogin` hiç dönmez; Instagram'da `noteStories` kalır.
  - YouTube içerik betiklerinde `lib/profile-link.js`, `content/watch-button.js` ve CSS'i var.
- [ ] **Step 2:** Çalıştır → FAIL. **Step 3:** Uygula; `noteLogin` metnini iki dilden sil.
- [ ] **Step 4:** Test komutu → PASS. **Step 5:** Commit `Tie the watch button to the server's switches`.

### Task 7: İndirme ve Takip sekmeleri

**Files:** Create `extension/lib/panel.js`, `extension/lib/panel.css`, `tests/extension/panel.test.js` · Modify `extension/popup.html`, `popup.js`, `options.html`, `options.js`, `lib/watch-list.js`, iki `messages.json`, `manifest.json`, `tests/extension/manifest.test.js`, `watch-list.test.js`

**Interfaces:** Consumes `GET /watch`, `PUT /watch/platforms/{platform}`. Produces
- `StashPanel.startPanel(root)`: sekmeleri, anahtarları ve `data-watch` alanlarını kurar, `startWatchList` çağırır. İki sayfada yalnızca `<div id="panel"></div>` kalır.
- `StashPanel.panelView({ tab, sites, settings, platforms }) -> { tab, download: [{id, name, on}], watch: [{id, name, on}] | null }`. Sunucu ayarlı değilse veya `platforms` yoksa `watch` `null`.
- Son sekme `chrome.storage.local.panelTab` içinde: `"download"` (varsayılan) | `"watch"`.

- [ ] **Step 1: Failing tests**
  - `panelView`: varsayılan `download`; bilinmeyen sekme → `download`; indirmede 5 platform, takipte Instagram, X, TikTok, YouTube sırasıyla; kapalı değerler `on: false`; iki `null` durumu.
  - Başarısız `PUT`: anahtar eski değerine döner, hata metni yazılır. Başarılı `PUT`: `watchChanged` yazılır.
  - `manifest.test.js`: sürüm `0.10.0`; metin taramasına `lib/panel.js`; iki sayfa da `panel.js` ve `panel.css` yükler; `data-watch` alanları artık `panel.js` içinde aranır.
- [ ] **Step 2:** Çalıştır → FAIL.
- [ ] **Step 3:** Uygula. Sekmeler `role="tablist"`/`tab`/`tabpanel`, ok tuşlarıyla gezilir; anahtarlar bugünkü `role="switch"` görünümünde. Metinler: "İndirme"/"Download", "Takip"/"Watch", "Bu tarayıcıdaki indirme düğmesi"/"Download button in this browser", "Sunucudaki takip; telefon bildirimleri de durur"/"Watching on the server; phone notifications stop too", durum `off`: "kapalı"/"off". Sunucu adresi ve bilgisayar bildirimi anahtarı ayarlar sayfasında kalır.
- [ ] **Step 4:** Test komutu → PASS. **Step 5:** Commit `Split the extension into Download and Watch tabs`.

### Task 8: Belgeler, sürüm ve elle deneme

**Files:** Modify `README.md` (satır 13, 149, 273-302, 336-344), `app/version.py`, `app/web/index.html` (`watchPlaceholder`)

- [ ] **Step 1:** README: iki sekme, YouTube, son 5 gönderi, yeni uç nokta, cookie tablosu. X satırı Görev 4 Step 6'nın sonucuna göre. `VERSION = "1.5.0"`.
- [ ] **Step 2:** Test komutu → PASS.
- [ ] **Step 3:** Geçici veri klasörüyle yerel sunucu aç, eklentiyi tarayıcıya yükle. Kontrol: iki sekme, anahtar kapatınca profil sayfasındaki düğme kaybolur, sunucu kapalıyken anahtar geri döner, YouTube kanalı eklenir, Türkçe ve İngilizce taşma yok.
- [ ] **Step 4:** Commit `Document the two tabs and cookieless watching`.
