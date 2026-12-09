# Tarayıcı Eklentisi, 1. Aşama (Instagram) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Brave'de Instagram videosu veya fotoğrafı üstündeki düğmeye basınca dosyanın bilgisayara inmesi.

**Architecture:** Sunucuya tek bir dosya indirme ucu eklenir. Manifest V3 eklentisi bağlantıyı `POST /download` ile gönderir, işi `GET /jobs/{id}` ile izler, dosyaları tarayıcının indirme API'siyle çeker. Mantık `chrome.*` bağımsız `lib/` dosyalarında durur ve Node ile test edilir.

**Tech Stack:** FastAPI, pytest; Manifest V3, düz JavaScript, `node --test` (Node 22+). Derleme adımı ve npm paketi yok.

**Spec:** `docs/superpowers/specs/2026-12-08-tarayici-eklentisi-design.md` (bu plan yalnızca "Sıra" bölümünün 1. maddesi; X, TikTok, Facebook, YouTube, Firefox ayrı planlar).

## Global Constraints

- Mevcut uçların, Kestirmenin ve web sayfasının davranışı değişmez. CORS eklenmez.
- Dosyalar `İndirilenler/StashNode/` altına iner.
- Bağlantı kesin bulunamazsa düğme gösterilmez; yanlış bağlantı gönderilmez.
- API anahtarı hiçbir zaman adrese (URL) yazılmaz.
- Eklenti metinleri Türkçe ve İngilizce (`_locales`, `default_locale: "tr"`).
- İstekler yalnızca eklentinin arka planından yapılır; içerik betiği sunucuya istek atmaz.
- `deploy.ps1` ve `desktop.ini` commit edilmez.
- Dal: `depo-disk-secimi` üzerinden `tarayici-eklentisi` (`master` geridedir). İlk commit tasarım ve plan belgeleridir.
- Test ortamı: `python -m venv .venv`, sonra `.venv/Scripts/pip install -r requirements-dev.txt`.

## Review Focus

1. Akışta, reels'te veya hikayede yandaki videonun üstüne gelince: o gönderinin bağlantısı veya hiçbir şey; asla başkasınınki (Görev 2).
2. Tarayıcı arka planı iş bitmeden durdurunca: sonraki uyanışta dosya yine iner, bir kez (Görev 3).
3. Aynı gönderide düğmeye iki kez basınca: tek takım dosya iner (Görev 3).
4. Sunucuya geçici olarak ulaşılamayınca: iş kaybolmaz; gönderme anında ulaşılamazsa açık hata (Görev 3).
5. Yanlış API anahtarı veya silinmiş dosya: sessiz kalmaz, bildirim çıkar (Görev 3, 4).

---

### Task 1: Dosya indirme ucu

**Files:**
- Modify: `app/main.py` (`get_job` ucunun altı)
- Test: `tests/test_api.py`
- Modify: `README.md` ("API Özeti" tablosu)

**Interfaces:**
- Produces: `GET /jobs/{job_id}/files/{index}` → dosya (`Content-Disposition: attachment; filename="<ad>"`), `index` 0'dan başlar.

- [ ] **Step 1: Failing testleri yaz** (mevcut `FakeDownloader` ve `_make_settings` ile)

```python
def test_job_file_is_served_with_api_key(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, api_key="secret")
    app = create_app(settings=settings, downloader=FakeDownloader(settings))  # type: ignore[arg-type]
    auth = {"X-API-Key": "secret"}
    with TestClient(app) as client:
        job = client.post("/download?wait=true", headers=auth,
                          json={"url": "https://www.instagram.com/reel/C8abc/"}).json()
        url = f"/jobs/{job['job_id']}/files/0"

        assert client.get(url).status_code == 401
        res = client.get(url, headers=auth)
        assert res.status_code == 200
        assert res.content == b"fake-mp4-data"
        assert res.headers["content-disposition"] == f'attachment; filename="2026-12-02_creator_{job["job_id"]}.mp4"'

        for missing in (f"/jobs/{job['job_id']}/files/1", f"/jobs/{job['job_id']}/files/-1", "/jobs/999/files/0"):
            assert client.get(missing, headers=auth).status_code == 404

        (settings.downloads_dir / job["file_path"]).unlink()
        assert client.get(url, headers=auth).status_code == 404
```

