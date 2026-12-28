# Sober HUD

A fullscreen overlay for Sober on CachyOS with Hyprland Lua. Tested on Hyprland 0.57.2 with the Sober Flatpak and Quickshell. KDE and GNOME are unsupported.

## Install

Open a terminal in Hyprland as your regular user. Install Sober from Flathub first.

```bash
d=$(mktemp -d) && git clone -q --depth 1 https://github.com/TheRealChickon/SoberHUD.git "$d" && bash "$d/install"
```

The installer builds native plugins locally, runs the checks, saves a copy of your Hyprland configuration, appends one loader line to `~/.config/hypr/hyprland.lua` and reloads Hyprland. It asks pacman for missing build tools and Quickshell. Your installed Hyprland headers must match your running compositor. Review the source before installation. Plugins run inside the compositor.

Join a game. **Anti-AFK** and **Auto Rejoin** start enabled. Click either to change its saved preference. If the game locks your cursor, unlock it to click. The controller handles one verified Sober session at a time.

* **On** indicates an armed helper. **Waiting** indicates pending verification or recovery. **Off** reflects a disabled preference. **Stopped** means the controller has stopped for this window. A question mark indicates missing status.
* Anti-AFK waits for a minute of inactivity and then schedules motion every three minutes. A completed movement cannot prove the server accepted it. Follow the rules of the experience you play.
* Auto Rejoin checks for connection failures or an unexpected exit, waits for connectivity and tries the original server first when possible. A different server in the same place can be used. Normal Leave, Super+Q and Alt+F4 stop recovery. Custom close shortcuts may look like a crash. It never authenticates for you.
* The HUD follows visible Sober windows, including tiled windows and unfocused displays. It scores patches of the game surface for persistent high-contrast edges. Busy scenes can fool this heuristic. Only the controls accept clicks. The title and username may be shortened in small windows.

## Privacy and updates

The helper reads Sober session events locally and requests public names from Roblox using numeric place and user IDs. If a lookup fails it shows IDs. Your username is visible on the overlay, including in screen shares. Game frames are processed locally in memory. No telemetry, passwords, cookies or uploaded screenshots.

Settings and source live in `~/.local/share/sober-hud`, outside the Flatpak. At login the launcher attempts a rebuild from the installed source when Hyprland changes version. Future API or Sober log changes may require code updates. Rerun the install command to update the source. It keeps your settings. Check `~/.local/share/sober-hud/build.log` after a failed automatic rebuild.

## Disable

```bash
bash ~/.local/share/sober-hud/uninstall
```

This removes the loader and stops the HUD while retaining settings and source. Run `make check` in the source directory for the offline tests.
