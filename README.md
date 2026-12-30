# Sakura Macro

Farms Clash of Clans on LDPlayer 14 or 9 (or another Android emulator) while you do something else. It
looks at the emulator's screen and taps, like a person would. It never touches the game's files,
memory or network traffic.

**Two warnings first**

- Macros break Supercell's rules and can get an account banned. Try it on an account you can lose.
- So far it has been tested on a simulated game and on real screenshots, not on the live game. Watch the
  first few attacks.

## What it does

- Home Village (TH12 to TH19) or Builder Base (BH4 to BH10). One per session.
- Collects resources, finds bases with enough loot, attacks, and leaves when the loot is gone.
- Upgrades walls, cheapest first, with gold and elixir.
- Closes popups, opens chests, claims free rewards, and restarts the game if it gets stuck.
- Never spends gems and never clears obstacles.

## Setup

1. **LDPlayer:** nothing to set. The macro needs ADB debugging. If it is off, the first Start turns it on in
   LDPlayer's settings file and restarts LDPlayer once. LDPlayer 14 can hide this setting. In other emulators, turn it on yourself.
   If the macro says LDPlayer is offline (LDPlayer 14 can do this), turn on USB debugging inside Android:
   Settings > System > Developer options.
2. **The game:** set the language to English.
3. **The macro:** open the [Actions tab](../../actions), click the newest green run, download
   `SakuraMacro-windows`, unzip it and run `SakuraMacro.exe`. Windows may warn you because the file is
   not signed. You need to be signed in to GitHub to download it.
   **Updating:** unzip the new version next to the old folder. If there is exactly one old folder there, it copies
   your settings by itself. Otherwise, copy the old `data` folder next to the new `SakuraMacro.exe`.
   To run from source instead, install Python 3.10 or newer and double-click `start.bat`.
4. **Attacks page:** pick your Town Hall, untick what you have not unlocked, set your camps under **Army space** and press
   **Use** on an army. Open its **Details**, press **Send army to game**, and save it in the game with the name `Main`.
   Do the same for the backup army with the name `Backup`. The macro loads it when the main one does badly.
   Each run starts by loading `Main`. Before anything is dropped, the numbers on the troop bar and the siege machine must
   match the army you picked. If they do not, it loads the army again or stops and tells you. The first time it sees a
   siege machine, it shows you the picture and asks if it is the right one.
   The macro also remembers which account and Town Hall your settings are for. If it sees another one, it asks you a few
   questions first and keeps separate settings for each account.
   Each troop has a small drawing. To use your own pictures, press **Open pictures folder** and save them there with
   the troop's name, like `dragon.png` or `rage.png`. The game's own art is not included, because it belongs to Supercell.
5. **Teach page:** press **Show what the macro sees**. If the numbers and buttons have boxes around
   them, reading works. Then teach it the boat if you want the macro to sail between villages, and
   the Loot Cart, Elixir Cart and Clock Tower if you want those used. Optional: an enemy Air Defense
   and an Inferno Tower, so Lightning and Freeze aim at them instead of landing on fixed spots.
6. Press **Start**, or F6.

It stops by itself after 4 hours. The slider goes up to 8 hours, never longer. It never starts a Ranked
battle: if it cannot tell the normal Find a Match button from the Ranked one, it stops and tells you.

You can use other windows while it runs. Do not minimize LDPlayer if it pauses when minimized.

| Key | Does |
| --- | --- |
| F6 | Start or resume |
| F8 | Pause or resume |
| F7 | Stop right away, also in the middle of an attack |

Change the keys under Settings > Hotkeys. Closing the window hides it next to the clock. Right-click that icon
to quit.

## Profiles

Each game account has its own profile with its settings and armies. Add, copy, rename, switch and delete them on the
**Profiles** page. A profile that is in use cannot be deleted.

## Two accounts at once

Open **LDMultiPlayer** (it comes with LDPlayer) and add a new copy. Each copy is like a separate
phone. Install the game in it, sign in with the other account, and turn on ADB debugging there too.
Press Refresh on the Emulators page. Each copy gets its own tab with its own settings, army and Start
button. Each needs about 2 to 4 GB of memory.

## Good to know

- Hero abilities go off when a hero gets low (40% health, adjustable). If the macro cannot see the health
  bar, it uses a timer instead and says so in the log.
- **Recalculate armies** on the Attacks page builds armies from the units you ticked.
- Asking the clan for troops is off at first. When it is on, the button is only pressed if there is
  no number and no gem on it.
- If something looks wrong, check `data/screens`: confusing screens are saved there. `data/log-*.txt`
  has the full log. When the macro waits, the log says what for and which words it can read.
- It zooms all the way out by itself. If the log says the zoom gesture is blocked, hold Ctrl and scroll down once.
- When the Build list has no walls left, they are skipped. If the storages are full too, the macro stops.

## For developers

`pip install -r requirements.txt pytest`, then `python -m pytest tests`. The tests play full sessions
against a pretend game (`tests/fakegame.py`) that fails them if a gem is spent.

The Lexend font is under the SIL Open Font License (`cocmacro/web/lexend-LICENSE.txt`).
