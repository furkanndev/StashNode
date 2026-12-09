# StashNode tarayıcı eklentisi — tasarım

Tarih: 2026-12-08 · Durum: onaylandı; 2026-12-08'de iki değişiklik (tek slayt, YouTube öne alındı)

## Amaç

Brave (ve diğer Chromium tabanlı) ile Firefox tabanlı tarayıcılarda, videonun veya fotoğrafın üstünde çıkan bir düğmeye basınca dosya, tarayıcının çalıştığı bilgisayara insin. Internet Download Manager'ın video yakalama düğmesi gibi. Bugün yalnızca iOS Kestirmesi ve web sayfası var; ikisi de dosyayı sunucuya kaydediyor.

## Hedefler

- Gönderinin üstünde tek tıkla indirme.
- Dosya, tarayıcıyı kullandığınız sisteme (Windows, Linux, macOS) iner.
- Siteler sırayla eklenir: önce Instagram.
- YouTube desteği.

## Hedef olmayanlar

- IDM gibi sayfadaki ağ trafiğinden video yakalamak.
- Chrome Web Store'da yayınlamak. Mağaza YouTube indiren eklentileri kabul etmez; eklenti klasörden yüklenir.
- Oynatma listesi, kanal, profil veya canlı yayın indirmek.
- Android tarayıcıları.

**Başarısızlık sayılır:** Düğmeye basınca yanlış gönderinin inmesi, hatanın sessizce yutulması, mevcut Kestirme ve web sayfasının davranışının değişmesi.

## Yaklaşımlar

| Yol | Artısı | Eksisi |
| :--- | :--- | :--- |
| **A. Sunucu üzerinden (seçilen)** | Mevcut indirme, dönüştürme ve cookie düzeni kullanılır | Sunucuya erişim gerekir (ev dışında VPN). Tarayıcıdaki oturumunuz kullanılmaz; sunucunun cookie dosyası gerekir |
| B. Doğrudan tarayıcıda yakalama | Sunucu gerekmez | Ses ve görüntü ayrı akışlar; birleştirmesi zor, kırılgan |
| C. Bilgisayarda yardımcı program | Sunucu gerekmez | Her bilgisayara ayrı kurulum |

## Akış

1. Düğme, gönderinin kalıcı bağlantısını bulur.
2. Eklentinin arka planı `POST /download` gönderir.
3. `GET /jobs/{id}` ile iş bitene kadar sorar.
4. Her dosyayı `GET /jobs/{id}/files/{sıra}` ile `İndirilenler/StashNode/` altına indirir. YouTube videosu bilgisayara video başlığıyla kaydedilir; sunucudaki ad değişmez. Düğme yalnızca simgedir. Basılınca ortasında yüzde olan küçük bir halkaya döner (rengi yüzdeye göre turuncu, sarı, yeşil); halkaya basmak duraklatır/sürdürür, yanındaki ✕ durdurur; bitince ✓ kısa süre görünüp kaybolur, fare durunca da düğme gizlenir (indirme sürerken halka kalır). Halka iki aşamayı gösterir: sunucuya indirme (`GET /jobs/{id}` yanıtındaki `progress`) ve bilgisayara kaydetme.

