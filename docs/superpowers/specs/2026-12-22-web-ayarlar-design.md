# StashNode web'den ayarlar — tasarım

Tarih: 2026-12-22 · Durum: onaylandı (koruma: ayrı parola). "Benim kararım" yazan ayrıntılar planla birlikte gözden geçirilir.

## Amaç

Bildirim kanallarını, takip ayarlarını ve cookie dosyalarını sunucuya bağlanmadan, web sayfasından girmek. Bugün bunun için compose dosyasını düzenlemek, konteyneri yeniden oluşturmak ve klasöre elle dosya koymak gerekiyor; profil takibi bu yüzden kullanılamıyor.

## Hedefler

- ntfy ve Telegram bilgileri, takip açık/kapalı, kontrol aralığı: kaydedince yeniden başlatmadan geçerli.
- Telegram sohbet numarasını kendiliğinden bulma.
- Takip ve indirme cookie'lerini yükleme, durumunu ve bitiş tarihini görme, silme.
- Bu bölüm ayrı bir parolayla korunur.

## Hedef olmayanlar

- API anahtarını, indirme klasörlerini, video ayarlarını web'den değiştirmek.
- Compose veya `.env` dosyasını programa düzenletmek.
- Birden çok kullanıcı veya yetki düzeyi.
- Cookie'nin platformda gerçekten çalıştığını sınamak için platforma istek atmak. Bunu ilk takip kontrolü gösterir.

**Başarısızlık sayılır:**

- iPhone Kestirmesi, eklenti veya indirmenin bu parolayı istemesi.
- Bot anahtarının, ntfy anahtarının, cookie içeriğinin veya parolanın bir cevapta ya da logda görünmesi.
- Hatalı bir dosyanın çalışan cookie'nin yerine geçmesi.
- Parola unutulunca ayarlara bir daha ulaşılamaması.
- Takibi kapatıp açmanın aynı içeriği iki kez bildirmesi.

## Yaklaşımlar

| Konu | Seçilen | Diğeri ve neden değil |
| :--- | :--- | :--- |
| Koruma | **Ayrı parola** (kullanıcı seçti) | Parolasız: ağdaki herkes bildirimleri yönlendirebilir. `API_KEY`'i zorunlu kılmak: Kestirme ve eklenti anahtar girilene kadar bozulur |
| Saklama | **Mevcut SQLite dosyasında yeni tablo** | Compose/`.env` düzenlemek: konteynere sunucu dosyalarına ve Docker'a yazma yetkisi gerekir |

## Tasarım

### 1. Parola ve oturum

- Parola yoksa Ayarlar sekmesi parola belirletir: en az 8 karakter. İlk belirleyen sahip olur; README, kurulumdan hemen sonra belirlenmesini söyler.
- Parola `scrypt` özetiyle saklanır. Giriş rastgele bir oturum anahtarı verir; istekler bunu `X-Settings-Token` başlığıyla taşır. Tarayıcıda `sessionStorage`'da durur, 12 saat geçerlidir, sunucu yeniden başlayınca düşer.
- Art arda 5 yanlış denemeden sonra giriş 1 dakika kapanır.
- **Unutma (benim kararım):** `docker exec hlapp-stashnode python -m app.settings_store reset-password` parolayı siler ve açık oturumları düşürür. Kayıtlı ayarlar kalır.
- `API_KEY` doluysa bu uç noktalar onu da ister. Mevcut uç noktalar değişmez.
- Sayfa `http` ile açıldıysa (localhost hariç) "parola şifrelenmeden gider" uyarısı görünür.

### 2. Ayar değerleri

- Üç grup: `ntfy` (adres, konu, anahtar), `telegram` (bot anahtarı, sohbet), `watch` (açık mı, aralık). Bir grup web'den kaydedildiyse **tamamı** web'den okunur; "Sil" grubu ortam değişkenlerine döndürür.
- **Grup olarak ele alma (benim kararım):** ntfy adresi değişip yeni anahtar girilmezse eski anahtar silinir. Yoksa bir sunucunun anahtarı başka bir sunucuya gönderilirdi.
- Gizli alan boş bırakılırsa **o an geçerli olan** değer korunur; ortamdan geliyorsa web kaydına kopyalanır (benim kararım). Yoksa sayfa "kayıtlı" derken yalnızca konuyu değiştirmek kanalı sessizce bozardı. ntfy'da bu yalnızca adres aynıysa geçerlidir. Cevaplarda yalnızca "kayıtlı mı" bilgisi ve kaynağı (web / ortam) bulunur.
- Doğrulama: ntfy adresi `http(s)`, konu `[A-Za-z0-9_-]{1,64}`, bot anahtarı `sayı:harfler`, sohbet sayı veya `@ad`, aralık 15–1440 dk. Bot anahtarının biçimi önceden doğrulanmazsa Python'un URL hatası anahtarı metninde gösterebiliyor.
- Veritabanı dosyası şifreli değildir; compose'daki gibi sunucuya erişimi olan okuyabilir. README bunu söyler.

### 3. Hemen geçerli olma

- Kanallar değişince sonraki bildirim yeni kanalla gider.
- Aralık kısalınca, hatada geri çekilmeyen akışların sıradaki kontrolü en fazla yeni aralık kadar ileride olur.
- Takip kapanınca süren kontrol ve gönderim yarıda kesilmez; döngü o işten sonra durur. Açılınca yeniden başlar.

### 4. Telegram sohbetini bulma

Kullanıcı botuna mesaj atar, "Bul"a basar. Sunucu Telegram'dan son mesajları okur ve mesaj atan sohbetleri adıyla listeler; kullanıcı seçer. Hiç yoksa "Önce botunuza bir mesaj gönderin" der.

### 5. Cookie'ler

- Takip: Instagram, X, TikTok → `config/cookies/watch/`. İndirme: bunlar, Facebook ve YouTube → `config/cookies/`.
- Netscape `cookies.txt` kabul edilir. Dosyada sitenin giriş cookie'si yoksa veya süresi dolmuşsa reddedilir ve eski dosya yerinde kalır.
- **Yalnızca o sitenin satırları saklanır (benim kararım).** Tarayıcı eklentileri çoğu zaman bütün sitelerin cookie'lerini tek dosyaya yazar; banka veya e-posta oturumları sunucuya konmamalı.
- Dosya önce yanına yazılıp yerine geçirilir, izinleri yalnızca sahibine açıktır (`0600`).
- Durum: yok / kayıtlı (bitiş tarihiyle) / süresi dolmuş / okunamıyor. Elle konmuş dosyalar da görünür.
- Instagram'ın iki satırında "ana hesabını kullanma" uyarısı, indirme satırında ayrıca "Instagram indirmeleri bu hesapla yapılmaya başlar" notu bulunur.
- Takip cookie'si yüklenince o platformda giriş bekleyen hesaplar hemen sıraya alınır.

### 6. Sayfa ve belgeler

- Web sayfasına dördüncü sekme: "Ayarlar" / "Settings"; metinler iki dilde.
- README: Ayarlar bölümü, parola sıfırlama, ortam değişkenleriyle öncelik ilişkisi. Program sürümü 1.4.0.

## Kurucuya kalanlar

Görsel ayrıntılar (mevcut sayfa stiline uyar), hata metinlerinin kesin yazımı, modül içi yardımcılar.
