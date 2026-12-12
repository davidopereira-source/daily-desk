# Daily Desk: a free news front page

Refreshed every hour from free public sources (no API keys, no paid services):

- **United State's**: Politics, Music, Sports, Hollywood
- **Brasil**: Politics, Music, Sports, Cabaceiras (Brazilian film, TV and novelas; Cabaceiras is the "Roliúde Nordestina")
- **MSport's**: Soccer, Football (NFL), Basketball, Baseball, Hockey, Tennis, Golf, F1 and racing, UFC and boxing
- **WSport's**: Soccer, Basketball, Tennis, Golf, Volleyball, Softball, Hockey, UFC and boxing
- **RL Esports**: Rocket League matches and tournaments rated C-Tier or higher on Liquipedia, with start
  times shown in the viewer's time zone (`rl.py`)

## How "most interesting" is decided

Each story gets a score from three things:

1. **Recency**: a story's weight halves about every 12 hours; nothing older than 3 days is shown.
2. **Source**: major outlets (Reuters, AP, BBC, NYT, g1, Folha, ESPN, The Athletic and so on) count fully,
   well-known outlets count a bit less, everything else less again. Edit the lists in `feeds.json`.
3. **Coverage**: near-identical headlines from different outlets are merged into one story, and a story
   carried by several outlets ranks higher. The page shows "Also covered by…" links.

The same outlet is also nudged down when it would otherwise fill the top of a section.

## Files

- `feeds.json`: sections, topics, search terms and feed URLs. Change these to change what you see.
- `build.py`: fetches the feeds and writes `site/news.json` and `site/news.js` (Python 3, standard library only).
- `site/index.html`: the page.
- `.github/workflows/update.yml`: rebuilds and publishes the site every hour on GitHub Pages.

## Put it online for free (GitHub Pages)

1. Create a **public** repository on GitHub and upload all of these files (keep the `.github` folder).
2. In the repository, open **Settings → Pages** and set **Source** to **GitHub Actions**.
3. Open **Actions → Update news → Run workflow** once. After a minute the site is live at
   `https://<your-username>.github.io/<repo-name>/` and updates itself every hour.

## Run it on your own computer

```
python3 build.py
```

Then open `site/index.html` in your browser. Run the command again whenever you want fresh news.

## Notes

- Most headlines come through Google News search feeds, whose terms allow personal, non-commercial use.
  If you plan to run ads or make money from the site, switch those topics to publishers' own RSS feeds.
- If a feed is down, the build skips it and carries on.
