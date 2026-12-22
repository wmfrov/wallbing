# wallbing

This is a gallery of Bing's image of the day that updates itself. It has 5,000+ photos going back to June 2018, including ones that Bing only showed in other countries, and it picks up the new ones every night.

[Take a look at the gallery here](https://wmfrov.github.io/wallbing/)

## What you can do with it

You can search for things like "coral reef", "red bridge", or "snowy village", and it will usually find matches even when those words aren't in the photo's title. You can also search by date, so `2024-03` shows you everything from March 2024.

If you'd rather browse, you can filter by color, subject, mood, season, time of day, location, and which country Bing showed the photo in. Picking two moods shows photos that match either one, and picking a mood and a season shows photos that match both.

Click a photo to see it full size and download the UHD version (some of the older ones only come in 1080p). The arrow keys move between photos, R picks a random one, and clicking one of the color swatches finds other photos with similar colors. The URL updates as you go, so you can send someone a link to a specific photo or search.

If you want to download the wallpapers to your computer instead, I have a separate project for that: [wallbing-fetcher](https://github.com/wmfrov/wallbing-fetcher)

## How it works

A GitHub Action runs every day at 08:17 UTC, checks Bing for new photos, and publishes the site to the `gh-pages` branch. There's no server and no database, it's just static files on GitHub Pages.

GPT-4o mini looks at each new photo and writes the tags and search terms, and it translates titles that aren't in English, so expect it to get the occasional country or season wrong. The colors don't use AI, they're pulled straight from the image with Pillow.

None of the photos are stored in this repo. They all load from Bing, so if Bing ever takes one down, it will disappear from the gallery too.

## Running your own

1. Fork the repo. Uncheck "Copy the `main` branch only" if you want to keep all of the existing photos. Otherwise you'll start with the last 8 days, because that's all we ask Bing for.
2. Add an `OPENAI_API_KEY` repository secret. This is optional, but without it new photos won't get any tags or colors, so they won't show up when you use the filters.
3. Open the Actions tab, enable workflows, and run "Update Bing wallpaper gallery". Scheduled workflows are off by default in a fork, so make sure this one is enabled if you want the daily updates.
4. Once that finishes, go to Settings > Pages and set it to deploy from the `gh-pages` branch.

## Working on the code

The build scripts are Python and the site is plain HTML, CSS, and JavaScript in `static/`. To set it up and run the tests:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 -m unittest discover -s tests -v
```

Just be careful with `build_gallery.py`, because it isn't a local preview. It pushes to `gh-pages` when it's done, so running it with a real token updates the live site.

There's more detail on the data files and how everything fits together in [CLAUDE.md](CLAUDE.md).

## About the photos

The photos belong to Microsoft/Bing and the photographers who took them, not me. They're here for personal, non-commercial use, and this project only links to them on Bing's CDN.

Bing only lists its last 8 days, so I found the older photos through archives kept by [zigou23](https://github.com/zigou23/Bing-Daily-Wallpaper), [npanuhin](https://github.com/npanuhin/Bing-Wallpaper-Archive), and [Zhu-junwei](https://github.com/Zhu-junwei/bing-wallpaper-archive).

The code is under the [MIT License](LICENSE), but that doesn't cover the photos.
