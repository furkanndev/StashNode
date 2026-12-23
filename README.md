# StashNode

A lightweight media downloader that runs in Docker on a home server. Using iOS Shortcuts, it downloads content in the background from Instagram (Reels, posts/carousels, stories), X (video/photo/GIF posts), TikTok (video/photo), Facebook (video, reel, single photo) and YouTube (single videos and Shorts, up to 1080p; also just the sound as MP3, the subtitles or the cover) and saves it as ready-to-play `.mp4` / `.jpg` / `.gif` files in a folder you can share over Samba.

## Features

* **Single container, low resource use:** Python (FastAPI + `yt-dlp` + `gallery-dl` + `ffmpeg` + SQLite). No external database or Redis; about 50 MB of RAM when idle.
* **Instant response (async queue):** `POST /download` validates the URL, queues it and returns `202 Accepted` within milliseconds, so the iOS share sheet closes without waiting.
* **iOS & Samba playback guarantee:** Produces `.mp4` files with `H.264 (avc1) + AAC + faststart`. If the source is VP9/AV1, `ffmpeg` converts it automatically; if it is already compatible, it is copied quickly without spending CPU.
* **X GIFs:** X serves GIFs as silent MP4s; StashNode converts them to looping `.gif` files with `ffmpeg` (the file is much larger than the MP4 and limited to 256 colors). If conversion fails, it saves the `.mp4` instead.
* **Atomic file writes:** Downloads are finished in `data/tmp/` first and then moved into the shared folder atomically, so iOS never sees a half-written file.
* **Duplicate protection:** Strips tracking parameters (`?igsh=`, `?s=`, `?t=`, `utm_*`) and does not download the same video twice. If you delete the file over Samba, you can download it again.
* **Profile watch:** Add X, Instagram, TikTok or YouTube profiles and get a phone notification (ntfy and/or Telegram) when they share a new post or story, or change their profile photo (not on Instagram). It only notifies; nothing is downloaded. See [Profile Watch](#profile-watch).
* **Settings page:** Notification channels, profile watch options and cookie files can be set from the web interface, behind a password of their own, without a restart. See [Settings Page](#settings-page).
* **Cookie hot-reload:** Drop `config/cookies/instagram.txt`, `x.txt` or `facebook.txt` in place and they are picked up without restarting the container.

---

## Folder Layout

```text
downloads/
  ├── instagram/
  │   ├── *.mp4 / *.jpg   # Reels and posts (the folder to expose over Samba)
  │   └── stories/        # Instagram stories and highlights
  ├── x/                  # X videos, photos and GIFs
  ├── tiktok/             # TikTok videos and photos
  └── facebook/           # Facebook videos, reels and photos
config/
  └── cookies/            # Optional instagram.txt, x.txt, tiktok.txt and facebook.txt (stories sent to the server require instagram.txt)
      └── watch/          # Optional instagram.txt used only by profile watch (see "Profile Watch")
data/                     # SQLite job history and temporary work area
```

---

## Setup (Home Server / Docker)

1. Create the environment file:
   ```bash
   cp .env.example .env
   ```

2. So that file permissions match your Samba user, run `id` on the server and write the `PUID` and `PGID` values into `.env` (default `1000:1000`). Optionally set an `API_KEY`.

3. Build and start the container:
   ```bash
   docker compose up -d --build
   ```

4. Check that it is healthy:
   ```bash
   curl http://localhost:8484/health
   ```

---

## Downloading to Other Disks (Depot and External Disks)

To download to another disk, mount that disk into the container as `/app/depo` or `/app/diskler`, then choose it with the `folder` field in the request. These paths sit outside the downloads folder, so empty `Depo` and `Diskler` folders are not created on the main disk:

| `folder` | Where it goes |
| :--- | :--- |
| empty | Main disk (`instagram/`, `x/`, `tiktok/`, `facebook/`) |
| `Depo` | Under `/depo/StashNode/`: `instagram/`, `instagram/stories/`, `x/`, `tiktok/`, `facebook/` (Samba: **Depo → StashNode**) |
| `Diskler/<DiskName>` | Same structure under `/mnt/nextloom/<DiskName>/` |
| `Depo/videos` (subfolder) | Directly into `/depo/StashNode/videos`, without per-platform folders |

### Server side (once)

1. Create the depot folder as the user the container will use (without `sudo`). If Docker creates it, it will be owned by `root` and not writable:
   ```bash
   mkdir -p /depo/StashNode
   ```
2. Add these to the `volumes` list in `docker-compose.yml` (in a NextLoom install the file is `~/nextloom/services/apps/stashnode/docker-compose.yml`):
   ```yaml
         - /depo/StashNode:/app/depo
         - /mnt/nextloom:/app/diskler:rslave
   ```
   `rslave` makes a disk that is plugged in later visible without restarting the container.
3. Recreate the container:
   ```bash
   cd ~/nextloom/services/apps/stashnode && docker compose -p hlapp-stashnode up -d
   ```

> If you use the old lines (`/app/downloads/Depo`, `/app/downloads/Diskler`), replace them with the new ones and recreate the container, then remove the **empty** `Depo` and `Diskler` folders left in the main downloads folder with `rmdir`.

> If you **reinstall** StashNode from the NextLoom panel, this file is rewritten from scratch; add the two lines again.

### External disk

Plug the disk into the server and add it from the NextLoom panel's disk screen; the panel mounts it under `/mnt/nextloom/<DiskName>`. Remove it in the panel before unplugging. If an `ext4` disk is not writable, turn on the panel's ownership option when adding the disk.

In folder names, Turkish letters and spaces are simplified and leading/trailing `_ - .` are stripped; use only English letters and digits when naming a disk.

---

## Web Interface (PC and any browser)

Open the StashNode address in a browser. Paste the link on the **Download** tab and optionally type a folder. The page tracks the result, lists recent downloads and offers a **Retry** button for failed ones. Files are saved to the download folder on the server, not to the device you are browsing from. If `API_KEY` is set, the page asks for the key.

**If the address or port changes:** Addresses on the page are generated from the address you opened it with, so they update by themselves. Shortcuts on your phone, bookmarks and the examples in this file do not; change them by hand.

---

## Settings Page

The **Settings** tab of the web interface sets the notification channels, the profile watch options and the cookie files. Changes apply at once; the container does not have to be recreated.

* **Password:** the first visit asks you to choose one (at least 8 characters). Whoever opens the tab first chooses it, so do this right after installing. Only this tab and the notification settings in the browser extension ask for it: downloads, the iOS Shortcut and the rest of the extension work as before. A session lasts 12 hours and ends when the server restarts or the browser tab closes (in the extension: when the browser closes).
* **Forgotten or changed password:** remove it on the server, then choose a new one on the page. Saved settings stay.
  ```bash
  docker exec stashnode python -m app.settings_store reset-password
  ```
  In a NextLoom install the container is called `hlapp-stashnode`.
* **Page or environment:** a section saved on the page (ntfy, Telegram or profile watch) replaces all of its environment variables. **Remove** goes back to them.
* **Cookie files:** choose the `cookies.txt` for a site; the file must contain a valid login for it. Only that site's lines are stored, even if the export contains every site you use. Files placed by hand in the folders below also show up here.
* **Secrets:** tokens and cookies are never shown again once saved. They are stored unencrypted on the server (`data/stashnode.db` and `config/cookies/`), like the values in a compose file.

## Android

1. If the address is `https`, install the server's root certificate as a **CA certificate**.
2. The easiest way: open the web interface in Chrome, choose **⋮ → Add to Home screen**, and paste the link you copied.
3. For one-tap sharing from the share menu you can use the **HTTP Shortcuts** app; the steps are in the **Android** tab on the home page (not yet tested on a device).

---

## Browser Extension (Brave / Chrome / Firefox)

On Instagram, YouTube, X, TikTok and Facebook, a download button appears when you hover over a video or photo; the file is saved to this computer's `Downloads/StashNode/` folder. The server does the downloading; once the file has fully arrived on the computer, the server's copy is deleted. Files that were already on the server (downloaded via the Shortcut or the web page) are left alone. If a download is interrupted or fails, the copy stays on the server. The switches on the extension's **Download** tab turn the button off for each site separately, in this browser only.

**Brave / Chrome**

1. Open `brave://extensions` (`chrome://extensions` in Chrome) and turn on **Developer mode**.
2. Choose **Load unpacked** and select the `extension` folder in this repository.
3. On the extension's **Details → Extension options** page, enter the server address (and the API key if you have one) and press **Test connection**. With a self-signed certificate, the root certificate must be installed in Windows.
4. Refresh any open site tabs.

**Firefox (128 and later)**

1. Go to `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on** → select `extension/manifest.json`.
2. On `about:addons` → StashNode → **Preferences**, enter the server address.
3. A temporary add-on is removed when Firefox closes. For a permanent install you need to have the extension signed as "unlisted" with your Mozilla account ([addons.mozilla.org](https://addons.mozilla.org/developers/)).

On Facebook and TikTok, no button appears for a post whose link cannot be found on the page; open the post on its own page. Content that requires login needs the matching file under `config/cookies/` on the server (`instagram.txt`, `x.txt`, `tiktok.txt`, `facebook.txt`, `youtube.txt`).

Where no button appears, right-click the post link and choose **Download with StashNode**. On a swipeable post, the button downloads only the photo or video currently on screen; to get the whole post, right-click the post's date link. If the item on screen cannot be determined, everything is downloaded. Private accounts do not use your browser session; they need `config/cookies/instagram.txt` on the server.

**Two tabs.** The toolbar icon opens a small window with a **Download** and a **Watch** tab; the settings page shows the same two as separate pages, below the server connection. Its **Watch** page also has the notification settings: Telegram and ntfy (behind the server's [settings password](#settings-page)) and the desktop notifications of this browser. **Download** holds the switches of the download button. **Watch** holds one switch per watched platform (Instagram, X, TikTok, YouTube) and the watch list: each account's status, **Check now**, **Pause** and **Remove**. Paste a profile link into the box above the list and the account is added at once (a typed link: press Enter). The watch switches live on the server: switching a platform off stops its checks and its phone notifications for everyone who uses the server, drops the ones waiting to be sent, and keeps its accounts on the list.

**YouTube.** On YouTube the download button opens a small menu: **Video**, **Sound (MP3)**, **Subtitles** (`.srt`), **Cover photo** (saved as `<title> - kapak.jpg`) or, on a playing or paused video, **Screenshot**. The screenshot is the scene on screen as a `.png` in the video's current quality (pause first); it works without the server. The menu also opens while something is being saved, so more can be picked from the same video, and then has **Pause** and **Stop** too. The **Download** page of the settings sets the MP3 quality (128, 192 or 320 kbps) and the subtitle language, and can add the subtitles and the cover to every video or MP3. Subtitles written by people are preferred; otherwise YouTube's automatic ones are used, and if the video has none in that language a notification says which there are. Right-clicking a video's link on YouTube offers the sound, the subtitles and the cover too. MP3, subtitles and covers need a server of version 1.6.0 or newer.

**Profile watch from the browser.** On an Instagram, X, TikTok or YouTube profile page, click the StashNode icon: the **Watch** tab of the small window names that account, with a **Watch** button that adds it to the server's watch list (**Watching ✓** once it is there; remove it in the list below). The account is offered only while its platform's switch is on, and not on post, reel, story, tweet or video pages. Nothing about watching is added to the sites' own pages. New items are also shown as notifications on this computer, about every 5 minutes while the browser is open, without pictures; clicking one opens the item. A switch on the settings page turns them off for this browser only (if the extension is in two browsers, each shows them). For all of this the extension talks only to your StashNode server, never to the sites themselves, so your signed-in accounts are not used.

**Instagram stories and highlights** are saved by the extension itself, straight from the page you are watching, without the server. The extension keeps a copy of the story data that Instagram loads into the page anyway (it reads the page's own requests from inside the page; it makes no API calls of its own), and the browser then downloads the file from Instagram's media servers. Your session never leaves the browser and no cookie file is needed, so the risk to your account is low, though not zero. The part that reads the page's requests runs on Instagram even when the Instagram switch on the Download tab is off; only the button follows the switch. The button saves the story on screen; on a highlight, if the item on screen cannot be determined, the whole highlight is saved. After installing or reloading the extension, refresh open Instagram tabs: stories loaded before that cannot be saved. These files go only to this computer's `Downloads/StashNode/` folder, not to the server.

---

## iOS Shortcut Setup — Detailed Step-by-Step Guide

> A short guide (iPhone, Android, PC) and a copyable server address are also on the StashNode home page (`GET /`).

### First: which address and port?

| Setup | Address to use on the phone |
| :--- | :--- |
| Plain `docker compose` (the file in this repository) | `http://<SERVER_IP>:8484` (can be changed with `PORT`) |
| Behind a panel or reverse proxy (e.g. NextLoom + Caddy) | The HTTPS address and port the panel gives you, e.g. `https://<SERVER_IP>:18203` |

In a panel setup, the `127.0.0.1:...->8484` port shown by `docker ps` is reachable only from inside the server; do not use it on the phone. Use your own address in the examples below.

**HTTPS certificate:** If the server uses a self-signed certificate, first install the root certificate on the iPhone (**Settings → General → VPN & Device Management**), then trust it under **Settings → General → About → Certificate Trust Settings**. In the NextLoom panel the certificate is downloaded from the **Install certificate on device (Android / iPhone)** card. Without this, the shortcut fails with an SSL error.

The steps below follow the **English** interface of the iPhone **Shortcuts** app and are explained from scratch in full detail.

**Action order** (iPhone screenshots; prepared from the menu-based shortcut with the menu section removed)**:**

<img src="app/assets/guide/kestirme-normal-en.png" alt="Action order of the basic shortcut" width="360">

### Stage 1: Create the shortcut and enable the share sheet

1. Open the **Shortcuts** app on your iPhone.
2. Tap the **`+`** (plus) button at the top right.
3. Tap the name **"New Shortcut"** at the top → choose **Rename** → name it **`StashNode`** and tap **Done**.
4. Tap the **`ⓘ`** (Info) icon at the bottom (or top) of the screen.
5. Turn **Show in Share Sheet** **on (green)**.
6. Tap the **Receive** row that appears right below it:
   - Leave only **URLs** and **Text** on; you can turn the rest off.
   - Tap **Done** at the top right to leave.

### Stage 2: Take the link from both the share sheet and the clipboard

With this structure the shortcut works **both ways**:
- In Instagram / X / Facebook, **Share → StashNode** takes the link directly.
- If you use TikTok from Safari, after **Share → Copy Link** tap the StashNode icon on the home screen and it takes the link from the **clipboard**.

1. Tap the search box at the bottom (**Search Actions**), type **`If`** and tap the **If** action to add it.
2. Tap the grey **`Input`** (or `Condition`) field in the added **If** row:
   - Choose **`Shortcut Input`** from the list.
   - Tap the condition next to it and choose **`does not have any value`**.
   - *(Meaning: "If no link came from the share sheet, i.e. I opened the shortcut directly from the home screen...")*
3. Now add an action between **`If`** and **`Otherwise`**:
   - Type **`Get Clipboard`** in the search box and add it.
   - Press and hold the **Get Clipboard** block and drag it right under the **`If`** row (between `If` and `Otherwise`).
4. Now add an action between **`Otherwise`** and **`End If`**:
   - Type **`Text`** in the search box and add it.
   - Drag the **Text** block between **`Otherwise`** and **`End If`**.
   - Tap inside the **Text** block → choose **`Shortcut Input`** from the variable bar above the keyboard → tap **Done**.

### Stage 3: Send the request to the server (`Get Contents of URL`)

1. Type **`Get Contents of URL`** in the search box and add it (make sure it is below the **`End If`** row).
2. Tap the blue **`URL`** field in the added block and type your server address (make sure it ends with **`?wait=true`**):
   ```text
   <SERVER_ADDRESS>/download?wait=true
   ```
   `<SERVER_ADDRESS>` is the address from the table above, including `http://` or `https://`. *(Examples: `http://192.168.1.100:8484`, or behind a panel `https://192.168.1.100:18203`.)*

   > **If you get a "Conversion" error:** the expected response did not come from the server. Check the `https`/`http` part and the port.
3. Tap the small **`⌄`** (down arrow) icon on the right of the same block to open the details:
   - **Method:** tap and choose **`POST`**.
   - **Headers:** if you set an `API_KEY` in the server's `.env`, open this and tap `Add new header` (`Key`: `X-API-Key`, `Text`: `<YOUR_API_KEY>`). If you do not use an `API_KEY`, leave this empty.
   - **Request Body:** tap and choose **`JSON`**.
4. **Setting up the JSON field (the most important part):**
   - Tap **`+ Add new field`** → choose **`Text`**.
   - This opens **a single row** with a left and a right side:
     - Tap the **left side** (where it says `Key`) and type **`url`** in lowercase.
     - Tap the **right side** (where it says `Text`) → choose **`If Result`** from the variables above the keyboard.
   - **Note:** `Key` and `Text` must not be two separate rows! You should see `url` on the left and `If Result` on the right in a single row.

*(If you always want to download to the same folder: add a second row with `+ Add new field` → `Text`, with `folder` on the left and, for example, `Depo` on the right. To choose each time, see the section below.)*

### Optional: choose a disk and folder when downloading

<img src="app/assets/guide/kestirme-disk-secmeli-en.png" alt="Action order of the shortcut with a disk menu" width="360">

*(The image was prepared from iPhone screenshots; in it the Prompt is empty and there is no external disk option. Menu names can differ by iOS version, and the external disk option has not been tested on a device. The "Downloading to Other Disks" setup above must be done first.)*

1. Add a **`Choose from Menu`** action between **`End If`** and **`Get Contents of URL`**.
2. In the **Prompt** field type `Where to?`; name the options `Main disk`, `Depo`, `External disk`.
3. Put a **`Text`** action under each option:
   - `Main disk`: leave empty.
   - `Depo`: `Depo`
   - `External disk`: `Diskler/<DiskName>` (skip this option if you have no external disk).
4. In the JSON of **`Get Contents of URL`**, tap **`+ Add new field`** → **`Text`**: `folder` on the left, and on the right choose **`Menu Result`** from above the keyboard. The `url` row stays `If Result`.

If you prefer typing it by hand, use **`Ask for Input`** instead of the menu and choose **`Provided Input`** in the `folder` field.

### Stage 4: Show the download result as a notification

1. Type **`Get Dictionary Value`** in the search box and add it (it must be below **`Get Contents of URL`**):
   - **Get:** leave as `Value`.
   - Tap where it says **`Key`** and type **`message`** in lowercase.
   - Tap where it says **`Dictionary`** and choose **`Contents of URL`**.
2. Type **`Show Notification`** in the search box and add it:
   - Tap the text field inside it and choose **`Dictionary Value`**.
   - *(Note: if the banner notification does not appear, enable `Settings → Notifications → Shortcuts` on the iPhone. Or use the **`Show Alert`** action instead of `Show Notification` and turn off its `Show Cancel Button` option; the result then always appears as a window in the middle of the screen.)*

### Stage 5: Add to the home screen and use it

1. Tap the **`ⓘ`** (Info) icon at the bottom → choose **Add to Home Screen** to put it on your home screen.
2. **Usage:**
   - **Instagram / X / Facebook:** on a post, choose **Share** → **StashNode**.
   - **TikTok (from Safari):** tap **Share → Copy Link** on the video → tap the **StashNode** icon on the home screen.
   - Within a few seconds a notification appears, either `"Downloaded: ..."` or, on error, `"Download failed: ..."`.

> **Using it away from home:** The server is not exposed to the internet, so on mobile data turn on a **WireGuard** or **Tailscale** VPN connected to your home network and the same shortcut works without problems.

---

## Facebook

Supported links: reels, `watch` and page videos, posts that contain a video, single photos and share links (`/share/...`, `fb.watch`). Stories and whole albums are not supported; for a post with photos, open the photo and send its link. Content that is not public needs `config/cookies/facebook.txt`.

---

## Profile Watch

StashNode can keep an eye on X, Instagram, TikTok and YouTube profiles and notify your phone when one of them shares a new post or story or changes its profile photo. It is a separate feature from downloading: it **only notifies**. The notification links to the post; download it the usual way if you want it.

### Adding profiles

Open the web interface and use the **Profile watch** section: paste a profile link (`instagram.com/user`, `x.com/user`, `tiktok.com/@user`, `youtube.com/@channel`) and press **Add**. Everything already on the profile counts as seen, so you are not flooded with old posts. Each account can be checked now, paused or removed, and **Recently found** lists what was found lately.

The server checks X and YouTube profiles about every 5 minutes (`WATCH_FAST_INTERVAL_MINUTES`, at least 5) and Instagram and TikTok profiles about every 45 minutes (`WATCH_INTERVAL_MINUTES`, at least 15), with random gaps between checks; a long watch list stretches the short interval. Both can be changed on the [Settings page](#settings-page). If X starts refusing the checks, make its interval longer. It looks only at an account's **five newest posts** (pinned old ones do not count) and at all of its current stories; if more than five posts appear between two checks, the older ones are not announced. More than three new items from one account in one round arrive as a single summary ("5 yeni story"). If an account cannot be checked three times in a row you get one warning, and another when it works again.

On X, TikTok and YouTube the **profile photo** is looked at about twice a day, and on **Check now**. The photo in place when watching starts counts as seen; a new one is announced with its picture. Removing the photo is not announced on X. A photo that cannot be read shows as an error in the list but sends no warning.

### Notifications: ntfy and Telegram

Set one or both on the [Settings page](#settings-page), on the **Watch** page of the browser extension's settings, or with the environment variables below followed by recreating the container. Without any channel, new items only show in the web interface.

* **ntfy:** install the ntfy app on your phone and subscribe to a topic with a hard-to-guess name. Set `NTFY_URL` (for example `https://ntfy.sh`, or your own ntfy server) and `NTFY_TOPIC`. `NTFY_TOKEN` is optional, for servers that need an access token.
* **Telegram:** create a bot with [@BotFather](https://t.me/BotFather) and set `TELEGRAM_BOT_TOKEN`. Send your bot a message; **Find** on the Settings page then fills in the chat id. (For `TELEGRAM_CHAT_ID`, open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`.)

Use **Send a test notification** in the web interface to check the setup. `WATCH_ENABLED=false` turns watching off.

### What needs a cookie

| Platform | Posts | Stories | Profile photo | Cookie |
| :--- | :--- | :--- | :--- | :--- |
| Instagram | Posts and reels | Yes | Not watched: Instagram does not show it without a login | Needed for stories (`watch/instagram.txt`). Posts are tried without one first; Instagram usually refuses that, and then the same cookie is used |
| X | The account's own posts (not reposts or replies) | — | Yes | Never used. X shows visitors only part of a profile and may refuse at times; private accounts cannot be watched |
| TikTok | Videos and photos | When TikTok shows them to visitors | Yes | Never used |
| YouTube | Videos and Shorts, from the channel's public feed | — | Yes | Never used |

Upload the Instagram watch cookie on the [Settings page](#settings-page), or put it in **`config/cookies/watch/instagram.txt`** (Netscape format as in [Adding Cookies](#adding-cookies-if-instagram--x--facebook-fail)). It is used only by profile watch and **does not change how downloads work**; downloads keep using `config/cookies/` alone. Without it, stories show **login required** and start on their own once the file is in place. An `x.txt` or `tiktok.txt` left in that folder by an older version is ignored.

> **Use a secondary account for the watch cookie, never your main account.** Automated checking breaks the platforms' terms of use, and the account whose cookie is used may be limited or banned. Keep the watch list short and the Instagram interval long.

## Adding Cookies (If Instagram / X / Facebook Fail)

Instagram may block anonymous server requests, and age-restricted content on X may require a session. Instagram shows stories and highlights only to a signed-in viewer, so they need `instagram.txt` when they are sent from the iOS Shortcut or the web page (the browser extension does not need it).

1. For safety, sign in to the site in a browser with a **secondary/throwaway account** and export the cookie file with an extension that exports Netscape-format `cookies.txt` (e.g. *Get cookies.txt LOCALLY*).
2. Upload it on the [Settings page](#settings-page) under **For downloads**, or put the file at this location on the server (no container restart needed):
   * `config/cookies/instagram.txt`
   * `config/cookies/x.txt`
   * `config/cookies/facebook.txt`
3. To trigger a failed job again:
   ```bash
   curl -X POST http://localhost:8484/jobs/<JOB_ID>/retry
   ```

---

## API Summary

If `API_KEY` is set in `.env`, all endpoints except `/health` require an `X-API-Key: <KEY>` or `Authorization: Bearer <KEY>` header.

| Method & Path | Description |
| :--- | :--- |
| `GET /` | Web interface, setup guide and icon (`/icon.png`, `/favicon.ico`) |
| `GET /health` | Service status, `yt-dlp` version, queue size and cookie status |
| `POST /download` | Queues a video with a `{"url": "..."}` body (`202`, or `200` if it already exists). For YouTube, `"format"` can be `mp3` (or `mp3:128`, `mp3:192`, `mp3:320`), `subtitles:<language>` such as `subtitles:en`, or `thumbnail` instead of the video |
| `POST /jobs/{id}/pause` · `resume` · `cancel` | Pauses, resumes or cancels an unfinished job (pausing keeps the partial file) |
| `POST /download?wait=true` | Waits until the download finishes and returns the result (handy for debugging) |
| `GET /jobs?limit=20&status=failed` | Lists recent job records and any error messages |
| `GET /jobs/{job_id}` | Returns the details of a single job |
| `GET /jobs/{job_id}/files/{index}` | Sends the downloaded file to the client (index starts at 0; used by the browser extension) |
| `POST /jobs/{job_id}/discard` | Deletes the files and record of a completed job requested with `"temporary": true`; other jobs are untouched |
| `POST /jobs/{job_id}/retry` | Requeues a failed/completed job |
| `GET /watch` | Profile watch state: channels, watch cookie, platform switches, watched profiles and their status |
| `PUT /watch/platforms/{platform}` | Switches watching of `instagram`, `x`, `tiktok` or `youtube` with an `{"enabled": true}` body; answers like `GET /watch` |
| `POST /watch/profiles` | Adds a profile with a `{"url": "..."}` body (`400` for a non-profile link, `409` if already watched) |
| `DELETE /watch/profiles/{id}` | Stops watching a profile |
| `POST /watch/profiles/{id}/pause` · `resume` · `check` | Pauses, resumes or checks a profile now (`check` at most every 2 minutes) |
| `GET /watch/profiles/{id}/items?limit=20` | Items recently found on a profile |
| `POST /watch/test-notification` | Sends a test notification to every configured channel |
| `GET /settings/status` · `POST /settings/password` · `POST /settings/login` | Whether a settings password exists, choosing the first one, and opening a session (`{"token": "..."}`) |
| `GET /settings` · `PUT`/`DELETE /settings/{ntfy, telegram, watch}` · `PUT`/`DELETE /settings/cookies/{watch, download}/{site}` | Settings page; need the session in an `X-Settings-Token` header |
| `GET /watch/notifications?after=<id>` | New items as ready notifications, for the browser extension (without `after`: only the current `last_id`) |

## Version and Build Number

Shown next to the title and at the bottom of the home page, and in `/health` and `/docs`. The version is the `VERSION` value in `app/version.py`. The browser extension (`extension/manifest.json`) and the Docker image (the `org.opencontainers.image.version` label in the `Dockerfile`, which Docker panels show) carry the same number; raise all three together, `tests/test_version.py` fails when they differ. The build number is the git commit count. Since `.git` is not shipped to the server, the number is added to the package as an `app/BUILD` file; if you run `docker build` by hand, the build shows as `dev`.

## Updating `yt-dlp`

Instagram and X change their APIs from time to time. If the downloader breaks, just rebuild the image:

```bash
docker compose build --no-cache && docker compose up -d
```
