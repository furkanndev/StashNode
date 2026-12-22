# İki sekmeli eklenti ve çerezsiz takip — tasarım

Tarih: 2026-12-23 · Durum: onaylandı (kullanıcı "YouTube'la başla" dedi). "Benim kararım" yazanlar onaya sunulan tasarımda önerilen ayrıntılardır.

## Amaç

Eklentide indirme ve takip iki ayrı sekmede dursun, platformlar anahtarla açılıp kapansın. Takip yalnızca son birkaç gönderiye baksın ve cookie'yi yalnızca Instagram story için istesin.

## Hedef olmayanlar

- Facebook takibi: girişsiz denemede gönderi alınamadı.
- Gizli X hesapları.
- İndirmelerin isteğe bağlı cookie'lerini değiştirmek.

**Başarısızlık sayılır:** eklentinin platformlara kendi isteğini atması; ana Instagram hesabının cookie'sini istemek; güncellemeden sonra eski gönderiler için bildirim seli; mevcut takip listesinin kaybolması.

## Yaklaşımlar

| Konu | Seçilen | Diğeri ve neden değil |
| :--- | :--- | :--- |
| Takip anahtarı | **Sunucuda, herkes için** | Yalnızca tarayıcıda: sunucu kontrole, telefon bildirime devam ederdi |
| X | **Misafir erişimi** (gallery-dl, çalıştığı görüldü) | Cookie: kullanıcı istemiyor |
| YouTube | **Kanalın herkese açık RSS akışı** | yt-dlp ile kanal sayfası: daha ağır, daha kırılgan |

## Tasarım

### 1. Eklenti

- Araç çubuğu penceresi ve ayarlar sayfası aynı iki sekmeyi gösterir: **İndirme**, **Takip**. Son açılan sekme hatırlanır. Sunucu adresi ve anahtarı ayarlar sayfasında kalır.
- **İndirme:** beş platformun anahtarı. Sitedeki indirme düğmesini yalnızca bu tarayıcıda açıp kapatır (bugünkü `sites` ayarı).
- **Takip:** Instagram, X, TikTok, YouTube anahtarları, altında takip listesi. Sunucu ayarlı değilse anahtarlar yerine kurulum yazısı çıkar.
- Takip düğmesi artık `sites` ayarına değil sunucudaki takip anahtarına bağlıdır. YouTube kanal sayfalarında da çıkar.

### 2. Takip anahtarları (sunucu)

- Platform kapalıyken hesapları kontrol edilmez ve bildirimi gitmez, bekleyen bildirimleri bırakılır; hesaplar listede "kapalı" durumuyla kalır. Varsayılan: hepsi açık.
- Açılınca bekleyen akışlar normal sırasına döner.
- Uç nokta mevcut `API_KEY` kuralına uyar; ayar parolasını istemez, çünkü eklentide o parola yok (benim kararım).

### 3. Son 5 gönderi

- Liste bugünkü gibi tek sayfada okunur, tarihe göre en yeni **5** gönderi dikkate alınır. Sabitlenmiş eski gönderiler böylece yer kaplamaz.
- Story'lerin tamamına bakılır: zaten 24 saatte kaybolurlar.
- İki kontrol arasında 5'ten fazla gönderi çıkarsa eskileri kaçar. Kabul edildi. Bunlar sessizce "görüldü" sayılır, sonradan da bildirilmez.

### 4. Cookie

- Takipte yalnızca Instagram story cookie kullanır ve ister. Bu cookie Instagram gönderileri için kullanılmaz.
- X, TikTok ve Instagram gönderileri her zaman girişsiz okunur. Platform giriş isterse durum "giriş gerekiyor" değil, hatadır ve geri çekilme uygulanır.
- Web'deki takip cookie listesinde yalnızca Instagram kalır. Elle konmuş `watch/x.txt` ve `watch/tiktok.txt` silinmez, okunmaz.
- TikTok story'leri girişsiz denenir; alınamazsa gönderi takibini etkilemez.

### 5. YouTube

- `youtube.com/@ad`, `/channel/UC…`, `/c/ad`, `/user/ad` kabul edilir. Kanal numarası kanal sayfasından bulunur, videolar RSS akışından okunur. Shorts da akışta gelir.

### 6. Açık nokta: Instagram gönderileri

Tek denemede girişsiz okuma "kullanıcı bulunamadı" verdi. Çalışan bir girişsiz yol kanıtlanmadan bu bölüm bitmiş sayılmaz. O zamana kadar Instagram gönderilerinin bugünkü davranışı değişmez. Yol bulunamazsa cookie istenmez, kullanıcıya dönülür.

X'in girişsiz okunduğu tek hesapta ve tek bilgisayarda görüldü; asıl sunucuda 3 hesapla doğrulanır.

### 7. Testler

pytest ve `node:test` ile: en yeni 5 seçimi ve sabitlenmiş gönderi, cookie'nin yalnızca story'ye gitmesi, platform anahtarı, YouTube link ve akış okuma, eklentide sekmeler ve anahtarlar, iki dilde metinler. Elle: eklenti bir tarayıcıda.
