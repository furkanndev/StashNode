# Eklentide Profil Takibi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tarayıcı eklentisine profil sayfasında takip düğmesi, araç çubuğundan açılan takip listesi ve sunucudan çekilen bilgisayar bildirimleri eklemek.

**Architecture:** Eklenti yalnızca StashNode sunucusuyla konuşur. Sunucuya tek yeni uç nokta (`GET /watch/notifications`) eklenir ve profil adresi kuralları düzeltilir; kurallar tek bir ortak örnek dosyasından (`tests/profile-links.json`) hem pytest hem `node:test` ile doğrulanır. Eklentide saf modüller (`lib/profile-link.js`, `lib/watch-notify.js`) kararları verir; `background.js` sunucuya sorar ve bildirim gösterir; `content/watch-button.js` düğmeyi, `popup.*` listeyi çizer.

**Tech Stack:** Manifest V3 (Chromium + Firefox 128+), düz JavaScript, `node:test`; FastAPI + pytest.

**Spec:** `docs/superpowers/specs/2026-12-22-eklenti-profil-takibi-design.md` (sunucu kuralları: `docs/superpowers/specs/2026-12-21-profil-takibi-design.md`)

## Global Constraints

- Eklenti bu özellik için Instagram, X veya TikTok'a hiçbir istek atmaz (resim dahil); yalnızca `settings.serverUrl`'e istek atar.
- Sayfa betikleri sunucuya doğrudan istek atmaz; arka plana mesaj gönderir. Pencere (`popup.js`) sunucuya doğrudan istek atabilir.
- Bildirim sorgusu: `chrome.alarms` ile **5 dakikada bir**; tarayıcı açılışında ve kurulum/güncellemede bir kez.
- İlk sorguda (başlangıç noktası yok) bildirim gösterilmez. **24 saatten** eski bildirimler gösterilmez. Bir sorguda **en fazla 5** bildirim: 5'ten fazlaysa ilk 4'ü + "ve N bildirim daha" (N = kalan sayı).
- Sunucu bir cevapta **en fazla 50** içerik işler; özetleme eşiği sunucudaki `SUMMARY_THRESHOLD` (3) ile aynı.
- Takip listesi önbelleği arka planda **30 sn**; pencere açıkken liste **30 sn**'de bir yenilenir.
- "Yeni içerikleri bu bilgisayarda da bildir" anahtarı varsayılan **açık**; depoda `watchNotify` (yalnızca `false` kapalı demektir).
- Her yeni metin `_locales/tr` ve `_locales/en` içinde; `manifest.test.js` bunu denetler.
- Sitelerin `sites` anahtarları takip düğmesine de uygulanır; anahtar değişince açık sekmeler hemen uyar.
- Eklenti sürümü **0.9.0**.
- Testler: `node --test tests/extension/` ve `.venv/Scripts/python -m pytest -q`; ikisi de her görevin sonunda tamamen yeşil.

## Review Focus

1. Tek sayfa uygulamalarında sayfa yenilenmeden profil → post → profil gezinmesi: düğme post sayfasında kaybolmalı, profile dönünce doğru hesapla geri gelmeli. (Task 6: `watchButtonState` testleri adres değişimini kapsar.)
2. Sunucu adresi ayarlarda değiştirilince eski sunucunun başlangıç noktasıyla yeni sunucudan bildirim istenmemeli. (Task 4: `cursorFor` testi.)
3. Eklentinin servis çalışanı bildirimden sonra kapanınca bildirime tıklamak yine doğru adresi açmalı. (Task 5: bağlantılar depoda tutulur, testi var.)
4. Sunucu kapalı veya anahtar yanlışken: düğme görünmemeli, pencere hata metni göstermeli, bildirim sorgusu başlangıç noktasını bozmadan sessizce geçmeli. (Task 5 ve Task 6 testleri.)
5. Aynı hesap farklı yazımla (büyük harf, `twitter.com`, `m.tiktok.com`) açıldığında düğme "Takipte ✓" göstermeli. (Task 2 ortak örnekler + Task 5 eşleştirme testi.)

---

### Task 1: Ortak profil linki örnekleri ve sunucu kuralının düzeltilmesi

**Files:**
- Create: `tests/profile-links.json`
- Modify: `app/watch/profiles.py`, `tests/test_watch_profiles.py`

