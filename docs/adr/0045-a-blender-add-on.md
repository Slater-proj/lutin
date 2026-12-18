# ADR 0045: a Blender add-on

Status: **accepted** by the maintainer on 2026-12-18, as written (proposed 2026-12-16). The maintainer asked during
2.2 for « a Blender plug-in so that Lutin can use it directly, like ComfyUI or VoiceStudio », and asked to be answered
only when 2.2 is finished: the choices below were made without him, on the prudent side, then accepted after a
multiple-choice question. Each one can change without touching the others. A trial with the real Blender is his.

## Context

ComfyUI, VoiceStudio and ACE-Step are add-ons: off by default, turned on one by one after a check, each giving the model
a few tools whose actions ask for approval. The plan of 2.2 (`docs/v2/PLAN_2_2.md` §5, « 3D and games ») names Blender
and warns: the public `blender-mcp` server runs arbitrary Python sent over a socket with no authentication, and sends
usage data by default; « a headless script runner with confirmation is safer ».

Blender is a desktop program, not a service: it has a command line (`blender -b` runs it without a window), renders a
frame from the command line, and runs a Python script inside itself (`--python`). Its Python can do anything the person
can do on the machine: it is not a sandbox.

## Decision

1. **An add-on `blender`, off by default**, like the others (`addons_livres/blender/addon.json`, `addons_blender.py`).
   Turning it on checks that Blender starts (`blender -b --version`, version 3.6 or later). The program is found on the
   `PATH` or at its usual place (`Program Files\Blender Foundation\Blender x.y\blender.exe`, `/Applications/Blender.app`),
   or the person names it in the add-on's settings; a program whose name does not start with `blender` is refused.
2. **No server, no socket, no network.** Lutin starts Blender in the background for each action and waits for it
   (`blender -b`), with the bounded output, time limit (300 s by default, 1,800 at most), stop button and process limits
   of every command. Nothing listens; nothing leaves the machine. Blender never runs inside the person's open window:
   working on a copy of the file keeps the person's own session safe.
3. **Every start of Blender is safe from the file it opens**: `--factory-startup` (no add-on or startup file of the
   person's) and `--disable-autoexec` (a `.blend` file's own scripts and drivers never run).
4. **Three tools for the model**, offered only when the add-on is on:
   - `blender_scene(fichier)`: what a `.blend` file holds (objects with their type, place and size, materials, cameras,
     lights, frame range, render engine and resolution), read by a script that ships with Lutin and writes nothing.
   - `blender_rendre(fichier, image)`: renders one frame of a `.blend` file to a PNG in the conversation's folder, and
     shows it under the answer, so a model that sees can check its work.
   - `blender_script(script, fichier?)`: runs a Python script written by the model in Blender, on a `.blend` file of the
     working folder or on an empty scene. The script saves what it makes in the folder named by `SORTIE` (a line Lutin
     puts first), inside the conversation's folder; what appears there is shown under the answer.
   A `.blend` file is read only inside a working folder, through the guard of the file tools; it is never written in
   place: a script that wants to keep a scene saves it under `SORTIE`.
5. **Approvals.** `blender_scene` and `blender_rendre` run a script or a command of Lutin's: they ask, and the automatic
   approval of commands covers them, as for ACE-Step. `blender_script` runs code from the model: it is **always asked,
   the full script on the card, never covered by any automatic approval** (the same rule as cloning a voice), so a
   mission or a scheduled task without anyone to answer cannot run it. A dry run shows the script and runs nothing.
6. **What it is not**: not the `blender-mcp` server, not a Blender add-on installed in the person's Blender, not a live
   link to an open window. A model cannot change the add-on's settings.

## Consequences

- The person installs Blender; Lutin ships no part of it. Nothing runs at all while the add-on is off.
- A script asked and accepted can do anything a command can: the card says so. That is the price of « Lutin can use
  Blender directly »; the alternative (a fixed list of operations) would be safer and much less useful.
- The tests run a fake `blender` program (a small Python script) that answers like Blender's command line: the real
  Blender is not run by the suite. A trial with the real program on each system is left to the maintainer.
- Not done: a live link to an open Blender, image to 3D (TRELLIS through ComfyUI), Godot.
