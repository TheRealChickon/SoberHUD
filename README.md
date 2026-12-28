# Sober HUD

A fullscreen overlay for Sober on CachyOS with Hyprland Lua. Tested on Hyprland 0.57.2 with the Sober Flatpak and Quickshell. KDE and GNOME are unsupported.

## Install

Close Sober and open a terminal in Hyprland as your regular user. Install Sober from Flathub first.

```bash
d=$(mktemp -d) && git clone -q --depth 1 https://github.com/TheRealChickon/SoberHUD.git "$d" && bash "$d/install"
```

The installer builds native plugins locally, runs the checks, saves a copy of your Hyprland configuration, appends one loader line to `~/.config/hypr/hyprland.lua` and reloads Hyprland. It asks pacman for missing build tools and Quickshell. Your installed Hyprland headers must match your running compositor. Review the source before installation. Plugins run inside the compositor.

Join a game. **Anti-AFK** and **Auto Rejoin** start enabled. Click either to change its saved preference. If the game locks your cursor, unlock it to click. The controller handles one verified Sober session at a time.

* **On** means armed. **Waiting** means the session is being verified or recovered. **Paused** appears when chat or an input retry is holding Anti-AFK. **Off** reflects a disabled preference. **Stopped** means the controller stopped for this window. A question mark indicates missing status.
* Anti-AFK waits for a minute of inactivity and then schedules motion every three minutes. Chat pauses input until Enter or Escape. A completed movement cannot prove the server accepted it. Follow the rules of the experience you play.
* Auto Rejoin tracks the latest fully loaded place and server. It follows verified teleports between a lobby and a match in the same experience. After a crash it waits at least five seconds. A connection loss gets time to recover before the standalone helper closes the disconnected window and relaunches Sober. Turn Auto Rejoin off on the disconnect screen to cancel.
* Recovery checks connectivity and tries the last server first when possible. If that server is gone, it can request the same place without a server ID. Roblox may send you to the lobby or deny direct access to private or restricted matches. A login prompt, an unrecognized error or five unsuccessful launches stops automatic retries. The helper never authenticates for you.
* Normal Leave, Super+Q and Alt+F4 stop recovery. Custom close shortcuts may look like a crash. A replacement returns to its former workspace when possible. Fullscreen is restored when another app on that workspace would not be covered.
* The HUD follows visible Sober windows, including tiled windows and unfocused displays. It scores patches of the game surface for persistent high-contrast edges. Busy scenes can fool this heuristic. Only the controls accept clicks. The title and username may be shortened in small windows.

## Privacy and updates

The helper reads Sober session events locally and requests public names from Roblox using numeric place and user IDs. If a lookup fails it shows IDs. Your username is visible on the overlay, including in screen shares. Game frames are processed locally in memory. No telemetry, passwords, cookies or uploaded screenshots.

Settings live in `~/.local/share/sober-hud/settings`, outside the Flatpak and the release directories. If you installed a version without automatic updates, run the install command above once more.

At each Hyprland login the launcher checks the public `main` branch of `TheRealChickon/SoberHUD`. Installing enables automatic execution of future code from this repository as your user, including native compositor plugins. No administrator access is requested for automatic updates. The launcher skips the update when Sober or recovery is active. It also checks again before switching releases. After a Hyprland version or ABI change it checks for compatible updates first and can rebuild from the installed source offline.

The updater downloads a changed commit, builds and tests it separately, then checks the controller and Quickshell IPC after activation. A failed download or build leaves the current release selected. A failed startup check switches back to the previous release. These checks cannot detect every later gameplay problem or recover from a compositor crash. See `~/.local/share/sober-hud/update.log` for the latest login check. Future Hyprland or Sober changes may require code updates.

## Disable

```bash
bash ~/.local/share/sober-hud/uninstall
```

This removes the loader and stops the HUD while retaining settings and source. Run `make check` in the source directory for the offline tests.
