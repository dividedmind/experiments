# Lenovo LOQ 15IAX9 speaker tuning → EasyEffects

Brings the Windows speaker tuning for a Lenovo LOQ 15IAX9 to Linux, using
[antoinecellerier/speaker-tuning-to-easyeffects](https://github.com/antoinecellerier/speaker-tuning-to-easyeffects),
which converts a Dolby Atmos DAX3 tuning XML (shipped inside the Windows
audio driver) into an EasyEffects preset.

## Two things worth knowing before you start

1. **This has to run where the driver lives and the laptop's audio hardware
   is visible.** The generator matches the tuning XML against your actual
   codec IDs (`/proc/asound`) and, for autoload, needs a live PipeWire. It
   was prepared in a sandboxed cloud session with no route to Lenovo's
   download servers (every Lenovo domain is rejected at the network layer
   there), so `setup.sh` in this directory expects you to hand it an
   already-downloaded driver package and to run it on the LOQ itself.

2. **The LOQ 15IAX9 ships with Nahimic (SteelSeries) audio, not Dolby
   Atmos.** Some Legion/LOQ models still bundle a Dolby DAX3 tuning under
   the hood even when Nahimic is the visible UI (the predecessor Legion
   Y540-15IRH does, per the tool's device table), but that isn't confirmed
   for the 15IAX9. `setup.sh` will tell you plainly if the driver package it's
   given doesn't contain a DAX3 XML — in that case this particular tool
   can't help, since it only understands Dolby's tuning format.

## Steps

1. On the laptop (or a Windows machine, or anywhere with normal internet
   access), download the Realtek audio driver for this model from Lenovo:
   <https://support.lenovo.com/us/en/downloads/ds565691-realtek-audio-driver-for-windows-11-64-bit-loq-15irx9>
   (covers both LOQ 15IRX9 and LOQ 15IAX9). Just download the file, no need
   to run/install it.

2. Copy the downloaded `.exe` to the LOQ 15IAX9 if it isn't already there.

3. Install `innoextract` (`sudo apt install innoextract` / `dnf install
   innoextract` / `pacman -S innoextract`) and Python's NumPy + SciPy (see
   the [tool's README](https://github.com/antoinecellerier/speaker-tuning-to-easyeffects#install)
   for your distro's exact package names).

4. Run:

   ```bash
   ./setup.sh /path/to/the-downloaded-driver.exe
   ```

   It clones the converter, extracts the tuning XML with `innoextract`,
   lists the available profiles, generates EasyEffects presets for all of
   them, and wires up autoload on the internal speaker.

5. Open EasyEffects (needs version 8.x — see the tool's README if your
   distro still ships 7) and check **Presets → Output → Dolby-Balanced**
   (or `-Detailed`/`-Warm`). Enable EasyEffects' Background Service +
   Autostart so the tuning keeps applying after reboot.

If it sounds quieter than Windows, or like nothing changed at all, see the
[Troubleshooting section](https://github.com/antoinecellerier/speaker-tuning-to-easyeffects#troubleshooting-a-preset-that-sounds-like-nothing)
in the tool's README — `python3 speaker-tuning-to-easyeffects/dolby_to_easyeffects.py --doctor`
diagnoses the common causes.

## If there's no Dolby XML in the driver

Check what the installer actually contains:

```bash
innoextract -l the-downloaded-driver.exe | grep -i -E 'dolby|dax|nahimic'
```

If it only turns up Nahimic-related files, this device doesn't carry a
Dolby DAX3 tuning and this particular conversion tool has nothing to work
with — the fallback is generic EQ/compression, not a device-specific
speaker correction. Worth opening a
[device report](https://github.com/antoinecellerier/speaker-tuning-to-easyeffects/issues/new?template=device-report.yml)
either way so the maintainer/community knows the LOQ 15IAX9's status.
