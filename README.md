# picadmin

> [!NOTE]
> picadmin is a hobby project, built with the help of AI (Claude, by Anthropic). Don't use it in
> production.

picadmin is a web admin page for a Pimoroni Picade running RetroPie. From any browser on your
network you can add and remove ROMs, set the volume, map the buttons, scrape box art, restart
EmulationStation, and update RetroPie and the OS, without plugging a keyboard into the cabinet.

![The admin page: ROMs, sound, buttons and EmulationStation, with made-up games](docs/admin.png)

> [!CAUTION]
> Use picadmin on your own home network only. The admin page uses a password over plain HTTP, so
> don't forward its port or put it on the internet. See [Security](#security).

## What it does

| Section | What you can do |
|---|---|
| ROMs | Upload ROMs to each system's folder, and delete them. Deleted and replaced files wait in a recycle bin for 30 days (up to 4 GB), so you can put them back. Mark favourites and games for kids, search every system, and find duplicates |
| Sound | Set and mute the volume. The level comes back after a restart |
| Buttons | Map the Picade's buttons for RetroArch and EmulationStation, and save the mappings as profiles |
| EmulationStation | Restart it, and turn the screen off and on |
| Kids and bedtime | Show only the games you marked for kids, and set a timer that closes the game |
| Saves | Download your high scores and save states as one zip file, and put them back |
| BIOS files | See which systems need a BIOS file, and which files are missing or wrong |
| Most played | See the 20 games you start most |
| From RomM | Send games from a [RomM](https://romm.app/) server straight to the Picade |
| Scraping | Get box art and descriptions with EmulationStation's scraper or Skyscraper |
| Updates and maintenance | Update the emulators and the OS in the background, update picadmin, read the logs, reboot and shut down |

![RomM and scraping](docs/scraping.png)

## Built with

- **RetroPie** on a Raspberry Pi in a Pimoroni Picade.
- **Python 3** with **Flask**, **Waitress** and **PyYAML**. There's no database: picadmin keeps its
  state in small YAML files.

## Install it

You need a Picade with RetroPie working, and SSH access to it with a key.

1. If SSH isn't on, connect a keyboard, press F4 to leave EmulationStation, run `sudo raspi-config`
   and turn on **Interface Options > SSH**. Then copy your key across from your computer:

   ```bash
   ssh-copy-id pi@picade.local
   ```

2. Connect, and download picadmin:

   ```bash
   ssh pi@picade.local
   sudo apt install -y git
   git clone https://github.com/seeburginrun/picadmin.git ~/picadmin
   cd ~/picadmin
   ```

3. Close any game that's running, then run the installer as the RetroPie user:

   ```bash
   sudo bash install.sh
   ```

   When it asks, type an admin password twice.

4. Open `http://picade.local:8080/admin` and sign in with the user name `admin` and your password.

The installer copies picadmin to `/opt/picadmin`, starts the `picadmin` service, moves RetroArch
saves to `~/RetroPie/saves`, and points EmulationStation's volume at the Picade's sound card. It
also turns off SSH password logins, but only when your user already has an SSH key.

| Option | What it does |
|---|---|
| `--no-password` | Skips the admin password. Set one later with `sudo picadmin-passwd` |
| `--no-ssh-lock` | Leaves the SSH settings alone |

### Move from pi-marquee or piz-marquee

picadmin used to be the Picade mode of [piz-marquee](https://github.com/seeburginrun/piz-marquee).
If your Picade runs that, install picadmin as above. The installer finds the old install, brings
across your password, tokens, button profiles and RomM settings, and removes the old service. It
leaves the old files in `/opt/pi-marquee.old`: delete that folder once picadmin works.

### Update picadmin

On the admin page, under **Updates and maintenance**, click **Update this page (git pull)**. To
pick up new packages or settings, run the installer again instead. It keeps your config:

```bash
cd ~/picadmin && git pull && sudo bash install.sh
```

## Kids' mode, bedtime and saves

**Kids' mode** turns on EmulationStation's own Kid mode, which hides its menus and lists only the
games marked for kids. Tick **Kids** next to those games in the **ROMs** list and click **Save marks**,
then click **Turn kids' mode on**. To turn it off, use the same button, or type the unlock code on the
Picade: up, up, down, down, left, right, left, right, B, A.

EmulationStation keeps its game lists in memory, so picadmin stops it, saves your marks and starts it
again. It refuses while a game is running.

**The bedtime timer** closes the game after the minutes you choose. The sound dips twice as a warning
at 5 minutes and at 1 minute: picadmin can't draw over a running game, and the sound works in every
emulator. Progress since the last save goes, so save in the game when you hear it. By default the
screen then turns off, and **Turn the screen on** brings it back. A restart of the Picade clears the timer.

**Saves** come from `~/RetroPie/saves`, which holds RetroArch's saves. Emulators that keep their own
elsewhere aren't in the zip. When you put saves back, the ones already there stay unless you tick
**Replace saves that are already there**.

**BIOS files** are checked by name and MD5 sum against
[libretro's list](https://github.com/libretro/libretro-database/blob/master/dat/System.dat). For Neo Geo,
picadmin checks only the name, because the right file depends on your ROM set. picadmin never supplies
BIOS files.

## Settings

Set these in `/etc/default/picadmin`, then run `sudo systemctl restart picadmin`:

| Variable | What it does | Default |
|---|---|---|
| `PICADMIN_PORT` | The admin page's port | `8080` |
| `PICADE_PIBACKUP_URL` | The address of a Pi backups server. With it set, each update makes a lite backup first | Empty: no backup |
| `PICADE_PIBACKUP_NAME` | The name of this Picade in Pi backups | `picade` |

## Control it from Home Assistant

Home Assistant and scripts can set the volume, and turn the screen off and on, with a machine
token. Make one on the Picade:

```bash
sudo picadmin-token add home-assistant control
```

The token prints once. A `control` token may use `/api/picade/volume` and the `screen-on` and
`screen-off` actions on `/api/action`; a `status` token may read `/api/status`. A token never opens
anything else.

## Develop without a Picade

```bash
mkdir -p config
PICADMIN_CONFIG=./config PICADE_RETROPIE=./RetroPie python3 app/server.py   # on port 8080
python3 -m pytest                                                           # the tests
```

You need Python 3 with Flask, Waitress and PyYAML. Without a Picade, the sound and RetroPie parts
report errors, but the page loads.

## Security

| What | Protected by |
|---|---|
| Admin page and its API | The `admin` password, sent with HTTP Basic authentication over plain HTTP. After 10 different wrong passwords in a minute, that device has to wait a minute |
| Other apps | Machine tokens with scopes. The Picade keeps only a SHA-256 hash of each token |
| Root actions | One root-owned helper, `picadmin-maint`, with a fixed list of actions. It's the only command the web service may run with `sudo` |
| ROM uploads and deletes | Each file stays inside its own system's folder. A deleted file moves to the recycle bin first |
| Cross-site requests | Refused: another web page can't use the admin login your browser remembers |
| SSH | The installer turns off password logins when your user already has an SSH key |

If you skip the password (`--no-password`), anyone on your network can use the admin page until you
run `sudo picadmin-passwd`. The admin page shows a warning until you do.

[SECURITY.md](SECURITY.md) explains how to report a vulnerability.

## Roadmap

Nothing is waiting: 1.2.0 added the recycle bin. To suggest something, open an
[issue](https://github.com/seeburginrun/picadmin/issues).

## Licence

picadmin is free software under the [GNU Affero General Public License 3.0](LICENSE) or any later
version. You can use, change and share it, including your changes, as long as you share them
under the same licence. That includes running a changed copy for other people over a network:
they must be able to get its source code.

## Credits

- The screenshots show made-up games on a demo Picade.
- picadmin started as part of [piz-marquee](https://github.com/seeburginrun/piz-marquee).
- [RetroPie](https://retropie.org.uk/) and its RetroPie-Setup scripts do the emulator updates and
  install Skyscraper.
- [Skyscraper](https://github.com/Gemba/skyscraper) and EmulationStation's own scraper fetch the
  game art.
