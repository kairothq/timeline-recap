# Instructions for Claude

The user wants a travel recap video from their Google Maps Timeline export.

1. If no Timeline file is attached, ask for it and give the export steps from README.md, "Get your Timeline file".
2. Clone this repo and run `pip install -r requirements.txt` (add `--break-system-packages` if pip asks for it).
3. Run `python make_recap.py <their file> -o travel-recap.mp4`. This makes the 3D globe style. Add `--style map` only if they ask for the flat map or a faster render. Rendering takes about 15 seconds to 2 minutes, so allow 5 minutes before a timeout.
4. Send them `travel-recap.mp4`, then list the cities from the script's output so they can spot a wrong one.

Good to know:

- Don't open or print the Timeline file. It is large and holds exact home and place locations. The script reads it.
- Defaults suit most people, so make the video first and ask about changes after. Options are in README.md.
- Wrong or unwanted city: `--exclude "City"`. Missing short trip: a lower `--min-stay`. Older year: `--year`.
- "No visits found" usually means the file isn't a Timeline export. Tell the user, with the export steps.
- Don't commit the Timeline file or the video anywhere.
