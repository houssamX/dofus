<div align="center">
  <img src="assets/dofuloy.png" width="80" alt="Dofuloy logo">

  <h1>Dofuloy</h1>

  <p>Windows tools for Dofus treasure hunts, Zaap routes, dungeon re-entry, and end-of-turn controls.</p>

  <p>
    <a href="https://github.com/houssamX/Dofuloy/releases/latest"><strong>↓ Download for Windows</strong></a>
    &nbsp;·&nbsp; <a href="#features">Features</a>
    &nbsp;·&nbsp; <a href="#quick-start">Quick start</a>
  </p>
</div>

![Dofuloy dashboard showing the six tool shortcuts](assets/dofuloy-dashboard.png)

## Features

| Tool | What it does |
| :--- | :--- |
| [**Chasse**](#chasse) | Finds treasure hunt clues, searches for Phorreurs, confirms map arrival, and detects white, yellow, and blue flags across UI scales. |
| [**Claim All Zaaps**](#claim-all-zaaps) | Follows a 29-stop Zaap route and saves progress so you can resume from the first unchecked stop. |
| [**Auto End Round**](#auto-end-round) | Presses `F1` when the end-turn button turns green, with one automatic keyboard retry. Works locally or over LAN. |
| [**Skip Enutrosor**](#skip-enutrosor) | Closes fight results, exits the dungeon, and re-enters through the door and entry NPC using a key. Runs on one PC or on paired LAN guests. |
| **In-app updates** | Offers an optional update when a newer Windows executable is published on GitHub. |

## Quick start

1. Download the latest `Dofuloy-V*.exe` from [GitHub Releases](https://github.com/houssamX/Dofuloy/releases/latest).
2. Install the dependencies for the tools you use.
3. Open the executable and choose a tool from the dashboard.

| Dependency | Used by |
| :--- | :--- |
| [Npcap](https://npcap.com/#download) | Chasse and Claim All Zaaps |
| [Tesseract OCR](https://github.com/tesseract-ocr/tesseract/releases/tag/5.5.6) | Chasse and Auto End Round. Skip Enutrosor can also use it when dialogue templates don't match. |
| [Python 3.11 or newer](https://www.python.org/downloads/) | Running from source |

### Updating the Windows app

Use the **Update** button when a newer executable is available. The app replaces the current executable and restarts. Window settings, calibration, and route progress are kept in `%LOCALAPPDATA%\Dofuloy`.

If you're moving from an older ZIP build, run the single-file release from the old app folder once to import its settings. Downloads and in-app updates are available without signing in to GitHub.

## Using the tools

### Chasse

1. Start capture with the game open. If several game windows are open, select yours with **F8**.
2. Activate a hunt and wait for **HUNT** in the activity log. If a hunt was already active, reconnect with capture on.
3. Mark the chat input with **F9** and **F10**, then mark **VALIDER** with **F12**.
4. Press **Go**. Chasse searches for Phorreur clues automatically. You handle final validation and combat.

### Claim All Zaaps

1. Select the game window, start map capture, and choose the character connection. If the list is empty, change maps with capture on.
2. Mark the ends of the chat input with **F9** and **F10**, then press **Start**.

**Stop** saves route progress. You can click a route row to toggle its progress or use **Reset** to clear the saved checks.

> Press **Ctrl+Alt+S** to stop a Chasse or Claim All Zaaps route.

### Auto End Round

- **One PC** — Open **LOCAL**, choose the game screen, and press **Start**.
- **Over LAN** — Connect each **GUEST** to **HOST**, then start monitoring from **HOST**.

Bind **F1** to end the turn. Choose **Game screen** and keep the game restored. If several Dofus windows share that screen, focus the one to monitor. When the button turns green after Alt+Tab, Dofuloy requests focus and checks the button again before pressing **F1**. If it stays green, Dofuloy retries once after 350 ms. Windows may require you to return to the game manually.

### Skip Enutrosor

- **One PC** — Open **HOST**, click **Start on this PC (5 s)**, and switch to Dofus within five seconds.
- **Over LAN** — Connect each **GUEST** with the Host IP and pairing token. On each guest, choose **Arm game window** and switch to Dofus within five seconds. Start the cycle for ready guests from **HOST**.

Enable **Auto End Round** on the same panel to end turns automatically during the cycle. It uses the same game window as Skip, independent of the standalone screen setting.

The cycle closes fight results, selects `Sortir`, finds the door and entry NPC, hands over the key, and selects `Oui` if prompted. Keep Dofus open and restore the window if capture pauses. Press **F12** to stop the cycle on that PC.

> For LAN tools, allow Dofuloy through Windows Firewall on private networks if prompted.

## Run from source

1. Install [Python 3.11 or newer](https://www.python.org/downloads/) and the dependencies for your tools.
2. Run `install.bat`.
3. Run `start.bat` as Administrator.

<details>
  <summary>Publishing a Windows release</summary>

Increment `VERSION` and push to `main`. GitHub Actions builds the standalone executable and publishes it with the update metadata in Releases.

</details>
