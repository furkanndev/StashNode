# Tek slayt indirme ve YouTube — plan

Spec: `../specs/2026-12-08-tarayici-eklentisi-design.md` (bu planla güncellenir). Her görev önce başarısız testle başlar.

## Kararlar (kullanıcı onayı: 2026-12-08)

- Kaydırmalı gönderide düğme **yalnızca ekrandaki** fotoğraf/videoyu indirir. Sağ tık ve ızgara küçük resmi gönderinin tamamını indirir.
- YouTube (5. aşama) X'ten öne alınır.
- Testlerden sonra `deploy.ps1` ile yüklenir.

## Görev 1: Ekrandaki slayt (yalnızca eklenti)

- `lib/instagram-link.js`: `findInstagramSlide({src, isVideo, transform, width}) -> {mediaId} | {video: true, index} | null`. `mediaId`, görsel adresindeki `ig_cache_key` (base64) değeridir ve sunucudaki dosya adında geçer.
- `lib/tracker.js`: `submit(url, tabId, want)`. Bitince `want` ile dosya seçilir; eşleşme yoksa hepsi iner (tahmin yok). Aynı gönderinin iki slaytı ayrı iş sayılır.
- `content/button.js`: `findLink` `{url, want}` döndürür; düğme durumu slayta göre tutulur.

## Görev 2: Sunucuda YouTube

- `url_utils`: `watch?v=`, `shorts/`, `youtu.be/` → `https://www.youtube.com/watch?v=ID`; `list=` atılır.
- `downloader`: yalnızca yt-dlp, `noplaylist: True`, en fazla 1080p, canlı yayın reddedilir, `youtube.txt` cookie.
- `config`, `entrypoint.sh`: `youtube` klasörü. `Dockerfile`: sabit sürümlü Deno (en az 2.3.0), yazılabilir önbellek.
- Web sayfası ve README metinleri.

## Görev 3: YouTube düğmesi

- `lib/youtube-link.js`: yalnızca ana oynatıcı, ortadaki Shorts veya video bağlantılı küçük resim; emin değilse `null`.
- `manifest.json` 0.2.0.
- "Hâlâ çalışıyor" zaman aşımı 30 dakikadan 3 saate çıkar (uzun videolar).

## Doğrulama

`pytest`, `node --test`, gerçek Instagram ve YouTube sayfalarında bağlantı bulma, sunucuda gerçek bir YouTube videosunun indirilmesi.
