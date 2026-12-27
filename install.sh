#!/usr/bin/env bash
# Installs voice-rec, voice-notes and the Noctalia plugin for the current user.
# Safe to run again. See --help.
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BIN="$HOME/.local/bin"
LIB="$HOME/.local/lib/voice-notes"
PLUGINS="$HOME/.local/share/noctalia-plugins"
PLUGIN="$PLUGINS/voice-notes"
STAMP=$(date +%Y%m%d-%H%M%S)

DEFAULT_MODEL="$HOME/.local/share/whisper-models/ggml-small.en-q5_1.bin"
MODEL_URL="https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-small.en-q5_1.bin"
MODEL_SHA256="bfdff4894dcb76bbf647d56263ea2a96645423f1669176f4844a1bf8e478ad30"

# source in this repository | where it goes | mode
FILES=(
    "bin/voice-rec|$BIN/voice-rec|755"
    "bin/voice-notes|$BIN/voice-notes|755"
    "lib/voice-notes/phrases.py|$LIB/phrases.py|644"
    "plugin/plugin.toml|$PLUGIN/plugin.toml|644"
    "plugin/shared.luau|$PLUGIN/shared.luau|644"
    "plugin/service.luau|$PLUGIN/service.luau|644"
    "plugin/widget.luau|$PLUGIN/widget.luau|644"
    "plugin/panel.luau|$PLUGIN/panel.luau|644"
)

# command | Arch package | what it is for
REQUIRED=(
    "python3|python|runs both scripts"
    "noctalia|noctalia|the bar and panel"
    "whisper-cli|whisper-cpp|transcription"
    "ffmpeg|ffmpeg|reading the audio"
    "mpv|mpv|playback"
    "pw-record|pipewire-audio|recording"
    "wpctl|wireplumber|finding and unmuting the microphone"
    "gio|glib2|moving recordings to the trash"
    "gdbus|glib2|closing notifications"
    "notify-send|libnotify|notifications"
    "xdg-open|xdg-utils|opening files and folders"
)
OPTIONAL=(
    "pactl|libpulse|noticing mute changes right away"
    "systemd-run|systemd|keeping transcription running if the bar restarts"
    "ghostty|ghostty|opening transcripts in a terminal editor"
)

usage() {
    cat <<'EOF'
usage: ./install.sh [--no-model] [--skip-checks]
       ./install.sh --uninstall

  --no-model     don't download the speech model
  --skip-checks  install even if a required program is missing
  --uninstall    remove the scripts and the plugin; recordings, transcripts,
                 reminders and the speech model stay
EOF
}

say() { printf '%s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
short() { printf '%s' "${1/#"$HOME"/\~}"; }

# ---- dependencies ----------------------------------------------------------

# Prints what is missing from the list and leaves the packages in PACKAGES.
missing_from() {
    local entry command package purpose
    PACKAGES=()
    for entry in "$@"; do
        IFS='|' read -r command package purpose <<<"$entry"
        command -v "$command" >/dev/null 2>&1 && continue
        say "  $command: $purpose (package $package)"
        case " ${PACKAGES[*]-} " in *" $package "*) ;; *) PACKAGES+=("$package") ;; esac
    done
}

