<p align="center">
  <img src="docs/banner.svg" alt="Voice Notes" width="100%">
</p>

<p align="center">
  <img src="docs/badge-noctalia.svg" alt="Noctalia 5.6" height="32">
  <img src="docs/badge-python.svg" alt="Python 3.12 or newer" height="32">
  <a href="LICENSE"><img src="docs/badge-license.svg" alt="MIT License" height="32"></a>
</p>

Press a key, say "Reminder for tomorrow at 8:30, call the dentist", and press it again. The recording is transcribed on your computer, and the reminder shows on your [Noctalia](https://noctalia.dev) bar.

Everything else you say is saved as a note you can search and play back.

> [!NOTE]
> I made this for my own use. It's still very new and a work in progress, so expect bugs and changes.

<!-- Screenshot 1 goes here: docs/demo.gif -->

## Quick start

For Arch Linux with Noctalia. The installer checks for everything else in [Requirements](#requirements) and prints the `pacman` command for what's missing.

```bash
git clone https://github.com/shinyuta/voice-notes-reminder.git
cd voice-notes-reminder
./install.sh
```

It also downloads the speech model (190 MB). Then:

1. Turn the plugin on and add it to your bar. See [Noctalia setup](#noctalia-setup).
2. Bind a key to `voice-rec toggle`. See [Key binding](#key-binding).

It's safe to run again. If an installed file differs from this version, the old one is kept beside it with `.bak-` and the date in its name.

| Option | What it does |
|---|---|
| `--no-model` | Skips the speech model |
| `--skip-checks` | Installs even if a required program is missing |
| `--uninstall` | Removes the scripts and the plugin |

To update, run `git pull`, then `./install.sh`.

## Manual install

From the repository's folder:

```bash
install -Dm755 -t ~/.local/bin bin/voice-rec bin/voice-notes
install -Dm644 -t ~/.local/lib/voice-notes lib/voice-notes/*.py
install -Dm644 -t ~/.local/share/noctalia-plugins/voice-notes plugin/*
```

Download the [speech model](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-small.en-q5_1.bin):

```bash
curl -L --create-dirs -o ~/.local/share/whisper-models/ggml-small.en-q5_1.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.en-q5_1.bin
```

Then check it. The result should be `bfdff4894dcb76bbf647d56263ea2a96645423f1669176f4844a1bf8e478ad30`:

```bash
sha256sum ~/.local/share/whisper-models/ggml-small.en-q5_1.bin
```

## Noctalia setup

With Noctalia running, add the plugin folder and turn the plugin on:

```bash
noctalia msg plugins source add voice-notes path ~/.local/share/noctalia-plugins
noctalia msg plugins enable local/voice-notes
```

Then open Noctalia's Settings → Bar → Bar Widgets and add Voice Notes to a section.

To check that it's on, run `noctalia msg plugins list`. The line for `local/voice-notes` should say `enabled`.

<details>
<summary>With a config file instead</summary>

Add this to a `.toml` file in `~/.config/noctalia/`, such as `config.toml`, with your own path:

```toml
[plugins]
enabled = ["local/voice-notes"]

[[plugins.source]]
kind = "path"
name = "voice-notes"
location = "/home/you/.local/share/noctalia-plugins"

[widget.voice_notes]
type = "local/voice-notes:reminder"
```

If you already have an `enabled` list, add `"local/voice-notes"` to it. Then add `"voice_notes"` to a section of your bar.

If you've turned plugins on or off inside Noctalia, it ignores the `enabled` list in this file. Use the `enable` command above.

</details>

## Key binding

Bind a key to `voice-rec toggle` in your compositor. It starts a recording, and the next press stops and saves it. Use the full path, since compositors don't always have `~/.local/bin` on their `PATH`.

Umbriel, in the `[keybinds]` table of `~/.config/umbriel/config.toml`:

```toml
"Mod+V" = { action = "spawn ~/.local/bin/voice-rec toggle", repeat = false }
```

Hyprland, in `hyprland.lua`:

```lua
hl.bind("SUPER + R", hl.dsp.exec_cmd("~/.local/bin/voice-rec toggle"))
```

Niri 25.08 or newer, inside `binds`:

```kdl
Mod+R { spawn-sh "~/.local/bin/voice-rec toggle"; }
```

## Usage

### Say a reminder

Start with "reminder for" or "remind me to". One recording can hold several.

If you said these on Wednesday, March 4, 2026 at 2 PM:

| Say | You get |
|---|---|
| "Reminder for tomorrow at 8:30, call the dentist." | Thu Mar 5, 8:30 AM: Call the dentist |
| "Remind me to water the plants on Friday at 6 pm." | Fri Mar 6, 6:00 PM: Water the plants |
| "Remind me in 20 minutes to check the oven." | Wed Mar 4, 2:20 PM: Check the oven |
| "Chemistry exam on March 12th at 9." | Thu Mar 12, 9:00 AM: Chemistry exam |
| "Work on Sunday from 10 to 4." | Sun Mar 8, 10:00 AM – 4:00 PM: Work |

- A sentence that names an exam, assignment, game or work and a day counts without "reminder". Others don't: "Call mom tomorrow" is saved as a note.
- Without AM or PM, it picks whichever comes next, so "Friday at 5" is 5 AM. Without a time, the reminder is for the whole day.
- A time or day that has passed moves to the next one. A full date in the past, or one that doesn't exist, is listed under **Needs fixing**.
- Dates in numbers are month/day/year.

### On the bar

The widget shows the next reminder and the time left, such as `3D`, `5H` or `45M`. While any are overdue, the bell is replaced by an alarm clock and how many there are. Reminders that need fixing are counted in front. Click it to open the panel.

<img src="docs/bar.webp" width="174" alt="Bar widget showing a work shift in 12 hours">

### In the panel

Add, tick off, edit and delete reminders in the Reminders tab. They're grouped into today, this week and later.

The Search tab looks through every transcript and reminder, and you can read or play a recording from there.

<img src="docs/panel.webp" width="766" alt="Reminders tab with a box to add a reminder, and reminders grouped into this week and later">

<img src="docs/playback.webp" width="766" alt="Reminders tab playing the recording behind a reminder">

<img src="docs/search.webp" width="766" alt="Search tab listing upcoming and finished reminders">

You get a notification when a reminder is due, with buttons to mark it as done or to be notified again in 10 minutes. The panel can do that for overdue ones too. A snoozed reminder keeps its own time, so it stays overdue.

After you delete a reminder, you can undo it until the panel closes.

<!-- Screenshot 5 goes here: docs/notification.webp -->

### Commands

| Command | What it does |
|---|---|
| `voice-rec start` | Starts recording the default microphone |
| `voice-rec stop` | Stops and saves the recording |
| `voice-rec toggle` | Starts or stops |
| `voice-rec status` | Shows if a recording is running, and its file |
| `voice-rec open` | Opens the recordings folder |

A muted microphone is unmuted while you record, then muted again. If you mute it yourself during the recording, it stays how you left it.

In the next table, `NOTE` is a recording's name, such as `2026-03-05_14-30-00`. `ID` is the code that `voice-notes reminders` shows.

| Command | What it does |
|---|---|
| `voice-notes remind call mom tomorrow at 8:30` | Adds a reminder |
| `voice-notes reminders` | Lists the reminders |
| `voice-notes done ID`, `undo ID` | Marks one as done or not done |
| `voice-notes snooze ID`, `snooze ID 30` | Notifies you again in 10 minutes, or in 30 |
| `voice-notes delete ID` | Deletes one and prints it |
| `voice-notes restore REMINDER` | Puts back what `delete` printed. Quote it with `'` |
| `voice-notes edit ID "friday 6pm" "Call mom"` | Changes when and what |
| `voice-notes edit ID friday "8am to 4pm" "Work"` | The same, with the date and time apart. An empty time (`""`) means all day |
| `voice-notes search dentist` | Searches notes and reminders. Without words, lists everything |
| `voice-notes play NOTE`, `pause`, `stop` | Plays a recording, pauses or continues it, or stops it |
| `voice-notes text NOTE` | Prints a transcript |
| `voice-notes open NOTE` | Opens a transcript in your text editor |
| `voice-notes add FILE` | Transcribes a recording in the recordings folder. `voice-rec` does this by itself |
| `voice-notes missing` | Lists recordings without a transcript |
| `voice-notes transcribe-missing` | Transcribes all of those |
| `voice-notes retry NOTE` | Tries a failed or silent recording again |
| `voice-notes delete-recording NOTE` | Moves a recording and its transcript to the trash. Its reminders stay |
| `voice-notes panel` | Opens the panel at the search |
| `voice-notes show NOTE`, `fix NOTE` | Opens the panel at a transcript, or at its reminder that needs fixing |
| `voice-notes show-reminder ID` | Opens the panel at the reminders |
| `voice-notes watch` | Prints a line of JSON on every change. The plugin runs this |

## How it works

```mermaid
flowchart TB
    key([Key press]) --> rec[voice-rec]
    rec -->|".ogg"| notes[voice-notes]
    notes -->|"reminders.json"| data[(Reminders)]
    notes -->|".txt"| folder[(Recordings)]
    notes <-->|"audio, text"| whisper[whisper.cpp]
    data --> watch[voice-notes watch]
    watch -->|"JSON lines"| plugin[Noctalia bar and panel]
```

1. `voice-rec` records with PipeWire's `pw-record`, then runs `voice-notes add` on the file.
2. `voice-notes` converts it with FFmpeg, skips it if it's silent, and transcribes it in the background with whisper.cpp.
3. It looks for reminders in the text, works out their dates from when the recording was made, and saves them.
4. The plugin runs `voice-notes watch`, draws what it prints, and calls `voice-notes` for every button.

| Path | Contents |
|---|---|
| [`bin/voice-rec`](bin/voice-rec) | Recorder |
| [`bin/voice-notes`](bin/voice-notes) | Transcription, reminders, search, playback and notifications |
| [`lib/voice-notes/phrases.py`](lib/voice-notes/phrases.py) | Reads dates, times and reminders from what was said |
| [`plugin/`](plugin) | Noctalia plugin: service, bar widget and panel |
| [`tests/`](tests) | Tests |
| [`install.sh`](install.sh) | Installer and uninstaller |

## Configuration

| Variable | Default |
|---|---|
| `VOICE_REC_DIR` | `~/Music/Recordings` |
| `VOICE_NOTES_DIR` | `~/.local/share/voice-notes` |
| `VOICE_NOTES_MODEL` | `~/.local/share/whisper-models/ggml-small.en-q5_1.bin` |

The key binding, the bar and the terminal all need to see the same values, so set them for the whole session. With systemd, put them in a file such as `~/.config/environment.d/voice-notes.conf` with full paths, then log out and in:

```ini
VOICE_REC_DIR=/home/you/Recordings
```

## Requirements

| Arch package | Used for |
|---|---|
| `python` | Both scripts. Standard library only |
| `noctalia` | The bar and panel |
| `whisper-cpp` | Transcription |
| `ffmpeg` | Reading the audio |
| `mpv` | Playback |
| `pipewire-audio` | Recording, with `pw-record` |
| `wireplumber` | Finding and unmuting the microphone, with `wpctl` |
| `glib2` | Trash and closing notifications |
| `libnotify` | Notifications |
| `xdg-utils` | Opening files and folders |
| `libpulse` | Optional. Notices mute changes right away, with `pactl` |
| `systemd` | Optional. Keeps transcription running if the bar restarts |
| `ghostty` | Optional. Opens transcripts if your text editor runs in a terminal |

I use it with Noctalia 5.6.0 and Python 3.14. The tests also pass on Python 3.12. I haven't tried older versions.

## Your data

| What | Where |
|---|---|
| Recordings and transcripts | `~/Music/Recordings` |
| Reminders and the transcription queue | `~/.local/share/voice-notes` |
| Speech model | `~/.local/share/whisper-models` |

- Transcription runs on your computer. The scripts and the plugin don't connect to the internet. Only the installer does, to download the model.
- Nothing is encrypted. Recordings, transcripts and reminders are ordinary files.
- A reminder's text is shown in notifications and on the bar.
- Recordings are kept until you delete them, and a transcript is never overwritten.

## Troubleshooting

| Problem | Try |
|---|---|
| The widget isn't on the bar | Check that `local/voice-notes` is enabled in `noctalia msg plugins list`, and that `"voice_notes"` is in a bar section |
| The widget only shows a warning sign | Hover over it. The reminders file can't be read, and the reason is shown |
| "no default microphone" | Pick an input in your sound settings. `wpctl status` marks the default with `*` |
| The recording doesn't start | See `$XDG_RUNTIME_DIR/voice-rec/supervisor.log` |
| "the speech model is missing" | Run `./install.sh` again |
| "No speech found" | The recording was close to silent. Check the microphone's volume, then record again |
| Transcription failed | Run `voice-notes retry NOTE`. The reason is in the notification and the panel's search |
| `voice-notes: command not found` | Add `~/.local/bin` to your `PATH` |

## Limitations

- English only. The model, the transcription setting and the reminder phrases are all English.
- Reminders don't repeat. "Every Friday" sets the next Friday and says so.
- You only get reminder notifications while Noctalia is running. If one came due while it was off, you get it when Noctalia starts.
- whisper.cpp can mishear words, so check the date in the notification.
- The only types are exam, assignment, game and work. Adding one means changing the code.
- I've only used it on an Arch-based system.

## Tests

From the repository's folder:

```bash
python3 -m unittest discover -s tests
```

They use a temporary folder, not your recordings or reminders. The playback tests need `mpv` and `ffmpeg` and make no sound. The plugin tests need `lua`. Each is skipped without them. The recorder tests use a stand-in for the microphone. GitHub runs all of these on every push, with ShellCheck and Luau's checker.

## Uninstall

```bash
./install.sh --uninstall
```

This keeps your recordings, transcripts, reminders and the speech model. Then run `noctalia msg plugins disable local/voice-notes`, and remove Voice Notes from your bar and the key binding. If you used a config file, remove its settings too.

## Built with

Python, Luau, Bash, whisper.cpp, PipeWire, FFmpeg and mpv.

## License

[MIT](LICENSE)