Ayrıca `test_job_file_on_extra_disk_is_served`: `_make_disk_settings` ile `folder="Depo"` indir, `/files/0` → `200`.

- [ ] **Step 2:** `.venv/Scripts/python -m pytest tests/test_api.py -k job_file -v` → FAIL (404).
- [ ] **Step 3:** `get_job_file(request: Request, job_id: int, index: int) -> FileResponse` ucunu `_require_api_key` ile ekle. İş yok, `status != "completed"`, `index` aralık dışı (negatif dahil) veya dosya yoksa `404`. Yol `cfg.resolve_download_path(...)` ile çözülür. README tablosuna satırı ekle.
- [ ] **Step 4:** `.venv/Scripts/python -m pytest -q` → hepsi PASS.
- [ ] **Step 5:** Commit: `Serve downloaded job files over the API`

### Task 2: Instagram bağlantısını bulma

**Files:**
- Create: `extension/lib/instagram-link.js`
- Test: `tests/extension/instagram-link.test.js`

**Interfaces:**
- Produces: `findInstagramLink(ctx) -> string | null`, `ctx = {pageUrl: string, linkHref: string|null, inArticle: boolean, timeHrefs: string[], coversCenterX: boolean, coversCenterY: boolean}`. `linkHref`: medyayı saran en yakın `<a>`; `timeHrefs`: medyanın `<article>`'ı içinde `<time>` taşıyan bağlantılar; `coversCenter*`: medya dikdörtgeni görünüm ortasını o eksende kapsıyor.
- Dosya hem içerik betiği hem Node modülü: `globalThis.findInstagramLink` atar; `module` tanımlıysa export eder.

Kurallar, sırayla:
1. `linkHref` bir gönderi bağlantısıysa (`/p|reel|reels|tv/KOD` veya `/kullanıcı/p|reel/KOD`, `/reels/audio/` hariç) o.
2. `inArticle` ve `timeHrefs` içinde gönderi kodu varsa: tek farklı kod → o; birden fazla → `null`.
3. Değilse `pageUrl`: gönderi sayfası → o (`/reels/` yolunda ayrıca `coversCenterY` şart); `/stories/kullanıcı/<rakam>` veya `/stories/highlights/<rakam>` → o (her iki `coversCenter` şart); diğerleri → `null`.

Çıktı biçimi: `https://www.instagram.com/p/KOD/`, `.../reel/KOD/` (`reels` → `reel`), `.../stories/kullanıcı/ID/`; sorgu parametresi yok.

- [ ] **Step 1: Failing testleri yaz.** `const IG = "https://www.instagram.com"`, varsayılan `ctx`: `{linkHref: null, inArticle: false, timeHrefs: [], coversCenterX: true, coversCenterY: true}`.

| Test | Girdi (varsayılandan farkı) | Beklenen |
| :--- | :--- | :--- |
| grid thumbnail beats page url | `pageUrl: IG+"/p/AAA/"`, `linkHref: "/p/BBB/"` | `IG+"/p/BBB/"` |
| feed post uses timestamp link | `pageUrl: IG+"/"`, `inArticle`, `timeHrefs: ["/p/AAA/", "/p/AAA/c/123/"]` | `IG+"/p/AAA/"` |
| ambiguous article gives null | `pageUrl: IG+"/"`, `inArticle`, `timeHrefs: ["/p/AAA/","/p/BBB/"]` | `null` |
| feed without permalink gives null | `pageUrl: IG+"/"`, `inArticle` | `null` |
| reels page, centered | `pageUrl: IG+"/reels/CCC/?igsh=x"` | `IG+"/reel/CCC/"` |
| reels page, neighbor video | aynı, `coversCenterY: false` | `null` |
| story with id | `pageUrl: IG+"/stories/ali/123/"` | aynısı |
| story without id gives null | `pageUrl: IG+"/stories/ali/"` | `null` |
| neighbor story preview | story with id, `coversCenterX: false` | `null` |
| audio page gives null | `pageUrl: IG+"/reels/audio/55/"` | `null` |