**Interfaces:**
- Produces: `tests/profile-links.json` biçimi `{"valid": [[url, platform, username], ...], "invalid": [url, ...]}`; `parse_profile_url` imzası değişmez.

- [ ] **Step 1: Örnek dosyasını yaz.** Mevcut `test_watch_profiles.py` parametrize örneklerinin hepsini taşı ve şunları ekle:
  - valid: `https://www.instagram.com/ayse/tagged/` → `instagram, ayse`; `https://x.com/mehmet/with_replies` → `x, mehmet`; `https://www.tiktok.com/@zeynep/` → `tiktok, zeynep`
  - invalid: `https://www.instagram.com/ayse/p/C8abc/`, `https://www.instagram.com/ayse/reel/C8abc/`, `https://www.instagram.com/direct/inbox/`, `https://www.instagram.com/explore/`, `https://x.com/compose/post`, `https://x.com/bookmarks`, `https://x.com/hashtag/foo`, `https://x.com/jobs`, `https://x.com/i/lists/1`, `https://x.com/search?q=a`
- [ ] **Step 2:** `test_watch_profiles.py`'deki iki parametrize testini bu dosyayı okuyacak şekilde değiştir (`json.loads(Path("tests/profile-links.json").read_text("utf-8"))`, `__file__`'a göre yol). `.venv/Scripts/python -m pytest tests/test_watch_profiles.py -q` → yeni geçersiz örnekler FAIL.
- [ ] **Step 3:** `app/watch/profiles.py`: Instagram'da ikinci parça `p`, `reel`, `tv` ise reddet; ayrılmış adlara ekle — Instagram: `direct, about, developer, legal, web, your_activity, emails`; X: `compose, bookmarks, hashtag, jobs, intent, share, login, signup, tos, privacy, lists, communities, premium`.
- [ ] **Step 4:** Aynı komut → PASS; `.venv/Scripts/python -m pytest -q` → hepsi PASS.
- [ ] **Step 5:** Commit (`tests/profile-links.json app/watch/profiles.py tests/test_watch_profiles.py`): `"Share profile link examples and reject more non-profile pages"`

---

### Task 2: Eklentide profil linki çözümü

**Files:**
- Create: `extension/lib/profile-link.js`
- Test: `tests/extension/profile-link.test.js`

**Interfaces:**
- Consumes: `tests/profile-links.json` (Task 1).
- Produces: `StashProfileLink.profileFromUrl(href: string) -> { platform: "instagram"|"x"|"tiktok", username: string } | null` (küçük harf ad); `StashProfileLink.sameProfile(a, b) -> boolean`. Dosya mevcut lib desenini izler (IIFE, `globalThis.StashProfileLink`, `module.exports`).

- [ ] **Step 1: Failing test**

```js
const examples = JSON.parse(fs.readFileSync(path.join(__dirname, "../profile-links.json"), "utf8"));
test("every valid example is a profile", () => {
  for (const [url, platform, username] of examples.valid) assert.deepEqual(profileFromUrl(url), { platform, username }, url);
});
test("every invalid example is not", () => {
  for (const url of examples.invalid) assert.equal(profileFromUrl(url), null, url);
});
test("sameProfile ignores how the link was written", () => {
  assert.ok(sameProfile(profileFromUrl("https://twitter.com/Mehmet"), { platform: "x", username: "mehmet" }));
});
```

  Not: geçerli örneklerden şemasız olanlar (`instagram.com/ayse/reels/`) eklentide de kabul edilir (sayfa adresi hep tam olsa da kurallar aynı kalsın).
- [ ] **Step 2:** `node --test tests/extension/profile-link.test.js` → FAIL (modül yok).
- [ ] **Step 3:** `extension/lib/profile-link.js` yaz; kurallar Task 1'deki Python kurallarıyla birebir (aynı ayrılmış ad listeleri, aynı ad desenleri: genel `^[a-z0-9._]{1,30}$`, X `^[a-z0-9_]{1,15}$`).
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** Commit: `"Add profile link parsing to the extension"`

---

### Task 3: Sunucu — `GET /watch/notifications`

**Files:**
- Modify: `app/watch/store.py`, `app/watch/api.py`, `README.md` (API tablosuna bir satır)
- Test: `tests/test_watch_api.py`, `tests/test_watch_store.py`

