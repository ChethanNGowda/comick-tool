<div align="center">

# ComicK Tools

**Bulk tools for ComicK, run from your own computer.**

Upload a whole anime season in minutes, tidy up chapters in bulk, and do it all from a simple page in your browser.

[![Version](https://img.shields.io/badge/version-1.1.0-2563eb)](CHANGELOG.md)
[![License: GPL v3](https://img.shields.io/badge/license-GPL--3.0-2563eb)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-3776ab)](https://www.python.org/downloads/)
[![Node 20.9+](https://img.shields.io/badge/node-20.9%2B-339933)](https://nodejs.org/en/download)
[![Windows · macOS · Linux](https://img.shields.io/badge/runs%20on-Windows%20%7C%20macOS%20%7C%20Linux-6b7280)](run/README.md)

<img src="docs/images/crunchyroll-importer.jpg" alt="The Crunchyroll Importer open in ComicK Tools, showing the numbered steps" width="800">

</div>

## What is this?

[ComicK](https://comick.dev) lets people add chapters and anime episodes one at a time through its website. That's fine for one or two, and slow for a whole season.

ComicK Tools does the repetitive part for you. You give it the information once, check it over, and it sends everything to ComicK using **your own account**, just as if you had filled in the website's forms yourself.

- **It runs on your computer.** Nothing is uploaded to us, and there's no account to make.
- **It works in your browser.** You open a page, follow numbered steps, and watch the progress live.
- **You stay in control.** Every step can be checked before anything is sent, and destructive actions always ask first.

## The tools

| Tool | Who can use it | What it does |
| --- | --- | --- |
| [**Crunchyroll Importer**](tools/public/crunchyroll-importer/README.md) | Anyone with a ComicK account | Turns a season from Crunchyroll into ComicK episodes, with titles, dates, durations and preview images. |
| [**Airing Episode Watcher**](tools/public/airing-watcher/README.md) | Anyone with a ComicK account | Watches airing anime by ComicK link, checks AniList/TVmaze for newly aired episodes missing on ComicK, and formats them from TVmaze or Jikan for review and upload. |
| [**Jikan (MAL) Importer**](tools/public/jikan-importer/README.md) | Anyone with a ComicK account | Imports MyAnimeList episode titles, air dates, and automatic filler/recap tags via Jikan (`api.jikan.moe/v4`). |
| [**AniList Character Importer**](tools/public/character-importer/README.md) | Anyone with a ComicK account | Finds a ComicK manga title, fetches matching characters from AniList, lets you review/number/edit characters (with tags as aliases and bulk local portrait matching), and submits requests by all, limit, name, or number. |
| [**Fandom Character Importer**](tools/public/fandom-character-importer/README.md) | Anyone with a ComicK account | Fetches numbered characters and portraits from a Fandom wiki `Category:Characters` page, lets you review/edit them, and submits character requests to ComicK. |
| [**Anime-Planet HTML Character Importer**](tools/public/animeplanet-character-importer/README.md) | Anyone with a ComicK account | Imports numbered characters from a saved Anime-Planet manga page HTML, supports bulk matching browser-saved `*_files` portraits, edits tags/aliases one per line, and submits requests by all, limit, or number. |
| [**TVmaze Importer**](tools/public/tvmaze-importer/README.md) | Anyone with a ComicK account | Finds a TV series through TVmaze's public JSON API and prepares episode metadata and cached previews for review and ComicK upload. |
| [**IMDb Metadata Importer**](tools/public/imdb-importer/README.md) | Anyone with a ComicK account | Reviews locally supplied IMDb episode JSON and uploads metadata; image data is ignored. |
| [**ComicK ↔ Comix Comparison**](tools/public/comick-comix-comparison/README.md) | Anyone with a ComicK account and local Comix export | Compares ComicK chapters with a local Comix export without changing either platform. No Comix API integration is configured. |
| [**Mass Deleter**](tools/admin/mass-deleter/README.md) | Trusted users, moderators and admins | Removes many chapters or episodes at once, from a comic or from one user's uploads. |

More tools can be added over time. Each one lives in its own folder, see [Contributing](docs/contributing.md).

## Get started

You need two free programs, then a double click.

### 1. Download ComicK Tools

Click the green **Code** button at the top of this page and pick **Download ZIP**, then unzip it somewhere easy to find, like your Documents folder (or clone with `git clone`).

### 2. Install Python and Node.js

| Program | Version | Where to get it |
| --- | --- | --- |
| Python | 3.8 or newer | [python.org/downloads](https://www.python.org/downloads/) |
| Node.js | 20.9 or newer (the "LTS" one) | [nodejs.org/en/download](https://nodejs.org/en/download) |

> [!TIP]
> On Windows, tick **Add python.exe to PATH** on the first screen of the Python installer. It saves a lot of trouble later.

### 3. Start it

Open the `run` folder and double click the starter for your computer:

| Your computer | Double click |
| --- | --- |
| Windows 11 | `run\windows\start.bat` |
| Windows 10 | `run\windows\win10\start.bat` |
| Windows 7 | `run\windows\win7\start.bat` (command line menu, the web page needs Windows 10 or newer) |
| Mac | `run/macos/start.command` |
| Linux | `run/linux/start.sh` |

It checks that everything is installed, tells you exactly what to download if something is missing, then starts the app. On Windows, it also opens the app in your browser. The first start takes a minute while it sets itself up.

### 4. Connect your ComicK account

The first time, the page asks you to accept the [Terms of Service](legal/terms.txt), then to paste your ComicK **session cookie** under **Settings**. The cookie is how the tools act as you. The [auth guide](docs/auth.md) shows how to copy it in about a minute.

<p align="center"><img src="docs/images/settings.jpg" alt="The Settings page with the session cookie and speed limits" width="700"></p>

That's it. Pick a tool from the menu on the left and follow its steps.

## Local baseline clone

This checkout is a local starting copy of ComicK Tools for private development. It keeps the existing Python command-line tools and Next.js interface. Original license and source notices remain in place.

On Windows 10 or 11, open PowerShell in this project folder and run:

```powershell
.\run\windows\check.bat
.\run\windows\start.bat
```

The launcher installs the pinned UI dependencies on first start, builds the production UI if needed, then prints the local address (normally `http://localhost:4321`). Stop it with `Ctrl+C`. Manual setup and other operating systems are covered by [docs/setup.md](docs/setup.md) and [run/README.md](run/README.md). Python 3.8+ is required for the tools; Node.js 20.9+ and npm are required for the UI. The Python tools use only the standard library.

ComicK actions require an owner-supplied `COMICK_SESSION_TOKEN` in the ignored root `.env`; the session cookie is never bundled with this clone. The user must accept the included terms before any ComicK request. Without a token, the local UI can start, but account-dependent tools cannot connect. See [docs/auth.md](docs/auth.md) and [docs/setup.md](docs/setup.md) for the full environment variable list. Network mode remains off unless `COMICK_TOOLS_NETWORK=true` is explicitly set.

## How it works

```mermaid
flowchart LR
    you(["You"]) --> page["A page in your browser"]
    page --> server["ComicK Tools<br/>on your computer"]
    server --> scripts["The tool scripts"]
    scripts -- "your cookie, only here" --> comick[("ComicK")]
    server -. "reads and saves" .-> files[("Your settings<br/>and files")]
```

1. **You** fill in a few fields on the page.
2. **The page** hands them to a small server that runs only on your computer.
3. **The server** starts the tool, which talks to ComicK with your cookie.
4. **You watch** the tool's progress live, and can answer its questions or stop it.

Your cookie stays in a file on your computer called `.env`, and is only ever sent to ComicK. More detail, in plain words, in [How it works](docs/architecture.md).

## A look around

<table>
  <tr>
    <td width="60%"><img src="docs/images/mass-deleter.jpg" alt="The Mass Deleter's step by step flow"></td>
    <td width="40%"><img src="docs/images/phone.jpg" alt="ComicK Tools on a phone"></td>
  </tr>
  <tr>
    <td>The Mass Deleter walks you through what to delete, and why, before anything happens.</td>
    <td>It works on phones and tablets too, and scales up on large screens.</td>
  </tr>
</table>

## Using the command line instead

Every tool also runs without the web page, which is handy for scripts or older computers. Each tool's README lists its commands. For example:

```bash
python tools/public/crunchyroll-importer/format_episodes.py
python tools/public/crunchyroll-importer/upload_episodes.py --slug your-anime-slug
python tools/public/tvmaze-importer/format_episodes.py --show "Under the Dome"
python tools/public/tvmaze-importer/upload_episodes.py --slug your-anime-slug
```

Anything you leave out, the tool asks for. Every question has a matching option, so nothing ever has to be typed by hand.

## Safety and privacy

- **Your cookie never leaves your computer**, except to ComicK itself.
- **The page only opens on your own computer** unless you switch on network mode in Settings, which lets other devices on your Wi-Fi use it. It has no password, so only turn it on at home.
- **Nothing runs until you accept the Terms**, and nothing connects to ComicK before that.
- **Deleting always asks first**, and the Mass Deleter needs `DELETE` typed to go ahead.

The full details are in the [Privacy Policy](legal/privacy.txt) and [Terms of Service](legal/terms.txt).

## Documentation

| Guide | What's in it |
| --- | --- |
| [Starting it](run/README.md) | The launchers for each system, and what they check. |
| [Setup](docs/setup.md) | Installing by hand, and every setting in `.env`. |
| [Auth](docs/auth.md) | Copying your ComicK session cookie. |
| [How it works](docs/architecture.md) | How the pieces fit together, with diagrams. |
| [Design](docs/design.md) | How the page looks and why. |
| [Web UI](ui/README.md) | The browser page in detail, for developers. |
| [Contributing](docs/contributing.md) | Reporting bugs, suggesting ideas, and changing the code. |
| [Changelog](CHANGELOG.md) | What changed in each version. |

## Project layout

```
comick-tools/
├── run/                 starters for Windows, macOS and Linux
├── tools/
│   ├── public/          tools any account can use
│   └── admin/           tools for trusted users and above
├── lib/comick_tools/    code the tools share (console, .env, ComicK API)
├── ui/                  the browser page and its local server
├── docs/                guides and images
├── legal/               terms, privacy policy, open-source package list
├── .env.example         every setting, empty, with a note
└── VERSION              the current version
```

