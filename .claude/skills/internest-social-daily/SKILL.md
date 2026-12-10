---
name: internest-social-daily
description: Daily Internest social production loop for TikTok, Instagram and Facebook: read yesterday's real numbers, write 3 platform-specific short videos (one per platform, each with its own cut, caption, hashtags and pinned comment), render them in Remotion with the hook on frame 0, QA them, and hand the founder an approval batch. Use whenever the user asks for today's/tomorrow's videos, "نزّل فيديوهات", a content batch, fixing reach/engagement, or why a post got no views, even if they do not name a platform.
---

# Internest social daily

Why this exists: launch week (8-10 Dec 2026) got 0% For You on TikTok and a 3-second average watch on Instagram. The causes were a blank first frame, silent files, 33-45 s slide videos, one file copied to three platforms, and no hand seeding. Full diagnosis and strategy: `founder/growth-reset-2026-12-10/` (00 diagnosis, 01 CMO, 02 growth, 03 batch, 04 SEO). Read 01 and 02 once per session before writing new items.

## The loop (one day = 3 videos)

1. **Numbers first** (5 minutes, read-only). TikTok Studio → Analytics → Overview: video views and the traffic source split (For You %). Content tab: per-post views; open any 0-view post and look for an "ineligible for For You" notice. Meta Business Suite → Insights → Content: per item views, reach, average watch time, follows. `/founder/growth/` on internest.app: visits and signups by `?from=`. Write the 5 lines that matter into `founder/growth-reset-2026-12-10/log.md` (date, platform, item id, views, hold = avg watch / length, For You %, clicks).
2. **Pick formats by data.** Formats: TikTok T1 tip, T2 POV, T3 timed question; Instagram I1 send-to-a-friend tip, I2 proof; Facebook F1 subtitled step, F2 interview question. After 7 days of data apply the CMO thresholds (keep: hold ≥40% on ≤15 s; kill a hook style after 3 posts under 25%). If a TikTok gets comments, the next TikTok is a reply video.
3. **Write items** into the batch JSON, schema exactly as in `03-batch.json`: `id, day, platform, time, format, compact:true, hook (≤7 words, frame 0), kind (list|quiz|chat|pov) + its fields, endLine, voiceScript|null, caption, hashtags, pinnedComment`. Each platform gets its own hook, length and caption; never the same caption twice. Keyword first in caption and in the hook (see 04 SEO). Hashtags: TikTok 3-4, Instagram ≤5, Facebook 0-2. Links only as `internest.app/follow/?from=tt|ig|fb` or `internest.app/join/?from=...`, in the pinned/first comment, never the caption.
4. **Render.** From the short path `C:/Users/engin/tools/rep01` (Windows paths over 260 chars break Remotion): `bash render-faceless.sh <batch.json> <id-filter>`. Output: `out/faceless/<id>.mp4`. The Faceless composition with `compact:true` gives hook (shown fully on frame 0) → body → end line + internest.app, 7-20 s.
5. **QA every file** before showing it: duration 7-20 s (`ffprobe`), frame 0 is the hook and not a blank background (extract it with ffmpeg and look), the end line is readable, Arabic is right-to-left and unclipped, and any code or quiz answer is correct. A file that fails gets fixed and re-rendered, not shipped.
6. **Approval batch.** Show the founder the three files and, per item, the caption, hashtags, pinned comment and time. Nothing is published, scheduled, deleted or replied to without his explicit yes for that batch.
7. **Posting path.** Videos leave the renderer with a silent track; they must never go out silent. The founder posts from the phone apps and adds a sound in-app (TikTok: a trending or Commercial Music Library sound; IG/FB: in-app audio) plus his voice note when the item has `voiceScript`. Put the day's files where his phone can reach them (his Google Drive). TikTok is posted natively from the app, not scheduled from the web, until the For You share is above 0%.
8. **Seed** (founder, 10 minutes): reply to every comment in the first hour, send the TikTok to 1-2 WhatsApp chats, the day's group line from `03-copy-notes.md`, 5 real comments on Egyptian student/career creators.

## Rules that never bend
- Content covers only what Internest does today: student profile, CV score out of 100 with fixes, AI skill tests (10 questions, 30-60 s each, plus a 15-minute practical task reviewed by a human), interview practice. No internships are published yet; startups are «جاية قريب» with no date.
- No invented stats, users, partners, testimonials or features. No job promises. No "first/best". Never the word «مراقب». No em dashes. No like-bait or giveaways. No paid ads or bought engagement without approval.
- Business identity is deferred: no company legal name.
- Reply to the founder in Egyptian Arabic, short.
