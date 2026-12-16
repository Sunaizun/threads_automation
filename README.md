# Threads auto-poster (GitHub Actions)

Write posts in `posts/queue.txt`. Every day GitHub publishes the top one to Threads
and moves it to `posts/posted.txt`. Free, no server needed.

## 1. Create a Meta app (one time, ~15 min)
1. Go to https://developers.facebook.com → **My Apps → Create App**.
2. Choose the **"Access the Threads API"** use case.
3. In the use case settings, add permissions `threads_basic` and `threads_content_publish`.
4. Under **App roles → Roles**, add your Threads account as a **Threads Tester**,
   then accept the invite in the Threads app: Settings → Account → Website permissions → Invites.
   (Testers can post without app review — enough for your own account.)

## 2. Get a long-lived token
1. In the app dashboard open **Use cases → Threads API → Settings / User Token Generator**
   and generate a token for your account (valid 1 hour).
2. Exchange it for a 60‑day token:
   ```
   https://graph.threads.net/access_token?grant_type=th_exchange_token&client_secret=APP_SECRET&access_token=SHORT_TOKEN
   ```
   (Open it in a browser or with curl. Copy `access_token` from the answer.)
3. Find your user id:
   ```
   https://graph.threads.net/v1.0/me?fields=id,username&access_token=LONG_TOKEN
   ```

## 3. Set up the GitHub repo
1. Create a **private** repo and upload these files (keep the folder structure).
2. Repo → **Settings → Secrets and variables → Actions → New repository secret**:
   - `THREADS_ACCESS_TOKEN` – the long-lived token
   - `THREADS_USER_ID` – your id from step 2.3
   - `GH_PAT` – (for auto-refresh) a fine-grained GitHub token for this repo with
     **Secrets: Read and write** permission
3. **Actions** tab → enable workflows.

## 4. Test
Actions → **Post to Threads** → **Run workflow** → tick *dry run* first.
If the log shows your post, run it again without dry run. Check Threads!

## Writing posts
- Separate posts with a line containing only `---`.
- Max 500 characters per post.
- Optional first line `image: https://...` – must be a public direct image link.

## Changing the schedule
Edit the `cron` line in `.github/workflows/post-to-threads.yml`. Times are **UTC**
(Kazakhstan = UTC+5). Examples:
- `"0 4 * * *"` – every day 09:00 Almaty time
- `"0 4,13 * * *"` – twice a day, 09:00 and 18:00
- `"0 4 * * 1-5"` – weekdays only

Note: GitHub may start scheduled runs some minutes late, and pauses schedules in
repos with no activity for 60 days (the bot's commits usually count as activity).

## Token expiry
Tokens last 60 days. `refresh-threads-token.yml` refreshes it twice a month
automatically. If it ever expires, repeat step 2 and update the secret.

## Image posts (second schedule)
`post-images.yml` posts from `posts/image-queue.txt` every day at 18:00 Kazakhstan time
(the text posts stay at 09:00). Both never run at the same time.
Any post in either queue can have a picture: text shows on top, picture below.

### Three post styles - choose one per post with a `style:` line
Put `style:` (and for news, `label:`) at the very top of a post, before the `image:` lines.
No `style:` line = `facts`.

**A - `style: facts`** (photo + red highlighted headline + gold "DIVE INTO MASTERPIECES" line)
```
style: facts
image: find Great Wave Hokusai | THE *GREAT WAVE* ISN'T A PAINTING | Hokusai · around 1831
Caption text... #art
```

**B - `style: news`** (white category pill + yellow highlighted headline + DIM logo at the bottom)
```
style: news
label: ANIME NEWS
image: images/frieren.jpg | *FRIEREN* SEASON 2 IS OUT NOW | Streaming worldwide
Caption text... #anime
```

**C - `style: ranking`** (2-16 pictures in ONE image, each with its name and a big #1, #2...)
```
style: ranking
image: find Mona Lisa Louvre | Mona Lisa
image: find Van Gogh Starry Night | Starry Night
image: find Munch The Scream | The Scream
image: find Great Wave Hokusai | The Great Wave
Caption text... #art
```
4 pictures = 2x2 grid, up to 9 = 3x3, up to 16 = 4x4.

### Headline rules (styles A and B)
- `image: SOURCE | HEADLINE | small line` - the small line is optional (date, source).
- Put *stars* around words to highlight them (red in A, yellow in B).
- **Carousel:** write 2-20 `image:` lines in one post. Slides get a SWIPE badge.

### Where the picture comes from (the part before the first `|`)
| Source | What happens |
|---|---|
| `images/my-picture.jpg` | your own file from the `images/` folder |
| `https://...` | a picture from a public link |
| `find Great Wave Hokusai` | a **free** picture from Wikimedia Commons (public domain or Creative Commons); the photo credit is added to the post |
| `ai a stormy sea at dawn` | an AI picture (needs the `OPENAI_API_KEY` secret; costs money) |
| `card` | no photo: dark background. Without a headline it draws a "Did you know?" card from the post text |

If a picture can't be found or made, the card is still made on a dark background,
so a post never goes out broken. A dry run shows every picture that was chosen.

Tips:
- `find` works best for art, nature, history, places and well-known people.
- Anime and film stills, posters and character art belong to the studios and are
  not on Wikimedia. To use them, download the picture yourself, put it in `images/`
  and use its path (your choice and your responsibility). `card` is the safe option.
- Search words are best in English and specific: `find Van Gogh Starry Night`.

### The repo must be public
Threads downloads pictures from GitHub's public link (`card`, `ai` and your own files).
Secrets (your token) stay hidden even in a public repo.
Settings - General - Danger Zone - Change visibility - Public.

### AI pictures with Gemini (Nano Banana)
Write `ai` as the picture source, and Gemini draws a background for the card:
```
style: news
label: ANIME NEWS
image: ai | *A NEW SAMURAI ANIME* IS COMING IN 2027 | Studio name · 2027
image: ai a lone swordsman on a cliff at sunset | ...   (optional: your own scene idea)
```
The prompt is built automatically from the ready-made template in `brand/ai-prompt.txt`
plus the post's headline and caption. Edit that file to change the look of every AI picture.

Setup (one time):
1. Go to https://aistudio.google.com, sign in, click **Get API key → Create API key**.
2. Image models usually need **billing turned on** for the key's project (each picture costs money;
   see Google's pricing page).
3. GitHub repo → Settings → Secrets and variables → Actions → New secret
   `GEMINI_API_KEY` = your key.
4. Optional: to pick the model yourself, add a **variable** (Variables tab, not Secrets)
   `GEMINI_IMAGE_MODEL`, e.g. `gemini-nano-banana-3`. Without it the script tries
   Nano Banana 3 first and falls back to Nano Banana 2.1.

If Gemini is not set up or refuses a prompt, the card is still made on a dark background.
The prompt asks for ORIGINAL characters: AI pictures will not show real anime
characters (that would copy the studios' work); they show the mood of the news.

Only post pictures you made yourself or have the right to use.
