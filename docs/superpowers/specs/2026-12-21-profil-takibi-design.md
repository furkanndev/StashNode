# StashNode profil takibi — tasarım

Tarih: 2026-12-21 · Durum: onay bekliyor (2026-12-22: akış başına durum, ayrı takip cookie klasörü)

## Amaç

Belirli kişilerin X, Instagram ve TikTok profillerini takip listesine ekleyip yeni bir post veya story paylaştıklarında telefona bildirim almak. Asıl dert, 24 saatte kaybolan story'leri ve yeni postları kaçırmamak. Bildirim ntfy, Telegram botu veya ikisiyle birden gelir.

Bu, StashNode içinde **ayrı bir özellik**: indirme yapmaz, indirme kuyruğuna iş eklemez. Bildirimde içeriğin linki olur; kullanıcı isterse bugünkü yollarla (Kestirme, web sayfası, eklenti) indirir.

## Hedefler

- Web sayfasından profil linki yapıştırarak hesap ekleme, duraklatma, silme.
- Sunucunun arka planda profillere düzenli aralıklarla bakması.
- Yeni post ve story için bildirim: ntfy, Telegram ya da ikisi (ayardan).
- Takip bozulursa (engel, cookie süresi dolması, hesap silinmesi) kullanıcının bunu öğrenmesi.
- Instagram story ve X için cookie desteği ilk sürümde var; cookie yoksa cookie isteyen akışlar (Instagram story'leri, X tweet'leri) "giriş gerekiyor" durumunda bekler, cookie istemeyenler (Instagram ve TikTok postları) çalışmaya devam eder.

## Hedef olmayanlar

- Otomatik indirme. (Konuşmada önce profil başına "bildir ve indir" seçeneği konuşuldu; kullanıcı vazgeçti: yalnızca bildirim.)
- Facebook ve YouTube takibi.
- Öne çıkanlar (highlights), repost, beğeni, yanıt, retweet takibi.
- Gizli hesaplara erişim sağlamak. Cookie'si konan hesap o kişiyi takip ediyorsa kendiliğinden çalışabilir, ama bunun için ayrı iş yapılmaz.
- Anlık (gerçek zamanlı) bildirim. Gecikme kontrol aralığı kadardır.
- Birden fazla kullanıcı veya kişi başına ayrı bildirim kanalı.

**Başarısızlık sayılır:**

- Ana Instagram hesabının oturumunu sunucuya koymayı gerektirmek veya önermek.
- Bir hesap ilk eklendiğinde ya da bir hatadan sonra eski içerikler için bildirim seli.
- Aynı içerik için birden fazla bildirim.
- Takibin sessizce bozulması: kontrol yapılamıyor ama kullanıcının haberi yok.
- Bildirim gönderilemediği halde içeriğin "bildirildi" sayılıp kaybolması.
- Takip özelliğinin indirmeleri bozması veya mevcut Kestirme, web sayfası ve eklenti davranışını değiştirmesi.

## Kısıtlar

