# StashNode

Ev sunucusunda Docker üzerinde çalışan, iOS Kestirmeler (Shortcuts) ile Instagram (Reels, gönderi/carousel, hikaye), X (video/fotoğraf/GIF gönderisi), TikTok (video/fotoğraf), Facebook (video, reel, tek fotoğraf) ve YouTube (tek video ve Shorts, en fazla 1080p) içeriklerini arka planda indirip Samba paylaşımına hazır `.mp4` / `.jpg` / `.gif` olarak kaydeden hafif medya indirici servisi.

## Özellikler

* **Tek Container, Düşük Kaynak Tüketimi:** Python (FastAPI + `yt-dlp` + `gallery-dl` + `ffmpeg` + SQLite). Harici veritabanı veya Redis gerektirmez; boşta ~50 MB RAM kullanır.
* **Anında Yanıt (Asenkron Kuyruk):** `POST /download` isteği URL'yi doğrulayıp kuyruğa alır ve milisaniyeler içinde `202 Accepted` döner; iOS Paylaşım ekranı beklemeden kapanır.
* **iOS & Samba Oynatma Garantisi:** `H.264 (avc1) + AAC + faststart` uyumlu `.mp4` çıktısı üretir. Kaynak VP9/AV1 ise `ffmpeg` otomatik dönüştürür; zaten uyumluysa CPU harcamadan hızlı kopyalar.
* **X GIF'leri:** X, GIF'leri sessiz MP4 olarak sunar; StashNode bunları `ffmpeg` ile döngülü `.gif` dosyasına çevirir (dosya MP4'ten çok daha büyük olur, 256 renkle sınırlıdır). Dönüştürme başarısız olursa `.mp4` olarak kaydeder.
* **Atomik Dosya Yazımı:** İndirmeler önce `data/tmp/` içinde tamamlanır, ardından Samba klasörüne atomik olarak taşınır; iOS'ta yarım dosya görünmez.
* **Tekrar İndirme Koruması (Deduplication):** Tracking parametrelerini (`?igsh=`, `?s=`, `?t=`, `utm_*`) temizleyip aynı videoyu tekrar indirmez. Dosyayı Samba üzerinden silerseniz yeniden indirmenize izin verir.
* **Cookie Hot-Reload:** `config/cookies/instagram.txt`, `x.txt` veya `facebook.txt` dosyalarını bıraktığınızda container'ı yeniden başlatmadan otomatik kullanır.

---

## Klasör Yapısı

```text
downloads/
  ├── instagram/
  │   ├── *.mp4 / *.jpg   # Reels ve gönderiler (Samba'ya açılacak klasör)
  │   └── stories/        # Instagram hikayeleri ve öne çıkanlar
  ├── x/                  # X video, fotoğraf ve GIF'leri
  ├── tiktok/             # TikTok video ve fotoğrafları
  └── facebook/           # Facebook video, reel ve fotoğrafları
config/
  └── cookies/            # İsteğe bağlı instagram.txt, x.txt, tiktok.txt ve facebook.txt (hikayeler için instagram.txt gerekir)
data/                     # SQLite iş geçmişi ve geçici çalışma alanı
```

---

## Kurulum (Ev Sunucusu / Docker)

1. Ortam dosyasını oluşturun:
   ```bash
   cp .env.example .env
   ```

2. Samba paylaşımınızdaki kullanıcı ile dosya izinlerinin eşleşmesi için sunucuda `id` komutunu çalıştırıp `PUID` ve `PGID` değerlerini `.env` dosyasına yazın (varsayılan `1000:1000`). İsterseniz `API_KEY` belirleyin.

3. Container'ı derleyip başlatın:
   ```bash
   docker compose up -d --build
   ```

4. Sağlıklı çalıştığını doğrulayın:
   ```bash
   curl http://localhost:8484/health
   ```

---

## Başka disklere indirme (Depo ve harici disk)

Başka bir diske indirmek için o diski container'a `/app/depo` veya `/app/diskler` olarak bağlayın, sonra istekte `folder` alanıyla seçin. Bu yollar indirme klasörünün dışındadır, böylece ana diskte boş `Depo` ve `Diskler` klasörleri oluşmaz:

| `folder` | Nereye iner |
| :--- | :--- |
| boş | Ana disk (`instagram/`, `x/`, `tiktok/`, `facebook/`) |
| `Depo` | `/depo/StashNode/` altında `instagram/`, `instagram/stories/`, `x/`, `tiktok/`, `facebook/` (Samba: **Depo → StashNode**) |
| `Diskler/<DiskAdi>` | `/mnt/nextloom/<DiskAdi>/` altında aynı yapı |
| `Depo/videolar` (alt klasör) | Platforma ayrılmadan doğrudan `/depo/StashNode/videolar` |

### Sunucu tarafı (bir kez)

1. Depo klasörünü, container'ın kullanacağı kullanıcıyla (`sudo` olmadan) oluşturun. Docker kendisi oluşturursa sahibi `root` olur ve yazılamaz:
   ```bash
   mkdir -p /depo/StashNode
   ```
2. `docker-compose.yml` içindeki `volumes` listesine ekleyin (NextLoom kurulumunda dosya `~/nextloom/services/apps/stashnode/docker-compose.yml`):
   ```yaml
         - /depo/StashNode:/app/depo
         - /mnt/nextloom:/app/diskler:rslave
   ```
   `rslave`, sonradan takılan diskin container yeniden başlatılmadan görünmesini sağlar.
3. Yeniden oluşturun:
   ```bash
   cd ~/nextloom/services/apps/stashnode && docker compose -p hlapp-stashnode up -d
   ```

> Eski satırları (`/app/downloads/Depo`, `/app/downloads/Diskler`) kullanıyorsanız yenileriyle değiştirip container'ı yeniden oluşturun, sonra ana indirme klasöründe kalan **boş** `Depo` ve `Diskler` klasörlerini `rmdir` ile silin.

> NextLoom panelinden StashNode'u **yeniden kurarsanız** bu dosya baştan yazılır; iki satırı tekrar ekleyin.

### Harici disk

Diski sunucuya takıp NextLoom panelinin disk ekranından ekleyin; panel onu `/mnt/nextloom/<DiskAdi>` altına bağlar. Çıkarmadan önce panelden kaldırın. `ext4` diskte yazma izni yoksa diski eklerken panelin sahiplik seçeneğini açın.

Klasör adlarında Türkçe harfler ve boşluklar sadeleştirilir, baştaki ve sondaki `_ - .` silinir; diske ad verirken yalnızca İngilizce harf ve rakam kullanın.

---

## Web Arayüzü (PC ve her tarayıcı)

StashNode adresini tarayıcıda açın. **İndir** sekmesine bağlantıyı yapıştırın, isterseniz klasör yazın. Sayfa sonucu takip eder, son indirmeleri listeler ve başarısız olanlar için **Tekrar dene** düğmesi sunar. Dosyalar tarayıcıyı kullandığınız cihaza değil, sunucudaki indirme klasörüne kaydedilir. `API_KEY` tanımlıysa sayfa anahtarı sorar.

**Adres veya port değişirse:** Sayfadaki adresler sayfayı açtığınız adresten üretildiği için kendiliğinden güncellenir. Telefondaki kestirmeler, yer imleri ve bu dosyadaki örnekler güncellenmez; elle değiştirin.

---

## Android

1. Adres `https` ise sunucunun kök sertifikasını **CA sertifikası** olarak yükleyin.
2. En kolay yol: web arayüzünü Chrome'da açıp **⋮ → Ana ekrana ekle** deyin, kopyaladığınız bağlantıyı yapıştırın.
3. Paylaş menüsünden tek dokunuş için **HTTP Shortcuts** uygulaması kullanılabilir; adımlar ana sayfadaki **Android** sekmesindedir (henüz bir cihazda denenmedi).

---

## Tarayıcı Eklentisi (Brave / Chrome / Firefox)

Instagram, YouTube, X, TikTok ve Facebook'ta videonun veya fotoğrafın üstüne gelince indirme düğmesi çıkar; dosya bu bilgisayarın `İndirilenler/StashNode/` klasörüne iner. İndirmeyi sunucu yapar; dosya bilgisayara tamamen inince sunucudaki kopya silinir. Sunucuda önceden olan (Kestirme veya web sayfasıyla indirilmiş) dosyalara dokunulmaz. İndirme yarıda kalır veya hata verirse kopya sunucuda durur. Ayar sayfasındaki anahtarlarla düğme her site için ayrı ayrı kapatılabilir.

**Brave / Chrome**

1. `brave://extensions` (Chrome'da `chrome://extensions`) sayfasını açın, **Geliştirici modu**nu açın.
2. **Paketlenmemiş öğe yükle** → bu depodaki `extension` klasörünü seçin.
3. Eklentinin **Ayrıntılar → Uzantı seçenekleri** sayfasına sunucu adresini (ve varsa API anahtarını) yazıp **Bağlantıyı dene** deyin. Kendinden imzalı sertifikada kök sertifika Windows'a yüklenmiş olmalıdır.
4. Açık olan site sekmelerini yenileyin.

**Firefox (128 ve üzeri)**

1. `about:debugging#/runtime/this-firefox` → **Geçici Eklenti Yükle** → `extension/manifest.json` dosyasını seçin.
2. `about:addons` → StashNode → **Tercihler** sayfasında sunucu adresini yazın.
3. Geçici eklenti Firefox kapanınca silinir. Kalıcı kurulum için eklentiyi Mozilla hesabınızla "listelenmeyen" olarak imzalatmanız gerekir ([addons.mozilla.org](https://addons.mozilla.org/developers/)).

Facebook ve TikTok'ta bağlantısı sayfada bulunamayan gönderide düğme çıkmaz; gönderiyi kendi sayfasında açın. Giriş isteyen içerikler için sunucuda ilgili `config/cookies/` dosyası gerekir (`instagram.txt`, `x.txt`, `tiktok.txt`, `facebook.txt`, `youtube.txt`).

Düğme çıkmayan yerde gönderi bağlantısına sağ tıklayıp **StashNode ile indir** deyin; araç çubuğu ikonu ayar sayfasını açar. Kaydırmalı gönderide düğme yalnızca ekrandaki fotoğrafı veya videoyu indirir; gönderinin tamamı için gönderinin tarih bağlantısına sağ tıklayın. Ekrandaki dosya belirlenemezse tamamı iner. Hikayeler ve gizli hesaplar için tarayıcıdaki oturumunuz kullanılmaz; sunucuda `config/cookies/instagram.txt` gerekir.

---

## iOS Kestirme (Shortcuts) Kurulumu — Adım Adım Detaylı Rehber

> Kısa rehber (iPhone, Android, PC) ve kopyalanabilir sunucu adresi, StashNode ana sayfasında (`GET /`) da bulunur.

### Önce: Hangi adres ve port?

| Kurulum şekli | Telefonda kullanılacak adres |
| :--- | :--- |
| Doğrudan `docker compose` (bu depodaki dosya) | `http://<SUNUCU_IP>:8484` (`PORT` ile değiştirilebilir) |
| Panel veya ters vekil (ör. NextLoom + Caddy) arkasında | Panelin verdiği HTTPS adresi ve portu, ör. `https://<SUNUCU_IP>:18203` |

Panel kurulumunda `docker ps` çıktısındaki `127.0.0.1:...->8484` portu yalnızca sunucunun içinden erişilebilir; telefonda onu kullanmayın. Aşağıdaki örneklerde kendi adresinizi yazın.

**HTTPS sertifikası:** Sunucu kendi imzaladığı bir sertifika kullanıyorsa, önce kök sertifikayı iPhone'a yükleyin (**Ayarlar → Genel → VPN ve Aygıt Yönetimi**), sonra **Ayarlar → Genel → Hakkında → Sertifika Güven Ayarları** bölümünde güvenin. NextLoom panelinde sertifika **Cihaza sertifika kur (Android / iPhone)** kartından indirilir. Bu yapılmazsa kestirme SSL hatası verir.

Aşağıdaki adımlar **iPhone Shortcuts (Kestirmeler)** uygulamasının **İngilizce** arayüzüne göre, sıfırdan ve en ince ayrıntısına kadar anlatılmıştır.

**Eylem sırası** (iPhone ekran görüntüleri; disk seçmeli kestirmeden menü bölümü çıkarılarak hazırlandı)**:**

<img src="app/assets/guide/kestirme-normal.png" alt="Normal kestirme eylem sırası" width="360">

### Aşama 1: Kestirmeyi Oluştur ve Paylaşım Menüsünü Aç

1. iPhone'da **Shortcuts** uygulamasını açın.
2. Sağ üst köşedeki **`+`** (Artı) butonuna dokunun.
3. Ekranın en üstünde yazan **"New Shortcut"** adına dokunun → **Rename** seçin → adını **`StashNode`** yapın ve **Done** deyin.
4. Ekranın altındaki (veya üstündeki) **`ⓘ`** (Bilgi / Info) simgesine dokunun.
5. **Show in Share Sheet** (Paylaşım Sayfasında Göster) anahtarını **açık (yeşil)** konuma getirin.
6. Hemen altında beliren **Receive** (Alınacak Türler) satırına dokunun:
   - Yalnızca **URLs** ve **Text** açık kalsın, diğerlerini kapatabilirsiniz.
   - Sağ üstten **Done** diyerek çıkın.

### Aşama 2: Linki Hem Paylaşımdan Hem Panodan Alacak Yapıyı Kur

Bu yapı sayesinde kestirme **iki şekilde de** çalışır:
- Instagram / X / Facebook uygulamasında **Paylaş → StashNode** dediğinizde linki doğrudan alır.
- TikTok'u Safari'den kullanıyorsanız **Paylaş → Bağlantıyı Kopyala** dedikten sonra ana ekrandaki StashNode ikonuna bastığınızda linki **panodan (Clipboard)** alır.

1. Alttaki arama kutusuna (**Search Actions**) dokunun, **`If`** yazın ve çıkan **If** eylemine dokunarak ekleyin.
2. Eklenen **If** satırındaki gri **`Input`** (veya `Condition`) alanına dokunun:
   - Açılan listeden **`Shortcut Input`** seçin.
   - Yanındaki koşula dokunun ve **`does not have any value`** seçin.
   - *(Anlamı: "Eğer paylaşım menüsünden link gelmediyse, yani kestirmeyi ana ekrandan doğrudan açtıysam...")*
3. Şimdi **`If`** ile **`Otherwise`** arasına bir eylem ekleyeceğiz:
   - Arama kutusuna **`Get Clipboard`** yazıp ekleyin.
   - Eklenen **Get Clipboard** kutucuğunu parmağınızla basılı tutup sürükleyerek **`If`** satırının hemen altına (yani `If` ile `Otherwise` arasına) bırakın.
4. Şimdi **`Otherwise`** ile **`End If`** arasına bir eylem ekleyeceğiz:
   - Arama kutusuna **`Text`** yazıp ekleyin.
   - Eklenen **Text** kutucuğunu sürükleyip **`Otherwise`** ile **`End If`** arasına bırakın.
   - **Text** kutusunun içine dokunun → klavyenin üstündeki değişken çubuğundan **`Shortcut Input`** seçin → **Done** deyin.

### Aşama 3: Sunucuya İstek Gönder (`Get Contents of URL`)

1. Arama kutusuna **`Get Contents of URL`** yazın ve ekleyin (**`End If`** satırının altında olduğundan emin olun).
2. Eklenen kutudaki **`URL`** yazan mavi alana dokunun ve sunucu adresinizi yazın (sonunda **`?wait=true`** olmasına dikkat edin):
   ```text
   <SUNUCU_ADRESI>/download?wait=true
   ```
   `<SUNUCU_ADRESI>` yukarıdaki tablodaki adrestir, `http://` veya `https://` dahil. *(Örnekler: `http://192.168.1.100:8484`, panel arkasında `https://192.168.1.100:18203`.)*

   > **"Conversion" hatası alırsanız:** sunucudan beklenen yanıt gelmemiştir. `https`/`http` kısmını ve portu kontrol edin.
3. Aynı kutudaki sağ tarafta bulunan küçük **`⌄`** (aşağı ok) simgesine dokunarak detayları açın:
   - **Method:** Dokunun ve **`POST`** seçin.
   - **Headers:** Eğer sunucunuzda `.env` içinde `API_KEY` tanımladıysanız açıp `Add new header` deyin (`Key`: `X-API-Key`, `Text`: `<API_KEY_DEGERINIZ>`). `API_KEY` kullanmıyorsanız burayı boş bırakın.
   - **Request Body:** Dokunun ve **`JSON`** seçin.
4. **JSON Alanını Ayarlama (En Önemli Kısım):**
   - **`+ Add new field`** yazısına dokunun → **`Text`** seçin.
   - Bu size **tek bir satır** açacaktır; bu satırın **sol** ve **sağ** tarafı vardır:
     - **Sol tarafa** (`Key` yazan yere) dokunun ve küçük harflerle **`url`** yazın.
     - **Sağ tarafa** (`Text` yazan yere) dokunun → klavyenin üstündeki değişkenlerden **`If Result`** seçin.
   - **Dikkat:** `Key` ve `Text` iki ayrı satır olmamalıdır! Tek satırda solda `url`, sağda `If Result` görünmelidir.

*(Hep aynı klasöre indirmek isterseniz: JSON'a `+ Add new field` → `Text` ile ikinci bir satır ekleyip soluna `folder`, sağına örneğin `Depo` yazın. Her seferinde seçmek için aşağıdaki bölüme bakın.)*

### İsteğe bağlı: İndirirken disk ve klasör seçme

<img src="app/assets/guide/kestirme-disk-secmeli.png" alt="Disk seçmeli kestirme eylem sırası" width="360">

*(Görsel, iPhone ekran görüntülerinden hazırlandı; görüntüde Prompt boş ve harici disk seçeneği yok. Menü adları iOS sürümüne göre farklı olabilir, harici disk seçeneği cihazda denenmedi. Önce yukarıdaki "Başka disklere indirme" kurulumu yapılmış olmalı.)*

1. **`End If`** ile **`Get Contents of URL`** arasına **`Choose from Menu`** eylemini ekleyin.
2. **Prompt** alanına `Nereye?` yazın; seçenekleri `Ana disk`, `Depo`, `Harici disk` yapın.
3. Her seçeneğin altına bir **`Text`** eylemi koyun:
   - `Ana disk`: boş bırakın.
   - `Depo`: `Depo`
   - `Harici disk`: `Diskler/<DiskAdi>` (harici disk yoksa bu seçeneği eklemeyin).
4. **`Get Contents of URL`** içindeki JSON'da **`+ Add new field`** → **`Text`**: sola `folder`, sağa klavyenin üstünden **`Menu Result`** seçin. `url` satırı `If Result` olarak kalır.

Elle yazmak isterseniz menü yerine **`Ask for Input`** kullanıp `folder` alanında **`Provided Input`** seçin.

### Aşama 4: İndirme Sonucunu Ekranda Bildirim Olarak Göster

1. Arama kutusuna **`Get Dictionary Value`** yazıp ekleyin (**`Get Contents of URL`** altında olmalı):
   - **Get:** `Value` olarak bırakın.
   - **`Key`** yazan yere dokunun ve küçük harfle **`message`** yazın.
   - **`Dictionary`** yazan yere dokunun ve **`Contents of URL`** seçin.
2. Arama kutusuna **`Show Notification`** yazıp ekleyin:
   - İçindeki metin alanına dokunun ve **`Dictionary Value`** seçin.
   - *(Not: Eğer üstten düşen bildirim görünmezse iPhone `Settings → Notifications → Shortcuts` ayarını açın. Ya da `Show Notification` yerine **`Show Alert`** eylemini kullanıp içindeki `Show Cancel Button` seçeneğini kapatırsanız sonuç her zaman ekranın ortasında pencere olarak çıkar.)*

### Aşama 5: Ana Ekrana Ekleme ve Kullanım

1. Ekranın altındaki **`ⓘ`** (Bilgi) simgesine dokunun → **Add to Home Screen** seçip ana ekranınıza ekleyin.
2. **Kullanım:**
   - **Instagram / X / Facebook:** Gönderide **Paylaş (Share)** → **StashNode** seçin.
   - **TikTok (Safari'den):** Videonun üzerindeki **Paylaş → Bağlantıyı Kopyala (Copy Link)** butonuna basın → Ana ekrandaki **StashNode** ikonuna dokunun.
   - Birkaç saniye içinde ekranda `"İndirildi: ..."` veya hata varsa `"İndirilemedi: ..."` bildirimi görünecektir.

> **Ev dışındayken kullanım:** Sunucu internete açık olmadığından mobil verideyken iPhone'da ev ağınıza bağlı **WireGuard** veya **Tailscale** VPN'i açtığınızda aynı kestirme sorunsuz çalışır.

---

## Facebook

Desteklenen bağlantılar: reel, `watch` ve sayfa videoları, video içeren gönderiler, tek fotoğraf ve paylaşım bağlantıları (`/share/...`, `fb.watch`). Hikayeler ve albümün tamamı desteklenmez; fotoğraflı bir gönderide fotoğrafı açıp onun bağlantısını gönderin. Herkese açık olmayan içerikler için `config/cookies/facebook.txt` gerekir.

---

## Cookie Ekleme (Instagram / X / Facebook Hata Verirse)

Instagram anonim sunucu isteklerini engelleyebilir veya X'te yaş sınırlı içerikler oturum isteyebilir.

1. Güvenlik için **ikincil/yan bir hesap** ile tarayıcıda giriş yapıp Netscape formatında `cookies.txt` dışa aktaran bir eklenti (ör. *Get cookies.txt LOCALLY*) ile cookie dosyasını alın.
2. Dosyayı sunucudaki şu konuma koyun (container restart gerekmez):
   * `config/cookies/instagram.txt`
   * `config/cookies/x.txt`
   * `config/cookies/facebook.txt`
3. Başarısız olmuş bir işi tekrar tetiklemek için:
   ```bash
   curl -X POST http://localhost:8484/jobs/<JOB_ID>/retry
   ```

---

## API Özeti

`.env` içinde `API_KEY` tanımlıysa `/health` dışındaki tüm uçlarda `X-API-Key: <KEY>` veya `Authorization: Bearer <KEY>` başlığı gerekir.

| Metod & Yol | Açıklama |
| :--- | :--- |
| `GET /` | Web arayüzü, kurulum rehberi ve ikon (`/icon.png`, `/favicon.ico`) |
| `GET /health` | Servis durumu, `yt-dlp` sürümü, kuyruk boyutu ve cookie durumu |
| `POST /download` | `{"url": "..."}` gövdesiyle videoyu kuyruğa alır (`202` veya mevcutsa `200`) |
| `POST /jobs/{id}/pause` · `resume` · `cancel` | Bitmemiş bir işi duraklatır, sürdürür veya iptal eder (duraklatma yarım dosyayı saklar) |
| `POST /download?wait=true` | İndirme bitene kadar bekleyip sonucu döner (hata ayıklama için kullanışlı) |
| `GET /jobs?limit=20&status=failed` | Son iş kayıtlarını ve varsa hata mesajlarını listeler |
| `GET /jobs/{job_id}` | Tek bir işin detayını döner |
| `GET /jobs/{job_id}/files/{sıra}` | İnen dosyayı istemciye gönderir (sıra 0'dan başlar; tarayıcı eklentisi kullanır) |
| `POST /jobs/{job_id}/discard` | `"temporary": true` ile istenmiş, tamamlanmış işin dosyalarını ve kaydını siler; diğer işlere dokunmaz |
| `POST /jobs/{job_id}/retry` | Başarısız/tamamlanmış işi yeniden kuyruğa alır |

## Sürüm ve build numarası

Ana sayfada başlığın yanında ve altında, `/health` ve `/docs` içinde görünür. Sürüm `app/version.py` dosyasındaki `VERSION` değeridir; build numarası git commit sayısıdır. Sunucuya `.git` gitmediği için numara pakete `app/BUILD` dosyasıyla eklenir; elle `docker build` yaparsanız build `dev` görünür.

## `yt-dlp` Güncelleme

Instagram ve X zaman zaman API değişikliği yapabildiğinden indirici arızalanırsa image'ı yeniden derlemeniz yeterlidir:

```bash
docker compose build --no-cache && docker compose up -d
```
