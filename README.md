# Recoil macOS engine builds

Builds the Recoil engine for Apple Silicon, for any released version, with the macOS fixes that version still needs.

Most of those fixes are pull requests that have not merged yet. An older engine may need a pull request that a newer one already includes. This repo keeps track of that:

- The [board](https://github.com/users/tomjn/projects/1) lists the pull requests and what we decided about each one.
- `pulls.json` is a copy of the board, so you can build without a GitHub account.
- `recoil-macos` compares that list with the engine's git history, applies what is missing and builds the package.
- `STATUS.md` shows which build needs what.
- `builds/` records what went into the latest published build of each version.

These are unofficial test builds. The general macOS branch is [#3271](https://github.com/beyond-all-reason/RecoilEngine/pull/3271).

## Suggest a pull request

Open an issue here with a link to it, or mention it on #3271. You do not need access to the board.

## Make a build

```sh
./recoil-macos build 2026.11.13 --dry-run   # show the plan
./recoil-macos build 2026.11.13             # apply, compile, test and package
```

Any release on the engine's [releases page](https://github.com/beyond-all-reason/RecoilEngine/releases) works, including ones made after this tool. You can name several versions. Each one is built in turn, and the first failure stops the run.

Finished engines go in `packages/<date>/`, with a list of the pull requests in each one. You do not need to push anything. The source is the `macos/release-<version>` branch in `work/engine`.

Run `git pull` before you build again, to get the latest list of pull requests. If we have changed a branch since your last build, the script uses the new one and keeps your old copy under another name. It stops and asks if your copy has commits you made by hand.

If a pull request conflicts, the script applies everything else, prints the commands to fix it by hand, and stops before compiling. Fix the conflict and run the same command again.

A new version starts from the newest older release branch. That branch already has the conflict fixes, plus a few sync fixes that only release builds carry.

The script checks that the package reports the right version. It does not check that the build stays in sync with other players, so replay some recorded games before you share it.

Packages leave out CircuitAI, the Zero-K AI, because it crashes the game at load on Apple Silicon. BARb, the AI for Beyond All Reason, is included.

## Play it in Coilbox

```sh
./recoil-macos install 2026.09.03             # add the newest package of this version
./recoil-macos install 2026.09.03 --replace   # swap an older build that is already there
```

`--replace` swaps the engine and keeps your settings, key bindings, widget settings, demos, screenshots and logs. If you had edited one of the engine's own files, your copy is kept next to the new one as `.bak`. Quit the game first, and restart Coilbox afterwards.

Use `integration` as the version for the test build. Each integration build has its own version number, so without `--replace` they pile up. With it, the one you used last is swapped and any others are listed.

A version that was not there before starts with the settings you used last, the same as when Coilbox downloads one. Engines go in `~/.spring`. If Coilbox uses another data folder, add `--to <folder>`.

## Look after the list

This part is for the people who run the board. Everything except `status` needs the GitHub CLI, and `add` and `publish` need write access to the board:

```sh
brew install gh
gh auth login --scopes project
```

| Command | What it does |
|---|---|
| `./recoil-macos status` | Shows what each version needs. Changes nothing. |
| `./recoil-macos add 4054` | Puts a pull request on the board as Suggested. Takes a number or a URL. |
| `./recoil-macos suggestions` | Lists pull requests people mentioned that are not on the board. |
| `./recoil-macos publish` | Updates `pulls.json`, `STATUS.md` and the board's version columns. |

`build` and `status` read `pulls.json`, not the board. After you change the board, run `publish`, then commit and push `pulls.json` and `STATUS.md`.

### Publish a build

1. Build it with `--record`, which also writes `builds/<version>.md`.
2. Check that it works, then push the branch from `work/engine` with `git push fork macos/release-<version>`. Other people's builds start from the pushed branches.
3. Commit and push `builds/<version>.md`.

### Columns you fill in

| Column | Meaning |
|---|---|
| Decision | Only Accepted pull requests go into builds. |
| Rank | Lower numbers are applied first. |
| Not for | Versions that must not get it, such as `2026.09.03` or `<=2026.09.03`. `releases` means every version except integration. |
| Needs first | Pull requests that have to go in before it. |
| Only commits | Take these commits and leave the rest. |

### Columns the script fills in

Run `./recoil-macos publish` to refresh these. It covers integration and every version that has a `macos/release-<version>` branch, so a new version appears after its first build. To drop an old one, add it to `retired` in `config.toml`.

| Column | Meaning |
|---|---|
| Engines that need it | Versions whose macOS build has to include it. |
| Still to add | Of those, the ones whose branch does not have it yet. |
| Engines that already have it | Versions whose official release includes it. |
| Needs attention | Versions where it conflicts, or where it has changed since we took it. |

A pull request on `tomjn/RecoilEngine` that targets `macos/release-2026.09.03` is a backport, and only goes into 2026.09.03. When you accept a backport, set Not for on the original so the version does not get both.

## How it draws on macOS

The engine needs OpenGL 4.6 and macOS stops at 4.1. So each package includes Mesa, which turns the engine's OpenGL into Metal: Zink translates OpenGL to Vulkan, and KosmicKrisp runs Vulkan on Metal.

- The engine code that loads Mesa and puts frames on screen is `rts/Rendering/GL/MacEGLBridge.cpp`. It comes from [#3538](https://github.com/beyond-all-reason/RecoilEngine/pull/3538) by Leon Seemann.
- Mesa has no patches. It is built by `make-mesa.sh`, which is also Leon's, and copied into the package's `mesa/` folder.

Mesa is not on the board, because it is a separate project. To change its version, edit `mesa` in `config.toml`, and the next build makes the new one. Each file in `builds/` records the version used. Do not use 26.2.5, which leaks memory while loading.

## Set up

You need an Apple Silicon Mac with [Homebrew](https://brew.sh), the Xcode Command Line Tools and Python 3.11 or newer. Then:

```sh
brew bundle --no-upgrade
```

You do not need a GitHub account.

There are no paths to set. The first run clones the engine into `work/engine`, and the first build makes Mesa in `work/`. Deleting `work` is safe if you have pushed your branches, and the next run makes it again.

A build used 6.2 GB of disk for 2026.11.08. That space is freed once the package is made, unless you pass `--keep-build`.

Run the tests with `python3 -m unittest`.

## Licence

[GPL v2](LICENSE).