- **Tek konteyner, az kaynak.** Yeni ağır bağımlılık yok. Bildirim HTTP istekleri standart kütüphaneyle (`urllib.request`) yapılabilir.
- **Hesap güvenliği.** Kullanıcının kararı: ana Instagram hesabının oturumu sunucuya konmaz (`config/cookies/` bugün bilerek boş). Instagram story ve X takibi için **ikincil bir hesabın** cookie'si kullanılır; README bunu açıkça söyler. **Takibin kendi cookie klasörü vardır: `config/cookies/watch/`** (`instagram.txt`, `x.txt`, `tiktok.txt`). Kullanıcının kararı: indirmeler bu dosyaları hiç görmez, takip de indirmelerin `config/cookies/` dosyalarını kullanmaz. Sebep: indirici, `config/cookies/instagram.txt` varken Instagram postlarını girişli yoldan indiriyor; takip için konan bir dosyanın Kestirme, web sayfası ve eklenti indirmelerini sessizce değiştirmemesi gerekiyor. Aynı hesabı iki yerde de kullanmak isteyen, dosyayı iki klasöre de koyar. Dosya adları ve sıcak yenileme (dosya değişince yeniden başlatmadan algılanması) indirmelerdekiyle aynıdır.
- **gallery-dl paylaşılan durum kullanıyor.** İndirici gallery-dl'in global ayarlarını her işte temizleyip yeniden kuruyor ve bunu `_GALLERY_DL_LOCK` ile koruyor (`app/downloader.py`). Takip de gallery-dl kullanacağı için **aynı kilidi** almak zorunda; yoksa iki iş birbirinin ayarlarını bozar. Sonuç: uzun bir indirme sürerken kontrol bekler. Bu kabul edildi.
- **Kurulu sürümler:** gallery-dl 1.32.21, yt-dlp 2026.11.23. Gerekli çıkarıcılar mevcut: Instagram `posts`, `stories`; X `tweets`; TikTok `posts`, `stories`.
- **Arayüz iki dilli.** Web sayfasındaki her metin `lang="tr"` / `lang="en"` çiftiyle yazılır.
- **API anahtarı.** `API_KEY` doluysa yeni uç noktalar da onu ister (mevcut `_require_api_key`).
- **Veri.** Aynı SQLite dosyası (`data/stashnode.db`), yeni tablolar. Mevcut `jobs` tablosuna dokunulmaz.
- **Platform kuralları.** Otomatik takip bu platformların kullanım şartlarına aykırı. Riski azaltmak için düşük sıklık, istekler arasında bekleme ve hatada geri çekilme zorunlu.

## Yaklaşımlar

| Yol | Artısı | Eksisi |
| :--- | :--- | :--- |
| **A. StashNode içinde ayrı modül (seçilen)** | Tek konteyner; cookie klasörü, API anahtarı, web sayfası ve veritabanı hazır | Takip kodundaki bir hata servisi etkileyebilir; görev hataları kendi içinde yakalanarak sınırlanır. gallery-dl kilidini indirmelerle paylaşır |
| B. Ayrı izleyici konteyneri | İki taraf birbirinden tamamen bağımsız | İki kurulum, cookie'ler iki yerde, arayüz baştan yazılır, NextLoom'a ikinci uygulama |
| C. RSSHub / changedetection.io gibi hazır araç | Profil okuma başkasında | Ek servis; Instagram story ve X için o da cookie ister, risk aynı; sık bozulur, sıklık üzerinde kontrol azalır |

Kullanıcı A'yı seçti ve "programın içinde ayrı bir özellik gibi" olmasını istedi: kendi modülü, kendi tabloları, kendi web bölümü, indirme kuyruğundan bağımsız döngüsü.

## Tasarım

### 1. Kullanıcının gördüğü

Web sayfasına "Son indirmeler" bölümünün altına yeni bir bölüm:

```text
Profil takibi
[ profil linki: instagram.com/kullanici, x.com/kullanici, tiktok.com/@kullanici ] [Ekle]
Bildirim: ntfy ✓  Telegram ✗  [Test bildirimi gönder]

@ayse · Instagram      Son kontrol 12 dk önce · Son bulunan: story, 2 sa önce
                       [Şimdi kontrol et] [Duraklat] [Sil]   ▸ son bulunanlar
@can · Instagram       Postlar ✓ 30 dk önce · Story'ler: giriş gerekiyor (watch/instagram.txt yok)
@mehmet · X            Giriş gerekiyor: config/cookies/watch/x.txt yok
@zeynep · TikTok       Hata (3 kez): profil bulunamadı      [Şimdi kontrol et] ...
```

- "Son bulunanlar" açılınca o hesap için son 20 içerik listelenir (tür, zaman, link). Bildirim kanalı ayarlanmamış olsa bile yeni içerikler burada görünür.
- Hiç bildirim kanalı ayarlı değilse bölümün başında bunu söyleyen kısa bir uyarı ve README'ye yönlendirme olur.

### 2. Hesap ekleme

