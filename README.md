# Timeline Recap

Turn your Google Maps Timeline into a short vertical travel video. Months tick by, routes draw themselves, and your city count climbs.

| 3D globe (default) | Flat map (`--style map`) |
|---|---|
| ![Satellite globe style](examples/globe.webp) | ![Flat map style](examples/sample.webp) |

Both samples show an invented trip.

## Make yours with Claude

1. Export your Timeline file ([how to](#get-your-timeline-file)).
2. Open a new chat in [Claude](https://claude.ai) and attach the file.
3. Paste this:

> Use https://github.com/kairothq/timeline-recap to make my travel recap video from the attached Timeline file. Follow the repo's CLAUDE.md.

For the flat map instead, add "in the flat map style".

Claude needs code execution turned on, with network access to GitHub and package managers.

## Make yours on a computer

Needs Python 3.9 or newer.

```bash
git clone https://github.com/kairothq/timeline-recap
cd timeline-recap
pip install -r requirements.txt
python make_recap.py /path/to/Timeline.json
python make_recap.py /path/to/Timeline.json --style map    # flat map, renders faster
```

The video is saved as `travel-recap.mp4`.

## Get your Timeline file

- **Android:** phone Settings → Location → Location services → Timeline → Export Timeline data
- **iPhone:** Google Maps → profile picture → Settings → Location & Privacy → Export Timeline data

Menu names vary a little by phone. Old Google Takeout files (`.zip`, monthly files, `Records.json`) are supported too.

## What it shows

- The latest year in your file, starting from January or your first recorded month.
- Cities only. If you visited more than one country, it counts countries too.
- A city counts after a stay of 4 hours, so layovers and drive-throughs are left out.
- Suburbs count as their main city. Goa, Bali, Phuket and Jeju count as one place each.

## Options

| Option | What it does |
|---|---|
| `--style map` | Flat map that renders faster. Default is `globe`, a 3D satellite Earth with a plane |
| `--year 2025` | Pick a year |
| `--from 2025-06 --to 2026-03` | Pick a range of months |
| `--seconds 10` | Set the length, 5 to 60 |
| `--shape square` | `portrait` (default), `square` or `landscape` |
| `--handle @yourname` | Add your handle at the bottom |
| `--exclude Pune` | Leave a city out. Repeat for more |
| `--min-stay 12` | Hours in a city before it counts |
| `--borders india` | Border view: `auto`, `default` or `india` |
| `--list` | Print the cities without making a video |

## Privacy

The script runs where you run it and sends nothing anywhere. The video shows city names, never your address or exact places.

Your Timeline file is different: it holds your home and everywhere you have been. **Don't upload it to GitHub, in a fork, an issue or a pull request.** If you use Claude, the file goes to your Claude chat like any other attachment.

## Credits

Inspired by [google-timeline-visualizer](https://github.com/mahlernim/google-timeline-visualizer) by mahlernim. The code here is new.
Map data from [Natural Earth](https://www.naturalearthdata.com) (public domain) and NASA Blue Marble imagery, via [basemap-data](https://github.com/matplotlib/basemap) and [three-globe](https://github.com/vasturiano/three-globe). City data from [GeoNames](https://www.geonames.org) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), simplified). Typeface: [Inter](https://rsms.me/inter/) ([OFL](fonts/OFL.txt)).
Code is under the [MIT license](LICENSE).