check_dependencies() {
    local skip=$1
    say "Required programs"
    missing_from "${REQUIRED[@]}"
    if ((${#PACKAGES[@]})); then
        say ""
        say "Install them on Arch with:"
        say "  sudo pacman -S --needed ${PACKAGES[*]}"
        if ((!skip)); then
            say ""
            die "nothing was installed. Run this again once they are there, or use --skip-checks."
        fi
        warn "continuing without them"
    else
        say "  all found"
    fi
    say "Optional programs"
    missing_from "${OPTIONAL[@]}"
    if ((${#PACKAGES[@]})); then
        say "  Arch: sudo pacman -S --needed ${PACKAGES[*]}"
    else
        say "  all found"
    fi
}

# ---- files -----------------------------------------------------------------

# Moves something out of the way, under a name that is not taken.
set_aside() {
    local backup="$1.bak-$STAMP" n=2
    while [[ -e $backup || -L $backup ]]; do
        backup="$1.bak-$STAMP-$n"
        n=$((n + 1))
    done
    mv -- "$1" "$backup"
    say "  kept your version as $(short "$backup")"
}

same_file() { [[ -f $2 && ! -L $2 ]] && cmp -s -- "$1" "$2"; }

install_files() {
    local entry from to mode changed=""
    say "Files"
    for entry in "${FILES[@]}"; do
        IFS='|' read -r from to mode <<<"$entry"
        [[ -f $REPO/$from ]] || die "$from is missing from this copy of the repository"
    done
    for entry in "${FILES[@]}"; do
        IFS='|' read -r from to mode <<<"$entry"
        if same_file "$REPO/$from" "$to"; then
            chmod "$mode" -- "$to"
            say "  up to date: $(short "$to")"
            continue
        fi
        mkdir -p -- "$(dirname "$to")"
        if [[ -e $to || -L $to ]]; then
            warn "$(short "$to") differs from this version"
            set_aside "$to"
        fi
        TEMP="$to.new-$$"
        install -m "$mode" -- "$REPO/$from" "$TEMP"
        mv -- "$TEMP" "$to"
        TEMP=""
        changed=1
        say "  installed: $(short "$to")"
    done
    # Noctalia then reloads the service, which would otherwise keep running the old voice-notes
    if [[ -n $changed ]]; then touch -- "$PLUGIN/service.luau"; fi
}

# ---- speech model ----------------------------------------------------------

checksum_ok() { [[ $(sha256sum -- "$1" | cut -d' ' -f1) == "$MODEL_SHA256" ]]; }

install_model() {
    say "Speech model"
    if [[ -n ${VOICE_NOTES_MODEL:-} && $VOICE_NOTES_MODEL != "$DEFAULT_MODEL" ]]; then
        if [[ -f $VOICE_NOTES_MODEL ]]; then
            say "  using VOICE_NOTES_MODEL: $(short "$VOICE_NOTES_MODEL")"
        else
            warn "VOICE_NOTES_MODEL is set, but $(short "$VOICE_NOTES_MODEL") does not exist"
        fi
        return
    fi
    if [[ -f $DEFAULT_MODEL ]]; then
        if checksum_ok "$DEFAULT_MODEL"; then
            say "  up to date: $(short "$DEFAULT_MODEL")"
        else
            warn "$(short "$DEFAULT_MODEL") is not the file this installer knows. It was left alone."
            warn "If transcription fails, delete it and run this again."
        fi
        return
    fi
    command -v curl >/dev/null 2>&1 || die "curl is needed to download the model (package curl). The scripts are installed."
    mkdir -p -- "$(dirname "$DEFAULT_MODEL")"
    say "  downloading 190 MB from huggingface.co"
    TEMP="$DEFAULT_MODEL.part-$$"
    curl --fail --location --progress-bar --retry 2 --output "$TEMP" "$MODEL_URL" ||
        die "the download failed. The scripts are installed; run this again for the model."
    checksum_ok "$TEMP" ||
        die "the download is damaged (wrong SHA-256) and was deleted. The scripts are installed; run this again for the model."
    chmod 644 -- "$TEMP"
    mv -- "$TEMP" "$DEFAULT_MODEL"
    TEMP=""
    say "  installed: $(short "$DEFAULT_MODEL")"
}

# ---- what is left to do ----------------------------------------------------

next_steps() {
    case ":$PATH:" in
        *":$BIN:"*) ;;
        *)
            say ""
            warn "$(short "$BIN") is not on your PATH, so voice-rec and voice-notes need their full path."
            warn "In bash or zsh, add this to your shell's startup file: export PATH=\"\$HOME/.local/bin:\$PATH\""
            ;;
    esac
    cat <<EOF

Installed. Two things are left.

1. Add this to a .toml file in ~/.config/noctalia/, such as config.toml.
   If you already have an "enabled" list, add "local/voice-notes" to it.

[plugins]
enabled = ["local/voice-notes"]

[[plugins.source]]
kind = "path"
name = "local"
location = "$PLUGINS"

[widget.voice_notes]
type = "local/voice-notes:reminder"

   Then add "voice_notes" to a section of your bar.

2. Bind a key in your compositor to:

$BIN/voice-rec toggle
EOF
}

# ---- uninstall -------------------------------------------------------------

uninstall() {
    local entry from to mode
    if [[ -x $BIN/voice-rec ]] && "$BIN/voice-rec" status >/dev/null 2>&1; then
        die "a recording is running. Stop it first: voice-rec stop"
    fi
    say "Removing"
    for entry in "${FILES[@]}"; do
        IFS='|' read -r from to mode <<<"$entry"
        [[ -e $to || -L $to ]] || continue
        if same_file "$REPO/$from" "$to"; then
            rm -- "$to"
            say "  removed: $(short "$to")"
        else
            warn "$(short "$to") differs from this version"
            set_aside "$to"
        fi
    done
    rm -f -- "$LIB"/__pycache__/phrases.*.pyc            # made by Python
    rmdir -- "$LIB/__pycache__" "$LIB" "$PLUGIN" 2>/dev/null || true
    cat <<EOF

Kept:
  recordings and transcripts  $(short "${VOICE_REC_DIR:-$HOME/Music/Recordings}")
  reminders                   $(short "${VOICE_NOTES_DIR:-$HOME/.local/share/voice-notes}")
  speech model                $(short "$DEFAULT_MODEL")

Also remove "local/voice-notes", [widget.voice_notes] and "voice_notes" from your
Noctalia settings, and the key binding. Keep the [[plugins.source]] entry if you
have other plugins in $(short "$PLUGINS").
EOF
}

# ---- main ------------------------------------------------------------------

main() {
    local model=1 skip=0 remove=0
    for arg in "$@"; do
        case "$arg" in
            --no-model) model=0 ;;
            --skip-checks) skip=1 ;;
            --uninstall) remove=1 ;;
            -h | --help) usage; exit 0 ;;
            *) usage >&2; exit 2 ;;
        esac
    done
    ((EUID != 0)) || die "run this as your own user, not as root"

    # An unfinished file never stays behind, however this ends.
    TEMP=""
    trap '[[ -z $TEMP ]] || rm -f -- "$TEMP"' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM

    if ((remove)); then
        uninstall
        return
    fi
    check_dependencies "$skip"
    install_files
    if ((model)); then
        install_model
    else
        say "Speech model"
        say "  skipped. Nothing is transcribed until it is there."
    fi
    next_steps
}

main "$@"
