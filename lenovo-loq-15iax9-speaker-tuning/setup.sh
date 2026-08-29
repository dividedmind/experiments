#!/usr/bin/env bash
# Converts the Lenovo LOQ 15IAX9's Windows Dolby Atmos speaker tuning into an
# EasyEffects preset, using antoinecellerier/speaker-tuning-to-easyeffects.
#
# Run this ON THE LAPTOP, under Linux, with the audio driver package already
# downloaded (see README.md in this directory for where to get it — Lenovo's
# download servers are unreachable from most sandboxed/CI environments, so
# this script can't fetch it for you).
#
# Usage:
#   ./setup.sh /path/to/n4xxxxxx.exe
set -euo pipefail

DRIVER_EXE="${1:-}"
if [[ -z "$DRIVER_EXE" || ! -f "$DRIVER_EXE" ]]; then
    echo "Usage: $0 /path/to/lenovo-audio-driver.exe" >&2
    echo "See README.md for where to download the driver package." >&2
    exit 1
fi

WORKDIR="$(cd "$(dirname "$0")" && pwd)"
TOOL_DIR="$WORKDIR/speaker-tuning-to-easyeffects"
CACHE_DIR="$WORKDIR/driver-cache"

if ! command -v innoextract >/dev/null 2>&1; then
    echo "innoextract is required. Install it, e.g.:" >&2
    echo "  sudo apt install innoextract   # Debian/Ubuntu" >&2
    echo "  sudo dnf install innoextract   # Fedora" >&2
    echo "  sudo pacman -S innoextract     # Arch" >&2
    exit 1
fi

if [[ ! -d "$TOOL_DIR" ]]; then
    echo "Cloning speaker-tuning-to-easyeffects..."
    git clone --depth 1 https://github.com/antoinecellerier/speaker-tuning-to-easyeffects "$TOOL_DIR"
fi

echo "Extracting Dolby tuning XML (if present) from $DRIVER_EXE..."
rm -rf "$CACHE_DIR"
innoextract -I 'code$GetExtractPath$/Dolby/03_dax_ext' -d "$CACHE_DIR" "$DRIVER_EXE" || true

if ! find "$CACHE_DIR" -iname 'DEV_*_SUBSYS_*.xml' -o -iname 'SOUNDWIRE_*_SUBSYS_*.xml' 2>/dev/null | grep -q .; then
    echo
    echo "No Dolby DAX3 tuning XML found in this driver package."
    echo "The LOQ 15IAX9 ships with Nahimic audio, not Dolby Atmos — it's possible"
    echo "this specific driver package simply doesn't carry DAX3 tuning data, in"
    echo "which case this tool (which only converts Dolby DAX3 XML) cannot help."
    echo
    echo "To confirm, list everything the installer contains and look for anything"
    echo "audio/Dolby/Nahimic related:"
    echo "  innoextract -l \"$DRIVER_EXE\" | grep -i -E 'dolby|dax|nahimic'"
    exit 1
fi

echo "Found tuning XML. Listing available endpoints/profiles..."
python3 "$TOOL_DIR/dolby_to_easyeffects.py" --windows "$CACHE_DIR" --list

echo
echo "Generating EasyEffects presets for all profiles and wiring autoload..."
python3 "$TOOL_DIR/dolby_to_easyeffects.py" --windows "$CACHE_DIR" \
    --all-profiles --autoload

echo
echo "Done. Open EasyEffects and check Presets → Dolby-* under Output."
echo "If you want the lighter PipeWire-filter-chain route instead of EasyEffects,"
echo "run: python3 \"$TOOL_DIR/dolby_to_pipewire.py\" --windows \"$CACHE_DIR\""
