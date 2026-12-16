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
(the text posts stay at 09:00). Both use the same script and never run at the same time.

1. Put the picture in the `images/` folder (JPEG or PNG, under 8 MB; 1080×1350 looks best).
2. Add a post to `posts/image-queue.txt` with the picture's path on the first line:
   ```
   image: images/my-picture.png
   Your caption here #hashtags
   ```
3. Commit and push.

**The repo must be public** for this, because Threads downloads the picture from
GitHub's public link. Your token stays safe: secrets are never visible, even in a
public repo. Only the files (posts, pictures, script) become visible.
If you'd rather keep the repo private, use a full public link instead:
`image: https://...` (from any image host).

Only post pictures you made yourself or have the right to use.
