# StashNode eklentisinde profil takibi — tasarım

Tarih: 2026-12-22 · Durum: onaylandı 2026-12-22 (inceleyici sorularından sonra üç karar eklendi, "benim kararım" diye işaretli)

Bu doküman, sunucudaki profil takibini (`docs/superpowers/specs/2026-12-21-profil-takibi-design.md`) tarayıcı eklentisinden kullanılır hale getirir. Sunucu tarafındaki kurallar (kontrol sıklığı, cookie'ler, bildirim kuralları) o dokümanda; burada tekrarlanmaz.

## Amaç

Kullanıcı Instagram, X veya TikTok'ta bir profile bakarken telefonu ya da web sayfasını açmadan, oradan tek tıkla hesabı takibe alsın. Takip listesine eklentiden ulaşabilsin. Yeni içerik bildirimleri, telefona ek olarak bilgisayarda da görünsün.

## Hedefler

1. **Takip düğmesi:** Profil sayfasında "Takip et" / "Takipte ✓" düğmesi.
2. **Takip listesi penceresi:** Araç çubuğu simgesine tıklayınca takip edilen hesaplar, durumları ve "Şimdi kontrol et", "Duraklat"/"Devam et", "Sil" düğmeleri.
3. **Bilgisayar bildirimleri:** Yeni içerikler, tarayıcı açıkken bilgisayarda da bildirilir. Tıklayınca içerik açılır.

## Hedef olmayanlar

- Eklentinin kendisinin profil kontrol etmesi. Kontroller sunucuda kalır.
- Hata uyarılarının (kontrol edilemiyor, cookie geçersiz, tekrar çalışıyor) bilgisayarda gösterilmesi. Onlar telefona gider.
- Bildirim kanallarını (ntfy, Telegram) eklentiden ayarlamak.
- Takip edilen bir hesabın içeriklerini eklentide göstermek (son bulunan tek içerik dışında).
- Facebook ve YouTube.

**Başarısızlık sayılır:**

- Eklentinin bu özellik için Instagram, X veya TikTok'a kendi isteğini atması. Tarayıcıda ana hesap açık; kullanıcının kararı ana hesabın otomatik araçlarda kullanılmaması.
- Eklenti ilk kurulduğunda veya uzun süre kapalı kaldıktan sonra eski içerikler için bildirim seli.
- Aynı içerik için bilgisayarda iki kez bildirim.
- Mevcut indirme düğmesinin, sağ tık menüsünün veya story kaydetmenin bozulması.
- Post, reel veya story sayfasında takip düğmesi görünmesi.

## Kısıtlar

- Eklenti Manifest V3; Chromium (Brave, Chrome) ve Firefox 128+ aynı dosyalarla çalışır. Chromium'da arka plan bir service worker'dır, uzun süre açık bağlantı tutamaz.
- Sunucuyla yalnızca arka plan (`background.js`) konuşur; sayfa içindeki betikler ona mesaj gönderir. Sunucu adresi ve anahtar bugünkü ayarlardan (`settings.serverUrl`, `settings.apiKey`) gelir; sunucu için gereken tarayıcı izni ayarlar kaydedilirken zaten isteniyor.
- Eklenti iki dilli (`_locales/tr`, `_locales/en`); her yeni metin iki dilde de tanımlı olur. Mevcut `manifest.test.js` bunu denetliyor.
- Sitelerin aç/kapat anahtarları (`sites` ayarı) takip düğmesi için de geçerlidir.
- Sunucu tarafında iki değişiklik: yeni bildirimleri sırayla veren bir uç nokta (aşağıda) ve profil adresi kurallarının düzeltilmesi (§1). Diğer işler mevcut `/watch` uç noktalarıyla yapılır.

## Yaklaşımlar

Düğme ve liste için tek mantıklı yol var: eklenti sunucudaki takip API'sine istek atar.

Bilgisayar bildirimleri için:

| Yol | Artısı | Eksisi |
| :--- | :--- | :--- |
| **A. Eklenti sunucuya 5 dakikada bir sorar (seçilen)** | Ek kurulum yok; MV3'e uygun (`chrome.alarms`) | Sunucuya küçük bir uç nokta eklenir; gecikme en fazla ~5 dk + sunucu kontrol aralığı |
| B. Eklenti ntfy konusunu dinler | Telefondakiyle birebir aynı bildirimler | ntfy kurulu olmalı; service worker sürekli bağlantı tutamaz, güvenilir değil |
| C. Web Push | Anlık | Sunucuda VAPID anahtarları ve push altyapısı; bu iş için fazla ağır |

Kullanıcı üç hedefi birden ve A yolunu onayladı.

## Tasarım

### 1. Takip düğmesi

- **Ne zaman görünür:** Sayfanın adresi bir profil adresiyse: `instagram.com/<ad>/` (ve `/<ad>/reels/`, `/<ad>/tagged/` gibi profil sekmeleri), `x.com/<ad>` (ve `/<ad>/media`, `/with_replies` gibi sekmeler), `tiktok.com/@<ad>`. Post, reel, story, tweet, video, arama, ana sayfa gibi adreslerde görünmez. Siteler tek sayfa uygulaması olduğu için adres değişince düğme yeniden değerlendirilir.
- **Profil adresi kuralları tek kaynaktan (benim kararım):** Geçerli ve geçersiz örnekler tek bir ortak test dosyasında (`tests/profile-links.json`) tutulur; hem eklentinin `node:test` testleri hem sunucunun pytest testleri onu okur. İnceleyici, sunucunun bugün bazı profil olmayan adresleri kabul ettiğini buldu: Instagram'ın yeni post adresi `instagram.com/<ad>/p/<kod>/` ve `/<ad>/reel/<kod>/`, `instagram.com/direct/…`, `x.com/compose/…`, `x.com/bookmarks`, `x.com/hashtag/…`, `x.com/jobs` gibi sayfalar. Bunlar her iki tarafta da reddedilir; yani sunucudaki `parse_profile_url` da düzeltilir (önceki tasarımın "post linki gelirse hata" kuralının hatası).
- **Nerede:** Sayfanın sağ alt köşesinde sabit, küçük bir düğme. Profil adının yanına yerleştirilmez: bu sitelerin sayfa yapısı sık değişiyor.
- **Durumlar:**
  - "Takip et" — hesap listede değil. Basınca sunucuya eklenir (`POST /watch/profiles`), düğme "Takipte ✓" olur.
  - "Takipte ✓" — hesap listede. Basınca onay sorulmadan takipten çıkarılır (`DELETE /watch/profiles/{id}`), düğme "Takip et" olur. Yanlışlıkla basılırsa tekrar basmak geri ekler (taban çizgisi yeniden alınır; bildirim seli olmaz).
  - "…" — istek sürerken.
  - Sunucu ayarlı değilse veya ulaşılamıyorsa düğme gösterilmez. Hata (ör. 401) olursa düğme kısa süre "Hata" gösterir; ayrıntı bilgisayar bildirimi olarak çıkar (mevcut `notify` ile, bugünkü indirme hataları gibi).
- **Giriş notu:** Düğmenin üstünde, gerekiyorsa tek satırlık not: Instagram'da sunucuda `watch/instagram.txt` yoksa "Story'ler için sunucuda giriş gerekiyor"; X'te `watch/x.txt` yoksa "Bu hesap için sunucuda giriş gerekiyor". Bilgi `GET /watch` cevabındaki `cookies` alanından gelir.
- **Durumun öğrenilmesi:** Sayfa betiği arka plana "bu profil takipte mi?" diye sorar; arka plan `GET /watch` ile listeyi alır ve cevaplar. Liste arka planda 30 saniye önbelleğe alınır; ekleme/silme önbelleği yeniler.
- Sitenin anahtarı kapalıysa düğme görünmez; anahtar açılıp kapanınca sayfa yenilemeden uyar.

### 2. Takip listesi penceresi

- Araç çubuğu simgesine tıklayınca açılan küçük pencere (`action.default_popup`). Bugün bu tıklama ayarlar sayfasını açıyor; artık ayarlara penceredeki "Ayarlar" linkiyle gidilir. Sağ tık menüsü ve ayarlar sayfası olduğu gibi kalır.
- İçerik, web sayfasındaki listenin sade hali:
  - Her hesap için: `@ad · Platform` (tıklanınca profil yeni sekmede açılır), akışların durumu (çalışıyor / giriş gerekiyor / hata / ilk kontrol bekleniyor / duraklatıldı), son bulunan içerik ve ne zaman bulunduğu.
  - Düğmeler: "Şimdi kontrol et", "Duraklat"/"Devam et", "Sil" (silmede onay sorulur).
  - Liste boşsa: "Henüz takip edilen hesap yok. Bir profil sayfasında 'Takip et' düğmesine basın."
  - Sunucu ayarlı değilse: tek bir "Ayarları aç" düğmesi.
  - Sunucuya ulaşılamazsa veya anahtar yanlışsa: hata metni ve "Ayarlar" linki.
- Pencere açıkken liste 30 saniyede bir yenilenir. Hatalar (ör. 429 "en fazla 2 dakikada bir") pencerede metin olarak gösterilir.
- Pencere, sunucuya doğrudan istek atar (ayarlardaki adres ve anahtarla), arka plana gitmesi gerekmez.

### 3. Bilgisayar bildirimleri

**Sunucu tarafı — yeni uç nokta** (API anahtarı korumalı):

`GET /watch/notifications?after=<id>` →

```json
{
  "last_id": 412,
  "notifications": [
    { "title": "@ayse · Instagram story", "body": "Yeni story", "click_url": "https://…", "image_url": null,
      "first_seen_at": "2026-12-22T10:00:00+00:00" }
  ]
}
```

- `after` verilirse: `id > after` olan ve sessiz olmayan (taban çizgisi ve eski içerikler hariç; `pending`, `notified`, `logged` durumundaki) içerikler, `id` sırasıyla. `after` yoksa `notifications` boş döner, yalnızca `last_id` (şu ana kadarki en büyük içerik id'si, hiç yoksa 0) verilir — eklenti bununla başlangıç noktasını belirler.
- Bildirimler telefondakiyle aynı metinlerle ve aynı kurala göre gruplanmış gelir: aynı hesap ve aynı türden 3'ten fazla içerik tek özet (`"5 yeni story"`). Metinler sunucudaki mevcut `item_notification` / `summary_notification` ile üretilir; eklentide ayrıca metin kurulmaz. Bu yüzden bilgisayar bildirimleri de telefondakiler gibi Türkçedir.
- Tek cevapta en fazla 50 içerik işlenir; daha fazlası varsa `last_id` işlenen son içeriğe göre verilir ve kalanlar sonraki sorguda gelir.
- Hesabı silinmiş içerikler zaten silindiği için gelmez.

**Eklenti tarafı:**

- Arka plan `chrome.alarms` ile 5 dakikada bir sorar. Tarayıcı açılırken ve eklenti kurulurken/güncellenirken de bir kez sorar.
- Başlangıç noktası (`watchCursor`) eklentinin deposunda tutulur. Yoksa ilk sorgu `after` olmadan yapılır, gelen `last_id` kaydedilir, bildirim gösterilmez. Böylece kurulumda veya uzun aradan sonra ilk açılışta eski içerikler bildirilmez. Sunucu adresi değişince başlangıç noktası sıfırlanır.
- Uzun aradan sonra (ör. tarayıcı 2 gün kapalı) birikmiş bildirimler: 24 saatten eski içerikler gösterilmez, yalnız başlangıç noktası ilerletilir. (Telefona 24 saat içinde gidemeyen bildirimin bırakılma kuralıyla aynı mantık.) Bunun için uç nokta her bildirimde içeriğin `first_seen_at` zamanını da verir; özet bildirimde gruptaki en yeni içeriğin zamanı.
- **Resimsiz (benim kararım):** Bildirimlerde eklentinin kendi simgesi kullanılır, içeriğin önizleme resmi gösterilmez. Resim için tarayıcının Instagram/X/TikTok sunucularından resim çekmesi ve eklentinin o siteler için yeni izin istemesi gerekirdi; bu, "eklenti bu platformlara kendi isteğini atmaz" kuralına aykırı. Uç noktadaki `image_url` alanı eklenti tarafından kullanılmaz.
- **Birden çok tarayıcı (benim kararım):** Eklenti hem Brave'de hem Firefox'ta kuruluysa ve ikisinde de anahtar açıksa, aynı içerik her tarayıcıda bir kez gösterilir. Bu "iki kez bildirim" sayılmaz: her tarayıcı ayrı bir yer gibi davranır, istenmeyen tarafta ayarlardaki anahtar kapatılır. Sunucuda tarayıcı başına kayıt tutulmaz.
- Her bildirim `chrome.notifications.create` ile gösterilir; tıklanınca `click_url` yeni sekmede açılır ve bildirim kapanır. Bir sorguda en fazla 5 bildirim gösterilir; fazlası "ve N bildirim daha" diye tek bildirimde toplanır (tıklanınca takip listesi penceresi değil, sunucunun web sayfası açılır).
- Başlangıç noktası, bildirimler gösterildikten sonra kaydedilir. Sorgu başarısız olursa (sunucu kapalı, anahtar yanlış) sessizce sonraki tura kalır; hata bildirimi gösterilmez.
- Ayarlar sayfasına yeni bir anahtar: "Yeni içerikleri bu bilgisayarda da bildir" (varsayılan açık). Kapalıyken sorgu yapılmaz; tekrar açılınca başlangıç noktası sıfırlanır (kapalıyken birikenler bildirilmez).

### 4. Ayarlar sayfası

- Yeni bölüm "Profil takibi": bilgisayar bildirimi anahtarı ve kısa bir açıklama ("Takip listesi ve bildirim kanalları sunucuda; buradaki anahtar yalnızca bu bilgisayarı etkiler.").
- Mevcut sunucu ve site ayarları değişmez.

### 5. Sürüm ve dosyalar

- Eklenti sürümü 0.9.0.
- Yeni dosyalar (kurucuya yol gösterici): profil adresini çözen saf modül (`lib/profile-link.js`), bildirim başlangıç noktası ve gösterim kararını veren saf modül (`lib/watch-notify.js`), takip düğmesi sayfa betiği (`content/watch-button.js` ve CSS'i), pencere (`popup.html`, `popup.js`). Takip düğmesi betiği üç sitenin içerik betiği listesine eklenir.
- README'nin "Browser Extension" bölümüne kısa bir paragraf.

### 6. Testler

Projede eklenti testleri `node:test` ile yazılıyor (`tests/extension/`), sunucu testleri pytest ile.

- Profil adresi çözümü: ortak `tests/profile-links.json` örnekleri hem `node:test` hem pytest ile; profil sekmeleri, yeni Instagram post adresleri ve uygulama sayfaları dahil.
- Bildirim kararı: başlangıç noktası yokken bildirim yok; varken yeni olanlar; 24 saatten eskiler gösterilmiyor; 5'ten fazlası tek bildirimde; ayar kapalıyken sorgu yok; adres değişince sıfırlanıyor.
- `manifest.test.js`: yeni dosyalar mevcut, yeni metinler iki dilde.
- Sunucu: `/watch/notifications` — `after` yokken boş + `last_id`; sessiz içerikler gelmiyor; özetleme eşiği; 50 sınırı ve `last_id`; API anahtarı.
- Elle: Brave ve Firefox'ta bir profil sayfasında düğme, post sayfasında düğme yok, pencere, bir bildirimin gelip tıklanınca açılması.

## Kurucuya kalanlar

- Düğmenin görünüşü (mevcut indirme düğmesinin stiline uyar).
- Arka plandaki önbelleğin ve mesajların ayrıntısı.
- Pencerenin görsel düzeni (ayarlar sayfasının koyu temasına uyar).
- SPA'larda adres değişikliğini yakalama yöntemi.