- Kabul edilen girdiler: `instagram.com/<kullanıcı>`, `x.com/<kullanıcı>` ve `twitter.com/<kullanıcı>`, `tiktok.com/@<kullanıcı>`; başında `www.`/`m.` ve sonunda `/`, `?…` olabilir. Post, reel veya story linki gelirse "Profil linki girin" hatası döner.
- Kullanıcı adı küçük harfe çevrilip saklanır. Aynı platformda aynı hesap ikinci kez eklenemez.
- **Akışlar:** Her hesabın bir veya iki akışı vardır: `posts` ve (Instagram ile TikTok'ta) `stories`. Durum, hata sayısı, sonraki kontrol zamanı ve taban çizgisi **akış başına** tutulur. *(Kurucunun incelemesinden sonra eklendi; benim kararım.)*
- **İlk kontrol (taban çizgisi):** Hesap eklenince her akış hemen bir kez kontrol edilir ve o an görünen her şey **bildirimsiz** "görüldü" olarak kaydedilir. Bir akışın kontrolü başarısız olursa (ör. cookie yok), o akışın ilk başarılı kontrolü taban çizgisi sayılır; yine bildirim gitmez. Böylece cookie sonradan konduğunda, o an yayında olan story'ler için bildirim seli olmaz.
- Bir akışın gerektirdiği cookie yoksa hesap yine eklenir. O akışın durumu "giriş gerekiyor" olur ve cookie gelene kadar kontrol edilmez; hesabın diğer akışı çalışmaya devam eder. Cookie dosyası sonradan konunca bir sonraki turda kendiliğinden başlar.

### 3. Ne kontrol edilir

| Platform | Postlar | Story'ler | Cookie |
| :--- | :--- | :--- | :--- |
| Instagram | Post ve reel'ler | Var | Story için zorunlu (`watch/instagram.txt`). Postlar önce cookie'siz denenir (aşağıdaki kural) |
| X | Kişinin kendi tweet'leri (yalnız metin olanlar dahil, retweet ve yanıt hariç) | Yok | Zorunlu (`watch/x.txt`) |
| TikTok | Video ve fotoğraf postları | Var | Gerekmez; önce cookie'siz denenir, giriş istenirse `watch/tiktok.txt` varsa kullanılır |

- **Cookie kullanım kuralı (benim kararım):** Cookie zorunlu olmayan akışlar (Instagram ve TikTok postları) her zaman önce **cookie'siz** denenir. Platform giriş isterse ve cookie varsa aynı kontrol cookie ile tekrarlanır. Böylece ikincil hesap yalnızca gerektiğinde kullanılır. Cookie yoksa akışın durumu "giriş gerekiyor" olur.
- Her kontrolde profilin yalnızca **en yeni 12 içeriği** okunur (gallery-dl aralık ayarı). Dosya indirilmez, yalnızca bilgi (ID, tür, tarih, link, açıklama, varsa önizleme resmi) toplanır.
- **Yeni içerik** = daha önce görülenler listesinde olmayan ID. "En son ID" karşılaştırması yapılmaz, çünkü sabitlenmiş (pinned) eski postlar listenin başında çıkar.
- Görülmemiş ama **tarihi hesabın eklendiği andan eski** bir içerik (ör. sonradan sabitlenen eski post) bildirimsiz "görüldü" sayılır.
- Bir kontrolde yeni içerik sayısı 12'ye ulaşırsa bu bir "sel" sayılır (ör. hesap gizliden açığa döndü): tek bir özet bildirim gider, hepsi görüldü sayılır.

### 4. Zamanlama

- Tek bir arka plan döngüsü, indirme kuyruğundan bağımsız. Uygulama açılırken başlar, kapanırken durur. İlk tur açılıştan 2 dakika sonra başlar (yeniden başlatmada ani istek yığını olmasın).
- Her hesabın bir sonraki kontrol zamanı vardır: `son kontrol + aralık ± %10 rastgele`. Varsayılan aralık **45 dakika**, en az 15 dakika (`WATCH_INTERVAL_MINUTES`).
- Hesaplar sırayla kontrol edilir; iki kontrol arasında 20–60 saniye rastgele bekleme olur.
- Kontroller `asyncio.to_thread` ile ayrı iş parçacığında ve `_GALLERY_DL_LOCK` alınarak yapılır.
- **Hatada geri çekilme:** Art arda başarısızlıkta sonraki kontrol `aralık × 2^(hata sayısı)` sonra, en fazla 6 saat. Başarılı kontrol sayacı sıfırlar.
- **Şimdi kontrol et** düğmesi aynı hesabı en fazla 2 dakikada bir tetikleyebilir. Normal kuyruğun önüne geçer.
- Duraklatılan hesap kontrol edilmez. Devam ettirilince bekleyen içerikler için normal kurallar geçerlidir: duraklatma sırasında çıkan ve hâlâ profilde duran içerikler yeni sayılır ve bildirilir.
- `WATCH_ENABLED=false` döngüyü tamamen kapatır. Bölüm web sayfasında "kapalı" diye görünür.

### 5. Bildirimler

**Ayarlar** (`.env`, `docker-compose.yml`, `.env.example`):

| Değişken | Anlamı |
| :--- | :--- |
| `NTFY_URL` | ntfy sunucusu, ör. `https://ntfy.sh` veya kendi sunucun |
| `NTFY_TOPIC` | Konu adı (tahmin edilmesi zor bir ad önerilir) |
| `NTFY_TOKEN` | İsteğe bağlı erişim anahtarı |
| `TELEGRAM_BOT_TOKEN` | BotFather'dan alınan anahtar |
| `TELEGRAM_CHAT_ID` | Bildirimin gideceği sohbet |

Bir kanal, gerekli alanları doluysa açık sayılır. İkisi de açıksa ikisine birden gider.

**İçerik bildirimi:**

- Başlık: `@ayse · Instagram story` / `@ayse · Instagram post` / `@mehmet · X` / `@zeynep · TikTok`.
- Metin: Post için açıklamanın ilk 120 karakteri; story için "Yeni story".
- Tıklanınca içeriğin linki açılır (story için story linki, yoksa profil).
- Önizleme resmi elde varsa eklenir (ntfy'da ek olarak, Telegram'da fotoğraflı mesaj). Resim gönderilemezse aynı bildirim resimsiz gönderilir.
- Aynı turda bir hesap için 3'ten fazla yeni içerik çıkarsa tek bir özet gider: "@ayse: 5 yeni story", link profil.

**Teslim garantisi:**

- İçerik, en az bir kanala başarıyla gönderildiğinde "bildirildi" sayılır. Diğer kanalın hatası loglanır.
- Hiçbir kanala gidemezse bekleyen olarak kalır ve sonraki turlarda yeniden denenir. 24 saat geçince bırakılır (story zaten kalkmış olur), loglanır.
- Hiç kanal ayarlı değilse içerikler yalnızca web sayfasındaki "son bulunanlar"da görünür, bekleyen olarak birikmez.

**Hata bildirimi:**

- Bir hesap art arda 3 kez kontrol edilemezse tek bir uyarı gider: "@zeynep (TikTok) kontrol edilemiyor: <kısa sebep>". Sorun sürdükçe tekrarlanmaz. İlk başarılı kontrolde kısa bir "tekrar çalışıyor" bildirimi gider.
- Hata **giriş/cookie kaynaklıysa** (aynı platformdaki birden çok hesabı birden etkiler) hesap başına değil **platform başına tek** uyarı gider: "Instagram cookie'si geçersiz olabilir: config/cookies/watch/instagram.txt".
- Hata türünü ayırmak için indiricideki mevcut hata sınıflandırması (`_friendly_download_error` mantığı) örnek alınır.

**Test bildirimi:** Web sayfasındaki düğme, açık her kanala "StashNode test bildirimi" gönderir ve kanal kanal sonucu gösterir.

### 6. Veri

İki yeni tablo (isimler ve alanlar yol gösterici; kesin şema kurucunun):

- `watched_profiles`: id, platform, kullanıcı adı, eklenme zamanı, duraklatıldı mı. `(platform, kullanıcı adı)` benzersiz.
- `watch_feeds`: hesap id, akış (`posts` / `stories`), taban çizgisi alındı mı, son kontrol zamanı, son başarılı kontrol zamanı, sonraki kontrol zamanı, art arda hata sayısı, son hata mesajı, hata bildirimi gönderildi mi. `(hesap id, akış)` benzersiz. Zamanlama, geri çekilme ve hata bildirimi (§4, §5) bu satırlar üzerinden işler; web sayfası hesap satırında iki akışın durumunu birlikte gösterir.
- `watch_items`: hesap id, içerik anahtarı (tür + platform ID'si), tür (post/story), link, açıklama, önizleme linki, içerik tarihi, ilk görülme zamanı, bildirim zamanı (boş = bekliyor veya bildirimsiz görüldü; hangisi olduğu ayrı bir alanla tutulur). `(hesap id, içerik anahtarı)` benzersiz.
- **Budama:** Story kayıtları 7 gün sonra silinir. Post kayıtlarından hesap başına en yeni 200'ü tutulur. Hesap silinince kayıtları da silinir.

### 7. API

Hepsi API anahtarı korumalı, JSON:

- `GET /watch` — döngü açık mı, kanallar, `config/cookies/watch/` içindeki cookie durumu (platform başına var/yok), hesap listesi ve her birinin durumu.
- `POST /watch/profiles` `{ "url": "…" }` — hesap ekler, taban çizgisi kontrolünü başlatır, hemen döner.
- `DELETE /watch/profiles/{id}`
- `POST /watch/profiles/{id}/pause`, `/resume`, `/check`
- `GET /watch/profiles/{id}/items?limit=20`
- `POST /watch/test-notification`

`/health` cevabına takip özeti eklenir (açık mı, hesap sayısı, açık kanallar).

### 8. Kod yerleşimi

Takip kendi paketinde durur; indirme kodunda yalnızca paylaşılan kilit ve cookie bulma yardımcıları içe aktarılır:

- `app/watch/` — tablolar ve sorgular, profil linki ayrıştırma, gallery-dl ile içerik listeleme, yeni içerik kararı, bildirim kanalları, zamanlama döngüsü.
- `app/main.py` — uygulama açılışında döngüyü başlatma/durdurma ve uç noktaların eklenmesi.
- `app/web/index.html` — yeni bölüm.
- `app/config.py` — `watch_cookies_dir` (`config/cookies/watch`), açılışta oluşturulur. Cookie bulma için mevcut `find_cookie_file` bu klasörle çağrılır.
- `.gitignore` — bugünkü `config/cookies/*.txt` kuralı alt klasörü kapsamıyor; `config/cookies/watch/*.txt` de eklenir ki takip cookie'leri yanlışlıkla depoya girmesin.
- README (İngilizce) ve `.env.example` — ntfy ve Telegram kurulumu, takip cookie'lerinin `config/cookies/watch/` içine konacağı, ikincil hesap uyarısı ve bu dosyaların indirmeleri etkilemediği.

### 9. Testler

Ağ olmadan, sahte içerik listeleyici ve sahte bildirim kanallarıyla:

- Profil linki ayrıştırma (geçerli, geçersiz, post linki).
- Taban çizgisi: ilk kontrolde bildirim yok; başarısız ilk kontrolden sonra da yok.
- Sabitlenmiş eski post ve eklenmeden eski tarihli içerik bildirilmiyor.
- Aynı içerik iki kez bildirilmiyor; özet bildirim eşiği; sel durumu.
- Teslim: kanal hatasında bekleyen kalıyor, sonraki turda gidiyor, 24 saat sonra bırakılıyor; iki kanaldan biri başarılıysa bildirildi sayılıyor.
- Hata bildirimi: 3. hatada bir kez; platform başına tek cookie uyarısı; düzelince "tekrar çalışıyor".
- Geri çekilme hesabı ve 6 saat sınırı; duraklatılan hesap atlanıyor.
- API uç noktaları ve API anahtarı.
- Takip yalnızca `config/cookies/watch/` dosyalarını kullanıyor; `config/cookies/instagram.txt` varken bile takip onu görmüyor, `watch/instagram.txt` indirmeleri etkilemiyor.
- ntfy ve Telegram istek biçimi (başlıklar, gövde), gerçek istek atılmadan.

## Kurucuya kalanlar

- gallery-dl'den dosya indirmeden bilgi toplamanın kesin yolu (ör. `DataJob` veya özel bir `Job` alt sınıfı) ve hangi meta alanlarının kullanılacağı.
- Instagram postlarının cookie'siz ne kadar çalıştığı. Gerçek bir profille denenip "giriş gerekiyor" ayrımı ona göre yapılır.
- Story ve post linklerinin platform başına nasıl kurulacağı.
- Tablo şemasının ayrıntısı, sütun adları ve göç (migration) şekli (mevcut `ALTER TABLE` deseni örnek).
- Web bölümünün görsel ayrıntıları; mevcut sayfanın stiline uyulur.
- Loglama ayrıntıları.