Eklenti indirmeyi `temporary: true` ile ister (2026-12-09'da değişti; önceden kopya sunucuda kalıyordu). Dosya bilgisayara tamamen inince `POST /jobs/{id}/discard` ile sunucudaki dosyalar ve kayıt silinir. Silinmeyenler: sunucuda zaten olan ya da Kestirme veya web sayfasının da istediği işler, başka bir kaydın da adını taşıdığı dosyalar, yarıda kalan veya hata veren indirmeler. Dosya sunucuda zaten varsa yeniden indirilmeden bilgisayara gönderilir.

## Sunucu değişiklikleri

- Yeni uç: `GET /jobs/{id}/files/{sıra}` (sıra 0'dan başlar). Diğer uçlarla aynı API anahtarı kontrolü. Dosya yolu `resolve_download_path` ile çözülür. İş, sıra veya dosya yoksa `404`.
- Mevcut uçlar değişmez. CORS eklemek gerekmez; istekler eklentinin arka planından, sunucu adresi için verilen izinle yapılır.
- Sunucunun yeniden derlenip yüklenmesi gerekir.

## Eklenti

Depoda `extension/` klasörü: Manifest V3, düz JavaScript, derleme adımı yok. Brave ve Firefox için aynı kod.

- **Ayar sayfası:** sunucu adresi, API anahtarı, "Bağlantıyı dene" düğmesi (`/health`). Adres kaydedilirken yalnızca o adres için izin istenir.
- **Üstteki düğme:** fare video veya fotoğrafın üzerine gelince sağ üst köşede çıkar. Durumları: İndir → İndiriliyor → İndi / Hata. Hata nedeni bildirimde yazar.
- **Yedek yollar:** bağlantıya veya sayfaya sağ tık → "StashNode ile indir". Araç çubuğu ikonu ayar sayfasını açar.
- **Uzun işler:** bekleyen işler `storage` içinde tutulur ve `alarms` arka planı uyandırıp takibi sürdürür.
- **Dil:** Türkçe ve İngilizce (web sayfası gibi).

### Instagram (ilk site)

Gönderi, reel, kaydırmalı gönderi ve hikaye. Akışta bağlantı, düğmenin bulunduğu gönderiden alınır; tek gönderi, reel ve hikaye sayfalarında adres çubuğundan. Bağlantı bulunamazsa düğme gösterilmez; yanlış bağlantı gönderilmez.

Kaydırmalı gönderide düğme **yalnızca ekrandaki** fotoğraf veya videoyu indirir. Sunucu gönderinin tamamını indirir; eklenti içinden ilgili dosyayı seçer.

İndirmeyi sunucu yaptığı için, tarayıcıda görebildiğiniz her içerik inmez: hikayeler ve gizli hesaplar için sunucuda `config/cookies/instagram.txt` gerekir.

## YouTube

- Tek video ve Shorts (`youtube.com/watch`, `youtube.com/shorts`, `youtu.be`). Adreste `list=` olsa da yalnızca o video iner.
- Kalite **en fazla 1080p** (YouTube'a özel sınır; `MAX_VIDEO_HEIGHT` daha düşükse o geçerli). Mevcut seçici H.264'ü öne aldığı için çoğu videoda dönüştürme gerekmemesi beklenir; H.264 yoksa dönüştürülür. 4K, 512 MB bellek sınırında riskli.
- `yt-dlp`, YouTube için harici bir JavaScript çalıştırıcısı ister ([yt-dlp EJS](https://github.com/yt-dlp/yt-dlp/wiki/EJS)): image'a Deno (en az 2.3.0) eklenir, image büyür. Gerekli betikler `yt-dlp[default]` ile zaten geliyor.
- Bugünkü `noplaylist: False` ayarı YouTube için `True` yapılır.
- İsteğe bağlı `config/cookies/youtube.txt` (yaş sınırlı veya bot kontrolüne takılan videolar için).
- Sunucu tek sırada çalıştığı için uzun bir video, arkasındaki işleri bekletir.
- YouTube sunucuya eklendiği için Kestirme ve web sayfasından da çalışır.

## X

- Akışta, gönderi sayfasında ve tam ekran görünümünde video, GIF ve fotoğrafların üstünde düğme çıkar (yalnızca `x.com`).
- Çok fotoğraflı gönderide düğme yalnızca üzerinde durulan fotoğrafı indirir. GIF, sunucudan ne gelirse (`.mp4` veya `.gif`) o iner.
- Bağlantı gönderinin kendisinden alınır; yeniden kullanılan videodaki "kaynak" rozeti sayılmaz. Alıntılanan gönderinin kendi bağlantısı sayfada yoksa düğme gösterilmez.
- Profilin medya ızgarasındaki küçük resim, o gönderinin tamamını indirir.
- Hassas veya korumalı gönderiler için sunucuda `config/cookies/x.txt` gerekir.
- Sunucu değişikliği yoktur.
- Gönderi sayfasının oturum açılmamış hali denendi. Oturum açılmış düzen, tam ekran görünümü ve medya ızgarası otomatik denenemedi; sizin tarayıcınızda denenir.

## TikTok

- Akış, gönderi sayfası, öneri kartları ve profil ızgarası. Videonun numarası oynatıcıdan alınır; yazar adı sayfada yoksa adres yazarsız gönderilir.
- Fotoğraf gönderisinde numara yalnızca adres çubuğunda olduğu için düğme gönderi sayfasında çıkar ve ekrandaki fotoğrafı indirir.
- Sunucu değişikliği yoktur.

## Facebook

- Bağlantısı olan küçük resimler, gönderi içindeki videolar, video, reel ve fotoğraf sayfaları. Emin olunamayan yerde düğme çıkmaz.
- Oturum açılmamış sayfalar denendi; oturum açılmış akış denenemedi.
- Sunucu değişikliği yoktur.

## Site anahtarları

Ayar sayfasında her site için bir aç/kapat anahtarı vardır (varsayılan açık). Kapatınca açık sekmelerde düğme hemen kaybolur; sağ tık menüsü çalışmaya devam eder.

## Sıra

Her aşama denenip onaylandıktan sonra sonrakine geçilir. (2026-12-09: kullanıcı kalan aşamaların beklemeden yapılmasını istedi.)

1. Sunucu ucu, eklenti iskeleti ve Instagram (Brave'de).
2. YouTube (sunucu desteği ve düğme).
3. X.
4. TikTok.
5. Facebook.
6. Firefox: geçici yükleme ile deneme. Kalıcı kurulum için Mozilla hesabıyla, listelenmeyen eklenti olarak imzalatmak gerekir.

## Deneme

- Yeni uç ve YouTube adres ayrıştırma için `pytest` testleri.
- Eklenti Brave'de elle denenir. Instagram oturum istediği için gerçek sayfa denemesi sizin tarayıcınızda yapılır.
- İlk aşamada doğrulanacaklar: Brave'in ev ağındaki adrese isteği engellememesi, kendinden imzalı HTTPS sertifikasıyla indirmenin çalışması, indirme isteğine API anahtarı başlığının eklenebilmesi. Başlık eklenemezse sunucu kısa ömürlü, tek dosyalık bir indirme anahtarı verir; API anahtarı adrese yazılmaz.

## Uygulayana bırakılanlar

Dosya düzeni, sorma aralığı, düğmenin görünümü, sayfadaki gönderiyi bulma yöntemi.