**Interfaces:**
- Consumes: `item_notification`, `summary_notification`, `SUMMARY_THRESHOLD` (mevcut).
- Produces:
  - `WatchStore.max_item_id() -> int` (hiç yoksa 0)
  - `WatchStore.items_after(after_id: int, limit: int) -> list[Item]` — `id > after_id`, `state IN ('pending','notified','logged')`, `id` artan.
  - `GET /watch/notifications?after=<int>` → `{"last_id": int, "notifications": [{"title", "body", "click_url", "image_url", "first_seen_at"}]}`.
    - `after` yok → `notifications: []`, `last_id = max_item_id()`.
    - `after` var → en fazla 50 içerik okunur; `(profile_id, kind)` ile gruplanır (ilk görülme sırasıyla); grup > 3 ise tek `summary_notification` (grubun en yeni `first_seen_at`'i), değilse içerik başına `item_notification`. `last_id` = okunan son içeriğin id'si, içerik yoksa `after`.
    - `item.id` sırası ile `first_seen_at` sırası aynı kabul edilir.

- [ ] **Step 1: Failing tests**

```python
def test_items_after_skips_silent_and_dropped(store): ...      # silent/dropped gelmez; pending/notified/logged gelir; artan id
def test_max_item_id(store): ...                                # boşken 0
def test_notifications_without_after_only_cursor(tmp_path): ... # notifications == [], last_id == en büyük id
def test_notifications_after_cursor(tmp_path): ...              # 2 post → 2 bildirim, metin item_notification ile aynı
def test_notifications_summary_over_three(tmp_path): ...        # 5 story → 1 bildirim "5 yeni story"
def test_notifications_limit_50(tmp_path): ...                  # 60 içerik → ilk çağrıda last_id 50. içerik, ikinci çağrıda kalan
def test_notifications_requires_api_key(tmp_path): ...
```

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_watch_api.py tests/test_watch_store.py -q` → yeni testler FAIL.
- [ ] **Step 3:** Store metotlarını ve rotayı yaz (rota, `/profiles/{id}/{action}` kalıbıyla çakışmaz; `build_router` içinde).
- [ ] **Step 4:** `.venv/Scripts/python -m pytest -q` → PASS.
- [ ] **Step 5:** Commit: `"Add a notification feed for the browser extension"`

---

### Task 4: Eklentide bildirim kararı (saf modül)

**Files:**
- Create: `extension/lib/watch-notify.js`
- Test: `tests/extension/watch-notify.test.js`

**Interfaces:**
- Produces (`globalThis.StashWatchNotify`, `module.exports`):
  - `MAX_SHOWN = 5`, `MAX_AGE_MS = 24 * 60 * 60 * 1000`, `POLL_MINUTES = 5`
  - `cursorFor(stored: {server: string, id: number} | undefined, serverUrl: string) -> number | null` — sunucu farklıysa `null`.
  - `feedPath(cursor: number | null) -> string` — `"/watch/notifications"` veya `` `/watch/notifications?after=${cursor}` ``.
  - `pickNotifications(cursor: number | null, body: {last_id, notifications}, nowMs: number) -> { cursor: number, show: Array<{title, body, click_url}>, more: number }` — `cursor === null` → `show: []`, `more: 0`; aksi halde 24 saatten eskiler atılır, kalan > 5 ise `show` ilk 4, `more` = kalan − 4; değilse hepsi, `more: 0`. Dönen `cursor` her zaman `body.last_id`.

- [ ] **Step 1: Failing tests**

```js
test("first poll only remembers where it is", () => { const r = pickNotifications(null, { last_id: 9, notifications: [n()] }, NOW); assert.deepEqual(r, { cursor: 9, show: [], more: 0 }); });
test("new notifications are shown", ...);
test("notifications older than a day are skipped", ...);       // first_seen_at 25 saat önce → gösterilmez, cursor ilerler
test("more than five become four and a count", ...);           // 7 → show 4, more 3
test("exactly five are all shown", ...);
test("a different server starts again", () => { assert.equal(cursorFor({ server: "https://a", id: 5 }, "https://b"), null); assert.equal(cursorFor({ server: "https://a", id: 5 }, "https://a"), 5); assert.equal(cursorFor(undefined, "https://a"), null); });
test("feedPath", ...);
```

- [ ] **Step 2:** `node --test tests/extension/watch-notify.test.js` → FAIL.
- [ ] **Step 3:** `extension/lib/watch-notify.js` yaz.
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** Commit: `"Decide which watch notifications the extension shows"`

---

### Task 5: Arka plan — bildirim sorgusu ve düğme mesajları

**Files:**
- Modify: `extension/background.js`, `extension/_locales/tr/messages.json`, `extension/_locales/en/messages.json`
- Test: `tests/extension/background.test.js`

**Interfaces:**
- Consumes: `StashWatchNotify` (Task 4), `StashProfileLink` (Task 2), `StashApi.authHeaders`.
- Produces:
  - `importScripts` ve manifest `background.scripts` listesine `lib/profile-link.js`, `lib/watch-notify.js` eklenir.
  - Alarm `"stashnode-watch"` (`periodInMinutes: POLL_MINUTES`), `onInstalled` ve `onStartup`'ta oluşturulur ve bir kez `pollWatch()` çağrılır.
  - `async pollWatch()`: `watchNotify === false` veya sunucu ayarlı değilse hiçbir şey yapmaz; `cursorFor(watchCursor, serverUrl)` → `fetch(serverUrl + feedPath(cursor), { headers: authHeaders })`; hata/yanıt `ok` değilse sessizce döner (başlangıç noktası değişmez); `pickNotifications` sonucundaki her biri için `chrome.notifications.create("stashnode-watch-" + <artan sayı>, { type: "basic", iconUrl: "icons/128.png", title, message: body })`; `more > 0` ise `t("watchMore")` ile tek bildirim (`$1` = sayı), bağlantısı sunucunun ana sayfası. Bildirim id → url eşleşmesi `chrome.storage.local` `watchLinks` içinde (en fazla son 50). Sonra `watchCursor = { server, id }` kaydedilir.
  - `chrome.notifications.onClicked`: id `watchLinks`'te varsa `chrome.tabs.create({ url })` ve `chrome.notifications.clear(id)`.
  - Mesajlar (`chrome.runtime.onMessage`, `sendResponse` için `true` döner):
    - `{ type: "watch-status", url }` → `{ visible: boolean, watched: boolean, note: "noteStories" | "noteLogin" | null }`. `visible` = profil adresi + sunucu ayarlı + `GET /watch` başarılı. `note`: Instagram ve `cookies.instagram === false` → `"noteStories"`; X ve `cookies.x === false` → `"noteLogin"`.
    - `{ type: "watch-toggle", url }` → takipteyse `DELETE /watch/profiles/{id}`, değilse `POST /watch/profiles {url: profil_url}`; sonra yeni durum (aynı biçim) ya da `{ error: <mesaj> }`; hata olursa ayrıca mevcut `notify()` ile bilgisayar bildirimi.
    - `GET /watch` sonucu 30 sn önbellekte; toggle önbelleği boşaltır.
  - `chrome.action.onClicked` dinleyicisi kaldırılır (pencere açılacak).
  - Yeni metinler: `watchMore` ("ve $1 bildirim daha" / "and $1 more notifications", `placeholders` ile), `noteStories` ("Story'ler için sunucuda giriş gerekiyor" / "Stories need a login on the server"), `noteLogin` ("Bu hesap için sunucuda giriş gerekiyor" / "This account needs a login on the server").

- [ ] **Step 1: Failing tests** (`load()` taklidine `notifications`, `tabs`, gerçek benzeri `storage.local.get/set` ve sahte `fetch` eklenir)

```js
test("the toolbar icon no longer opens the settings", ...);          // listeners.icon tanımsız
test("first watch poll shows nothing and stores the cursor", ...);
test("new watch notifications are shown and their links kept", ...); // create çağrıları + watchLinks
test("clicking a watch notification opens its link after a restart", ...); // yeni load(), aynı storage → tabs.create(url)
test("a failed watch poll keeps the cursor", ...);                   // fetch 500 / throw
test("no polling when desktop notifications are off", ...);          // watchNotify:false → fetch çağrılmaz
test("watch-status matches a profile written differently", ...);      // GET /watch'ta x/mehmet; url https://twitter.com/Mehmet → watched:true
test("watch-status is hidden when the server is unreachable", ...);
test("watch-toggle adds and removes", ...);                          // POST sonra DELETE, önbellek boşalır
test("instagram without a watch cookie carries the stories note", ...);
```

- [ ] **Step 2:** `node --test tests/extension/background.test.js` → yeni testler FAIL.
- [ ] **Step 3:** `background.js` ve metinleri güncelle.
- [ ] **Step 4:** `node --test tests/extension/` → hepsi PASS (manifest.test.js'nin dil denetimi dahil).
- [ ] **Step 5:** Commit: `"Poll watch notifications and answer the watch button"`

---

### Task 6: Profil sayfasında takip düğmesi

**Files:**
- Create: `extension/content/watch-button.js`, `extension/content/watch-button.css`
- Modify: `extension/manifest.json` (Instagram, X, TikTok içerik betiği listelerine `lib/profile-link.js`, `content/watch-button.js`, CSS'e `content/watch-button.css`), `extension/_locales/*/messages.json`, `tests/extension/manifest.test.js` (dil denetiminin kaynak listesine `content/watch-button.js`, `popup.js`, `popup.html`)
- Test: `tests/extension/watch-button.test.js`

**Interfaces:**
- Consumes: `StashProfileLink.profileFromUrl`, `isSiteEnabled`, `siteOf`, arka plan mesajları (Task 5).
- Produces: saf karar fonksiyonu `watchButtonState(href: string, siteEnabled: boolean, status: {visible, watched, note} | null) -> { show: boolean, label: "watchFollow" | "watchFollowing" | "watchBusy", note: string | null }` (`globalThis.StashWatchButton`, `module.exports`). Betik: adres değişince (yöntem kurucunun) profilse arka plana `watch-status` sorar, düğmeyi `watchButtonState`'e göre çizer; tıklanınca `watchBusy`, `watch-toggle`, sonuç; hata olursa 2 sn `watchError`. Sabit konum: sağ alt köşe; mevcut indirme düğmesinin renkleri.
- Yeni metinler: `watchFollow` ("Takip et" / "Watch"), `watchFollowing` ("Takipte ✓" / "Watching ✓"), `watchBusy` ("…"), `watchError` ("Hata" / "Error").

- [ ] **Step 1: Failing tests**

```js
test("shown on a profile that is not watched", () => assert.deepEqual(watchButtonState("https://x.com/mehmet", true, { visible: true, watched: false, note: null }), { show: true, label: "watchFollow", note: null }));
test("watched profile says so and carries the note", ...);
test("hidden on post, reel, story and tweet pages", ...);   // ayse/p/X, reel/X, stories/ayse/1, x.com/m/status/1, tiktok @z/video/1
test("hidden when the site is switched off", ...);
test("hidden when the server did not answer", ...);         // status null veya visible:false
test("moving from a profile to a post hides it", ...);      // Review Focus 1: aynı status ile iki href
```

- [ ] **Step 2:** `node --test tests/extension/watch-button.test.js` → FAIL.
- [ ] **Step 3:** `watch-button.js`, CSS, manifest ve metinleri yaz.
- [ ] **Step 4:** `node --test tests/extension/` → PASS.
- [ ] **Step 5:** Commit: `"Add a watch button on profile pages"`

---

### Task 7: Takip listesi penceresi

**Files:**
- Create: `extension/popup.html`, `extension/popup.js`
- Modify: `extension/manifest.json` (`action.default_popup: "popup.html"`), `extension/_locales/*/messages.json`, `tests/extension/manifest.test.js` (adlandırılan dosyalara `action.default_popup` ve `popup.html`'deki `src`'ler)
- Test: `tests/extension/popup.test.js`

**Interfaces:**
- Consumes: `StashApi`, `GET /watch`, `POST /watch/profiles/{id}/{check|pause|resume}`, `DELETE /watch/profiles/{id}`.
- Produces: saf yardımcı `popupView(state: {settings, response?, error?}) -> { kind: "setup" | "error" | "empty" | "list", message?: string }` (`popup.js` içinde, `module.exports` ile test edilebilir). Liste satırı: `@ad · Platform` (profil linki, yeni sekme), her akış için `<Postlar|Story'ler>: <durum>`, son bulunan (tür + ne zaman), düğmeler `watchCheck`, `watchPause`/`watchResume`, `watchRemove` (silmede `confirm`). Altta `optionsLink` → `chrome.runtime.openOptionsPage()`. 30 sn'de bir yenileme. Metinler `textContent` ile; linkler yalnız `https://`.
- Yeni metinler (tr/en): `watchTitle`, `watchCheck`, `watchPause`, `watchResume`, `watchRemove`, `watchRemoveAsk`, `watchEmpty` ("Henüz takip edilen hesap yok. Bir profil sayfasında 'Takip et' düğmesine basın."), `watchSetup`, `optionsLink`, `watchPosts`, `watchStories`, `watchOk`, `watchLoginRequired`, `watchError2`, `watchWaiting`, `watchPaused`, `watchLastFound`, `watchNever`.

- [ ] **Step 1: Failing tests**

```js
test("no server address asks for setup", () => assert.equal(popupView({ settings: {} }).kind, "setup"));
test("an error is shown as text", ...);          // { error: "errAuth" } → kind error
test("empty list", ...);
test("profiles are listed", ...);
```

- [ ] **Step 2:** `node --test tests/extension/popup.test.js` → FAIL.
- [ ] **Step 3:** `popup.html`/`popup.js` yaz (ayarlar sayfasının koyu teması; genişlik ~360 px).
- [ ] **Step 4:** `node --test tests/extension/` → PASS.
- [ ] **Step 5:** Commit: `"Add the watch list popup"`

---

### Task 8: Ayarlar anahtarı, sürüm, README ve elle doğrulama

**Files:**
- Modify: `extension/options.html`, `extension/options.js`, `extension/manifest.json` (`version: "0.9.0"`), `extension/_locales/*/messages.json`, `README.md`
- Test: `tests/extension/manifest.test.js`

**Interfaces:**
- Consumes: `watchNotify`, `watchCursor` depo anahtarları (Task 5).
- Produces: Ayarlarda "Profil takibi" bölümü: `optWatch` başlığı, `optWatchNotify` anahtarı (mevcut iOS tarzı anahtar stili), `optWatchHint` açıklaması. Anahtar açılınca `watchCursor` silinir (kapalıyken birikenler bildirilmez).

- [ ] **Step 1: Failing test:** `manifest.test.js` içine `test("version is 0.9.0", () => assert.equal(json("manifest.json").version, "0.9.0"))`; dil denetimi `optWatch*` anahtarlarını görür.
- [ ] **Step 2:** `node --test tests/extension/manifest.test.js` → FAIL.
- [ ] **Step 3:** Ayarlar, sürüm ve metinleri yaz. README "Browser Extension" bölümüne kısa paragraf: düğme, pencere, bilgisayar bildirimleri (5 dk, tarayıcı açıkken, resimsiz, her tarayıcıda ayrı), eklentinin platformlara istek atmadığı. API tablosuna Task 3'te eklenen satır zaten var.
- [ ] **Step 4:** `node --test tests/extension/` ve `.venv/Scripts/python -m pytest -q` → PASS.
- [ ] **Step 5: Elle doğrulama.** Brave'de klasörden yüklenmiş eklenti ve çalışan bir StashNode (yerel test sunucusu ya da ev sunucusu):
  - `tiktok.com/@tiktok` → sağ altta "Takip et"; basınca "Takipte ✓"; sunucunun web sayfasında hesap görünür.
  - Bir TikTok videosunu açınca düğme kaybolur, profile dönünce geri gelir.
  - `instagram.com/<ad>/` → watch cookie yoksa "Story'ler için sunucuda giriş gerekiyor" notu.
  - Simgeye tıklayınca pencere; "Şimdi kontrol et", "Duraklat", "Sil" çalışır.
  - Bildirim: sunucuda bir içeriği elle `logged` olarak ekleyip (ör. test sunucusunda `WatchStore.add_items`) 5 dk içinde ya da arka plan konsolundan `pollWatch()` ile bildirimin geldiğini ve tıklanınca açıldığını gör.
  - Firefox'ta (varsa) aynı kontrol; yoksa bunu sonuçta açıkça belirt.
- [ ] **Step 6:** Commit: `"Add watch settings to the extension and bump to 0.9.0"`