- [ ] **Step 2:** `node --test "tests/extension/*.test.js"` → FAIL (modül yok).
- [ ] **Step 3:** Fonksiyonu yaz.
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** Commit: `Find the Instagram post link for a hovered media element`

### Task 3: Sunucu istemcisi ve iş takibi

**Files:**
- Create: `extension/lib/api.js`, `extension/lib/tracker.js`
- Test: `tests/extension/api.test.js`, `tests/extension/tracker.test.js`

**Interfaces:**
- `api.js` (global `StashApi`, Node'da export):
  - `normalizeServerUrl(text) -> string|null` (sondaki `/` atılır; `http`/`https` değilse `null`)
  - `originPattern(serverUrl) -> string` (portsuz: `https://192.168.1.100:18203` → `https://192.168.1.100/*`)
  - `authHeaders(apiKey) -> object` (boşsa `{}`, doluysa `{"X-API-Key": apiKey}`)
  - `fileUrl(serverUrl, jobId, index) -> string`
- `tracker.js` (global `StashTracker`, Node'da export): `createTracker({fetch, store, download, report, now})`
  - `store`: `{get(): Promise<{settings, pending}>, setPending(pending): Promise<void>}`; `settings = {serverUrl, apiKey}`, `pending = {[jobId]: {url, tabId, startedAt}}`
  - `download({url, filename, headers}) -> Promise<void>`
  - `report({url, tabId, state, errorKey, detail})`, `state`: `"downloading"|"done"|"error"`
  - `submit(url, tabId) -> Promise<void>`
  - `pollOnce() -> Promise<number>` (kalan iş sayısı; eşzamanlı çağrılar aynı turu paylaşır)
- `errorKey` değerleri: `errNoSettings`, `errUnreachable`, `errAuth`, `errRejected` (`detail` = sunucunun `detail`'i), `errFailed` (`detail` = `error_message`), `errTimeout`.

Davranış: `submit` `POST /download` yapar (`wait` yok), `job_id`'yi `pending`'e yazar, `downloading` bildirir. `pollOnce` her iş için `GET /jobs/{id}`: `completed` → önce `pending`'den çıkarıp sonra her `file_paths[i]` için `download({url: fileUrl(...), filename: "StashNode/<dosya adı>", headers})`, `done`; `failed` → `errFailed`; `401` → `errAuth`; `404` → `errFailed`; ağ hatası veya `5xx` → bekle; `startedAt`'ten 30 dakika geçtiyse `errTimeout` ve çıkar.

- [ ] **Step 1: Failing testleri yaz.** Sahte `fetch`/`store`/`download` ile:

| Test | Beklenen |
| :--- | :--- |
| api helpers | `normalizeServerUrl(" https://h:1/ ") === "https://h:1"`, `normalizeServerUrl("h:1") === null`, `originPattern` ve `authHeaders` yukarıdaki örnekler |
| completed carousel downloads every file | 2 `file_paths` → 2 `download`, `filename` `StashNode/a.jpg`, `StashNode/b.mp4`, başlıkta anahtar, URL'de anahtar yok |
| double submit downloads once | sunucu iki kez aynı `job_id` → dosya sayısı kadar `download` |
| overlapping polls download once | `Promise.all([pollOnce(), pollOnce()])` → bir kez |
| new tracker resumes pending job | ikinci `createTracker`, aynı `store` → indirir |
| unreachable on submit | `fetch` throw → `errUnreachable`, `pending` boş |
| unreachable while polling keeps job | `pollOnce() === 1`, hata bildirimi yok |
| wrong key | `401` → `errAuth` |
| rejected url | `400 {detail:"x"}` → `errRejected`, `detail: "x"` |
| failed job | `errFailed`, `detail = error_message` |
| old job times out | `now` 31 dk sonra, hâlâ `downloading` → `errTimeout`, `pending` boş |
| missing settings | `errNoSettings`, `fetch` çağrılmaz |

- [ ] **Step 2:** `node --test "tests/extension/*.test.js"` → FAIL.
- [ ] **Step 3:** İki dosyayı yaz.
- [ ] **Step 4:** Aynı komut → PASS.
- [ ] **Step 5:** Commit: `Add the extension's server client and job tracker`

### Task 4: Eklentinin Brave'de çalışan hali

**Files:**
- Create: `extension/manifest.json`, `extension/background.js`, `extension/options.html`, `extension/options.js`, `extension/content/button.js`, `extension/content/button.css`, `extension/content/instagram.js`, `extension/_locales/tr/messages.json`, `extension/_locales/en/messages.json`, `extension/icons/{16,48,128}.png`
- Modify: `README.md` (yeni "Tarayıcı Eklentisi" bölümü)
- Test: `tests/extension/manifest.test.js`

**Interfaces:**
- Consumes: Görev 2 ve 3'teki `findInstagramLink`, `StashApi`, `StashTracker`.
- Mesajlar: içerik → arka plan `{type: "download", url}`; arka plan → sekme `{type: "state", url, state}`.
- `button.js`: `startStashButton(findLink)`; `findLink(mediaElement) -> string|null`. Sonraki siteler yalnızca kendi `findLink`'ini yazar.

Kararlar:
- Manifest: `version "0.1.0"`; `permissions`: `storage, downloads, notifications, contextMenus, alarms, activeTab`; `optional_host_permissions`: `http://*/*, https://*/*`; içerik betiği yalnızca `https://www.instagram.com/*`; `background.service_worker`. Firefox anahtarları 6. aşamada.
- Arka plan: iş varken 2 saniyede bir `pollOnce`; ayrıca 0,5 dakikalık `alarms` uyandırır, iş kalmayınca alarm silinir. İndirme API'si hatayı sonradan verdiği için `downloads.onChanged` `interrupted` durumunda bildirim gösterilir (kendi indirme kimlikleri `storage`'da).
- Sağ tık menüsü (`link` ve `page` bağlamı) ve araç çubuğu ikonu aynı `submit`'i çağırır.
- Ayar sayfası: Kaydet düğmesi önce `chrome.permissions.request` çağırır (kullanıcı tıklaması içinde olmalı), reddedilirse kaydetmez. "Bağlantıyı dene": `/health`, ardından anahtarla `GET /jobs?limit=1` (yanlış anahtar ayrıca söylenir).
- Düğme: tek, `position: fixed` bir öğe. Instagram videonun üstüne katman koyduğu için medya `mousemove` + `document.elementsFromPoint` ile bulunur; yalnızca en az 200×200 piksel `video`/`img`. Tıklama sayfaya yayılmaz.

- [ ] **Step 1: Failing testi yaz:** `manifest.json` ayrıştırılır; içinde adı geçen her dosya vardır; `tr` ve `en` mesaj anahtarları aynıdır ve Görev 3'teki her `errorKey`'i içerir.
- [ ] **Step 2:** `node --test "tests/extension/*.test.js"` → FAIL.
- [ ] **Step 3:** Dosyaları yaz. İkonlar `app/assets/icon.png`'den küçültülür. README: kurulum (`brave://extensions` → Geliştirici modu → Paketlenmemiş öğe yükle → `extension/`), ayarlar, Instagram cookie notu.
- [ ] **Step 4:** Testler → PASS. `node --check` her `.js` için hatasız.
- [ ] **Step 5:** Commit: `Add the browser extension with Instagram download button`
- [ ] **Step 6: Gerçek tarayıcıda deneme (kullanıcıyla).** Sunucuya yükleme (`.\deploy.ps1`) kullanıcının onayıyla. Kontrol listesi: sertifikalı adrese bağlantı denemesi; akış, tek gönderi, reel, kaydırmalı gönderi, hikaye, profil ızgarası; sağ tık; dosyanın `İndirilenler/StashNode/` altında açılması; ikinci basışta yeniden inmesi.
  - İndirme `SERVER_UNAUTHORIZED` ile kesilirse (API anahtarı başlığı gönderilemiyor) dur: spec'teki kısa ömürlü indirme anahtarı için ek görev yazılır.
