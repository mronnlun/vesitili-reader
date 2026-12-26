# Vesitili for Home Assistant

Brings your water consumption from Vaasan Vesi's customer portal, [Vesitili](https://vesitili.fi/vaasa),
into Home Assistant's Energy dashboard.

You need Home Assistant 2025.11 or newer and a remotely read water meter. This is an unofficial
integration and stops working if the portal changes.

## Install

1. In HACS, open **Custom repositories** and add `https://github.com/mronnlun/vesitili-reader` as an
   **Integration**. Without HACS, copy `custom_components/vesitili` into your `config/custom_components`.
2. Restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Vesitili**.
4. Enter your customer number (*asiakasnumero*) and consumption place number (*käyttöpaikkanumero*).
   Both are on your water bill.
5. Choose whether to import old history. If you don't, the last 7 days are imported. You can also turn
   this on later under **Configure**.

## Add it to the Energy dashboard

Open **Settings → Dashboards → Energy → Water consumption → Add water source** and pick
**Vaasan Vesi** followed by your consumption place number.

## How the numbers work

- The meter reports about every 8 hours, around 3:40, 11:40 and 19:40 (an hour later in summer). A day's
  usage runs from its first reading to the next day's first, as in the portal.
- **Up to three blocks a day.** Usage between two readings is shown at the hour of the first one. The
  portal is checked every 3 hours, because it only shows the 11:40 reading until the next one arrives.
- **Past days** have two blocks for the last 30 days, since the portal keeps each day's first and last
  reading. Older days have one.
- **Today** shows usage so far. The day gets its final figure when the next day's first reading arrives.
- **Days without a reading** are left out. Their usage is added to the last day that has a reading, so
  the totals stay right.
- **No duplicates.** Each block is stored once, and reading it again replaces it. If Home Assistant has
  been off, the missed days are filled in at the next update.

There are also two sensors: the newest meter reading and when it was taken.

## Develop

The tests need Linux or WSL, because Home Assistant does not run on Windows.

```sh
pip install -r requirements_test.txt
pytest
ruff check .
```

### Releases

Every push to `main` is tested and, if everything passes, released as the next patch version: 0.2.1,
0.2.2 and so on. HACS then offers it as an update. For a new minor or major version, set `version` in
`custom_components/vesitili/manifest.json` to it, such as `0.3.0`. Otherwise leave it alone: the exact
number is only written to the released files, not to `main`.

To push without a release, put `[skip ci]` in the commit message. That skips the tests too.
