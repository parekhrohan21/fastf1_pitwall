# Race replay files

Data for the Pit Wall web app, built by `scripts/build_replays.py` on the `main` branch.
`index.json` lists the races. Each `.bin` file is one race; `src/data/replay.py` describes the format.

Source: [OpenF1](https://openf1.org), licensed [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
Changes made: positions resampled to two a second, and laps, stints, pit stops, gaps and flags condensed.
These files are shared under the same licence, for non-commercial use.
