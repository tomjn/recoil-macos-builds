# Recoil macOS engine builds

Builds the Recoil engine for Apple Silicon, for any released version, with the macOS fixes that version still needs.

Most of those fixes are pull requests that have not merged yet. An older engine may need a pull request that a newer one already includes. This repo keeps track of that:

- The [board](https://github.com/users/tomjn/projects/1) lists the pull requests and what we decided about each one.
- `recoil-macos` compares the board with the engine's git history, applies what is missing and builds the package.
- `STATUS.md` shows which build needs what. `recoil-macos publish` creates it.
- `builds/` records what went into the latest build of each version.

These are unofficial test builds. The general macOS branch is [#3271](https://github.com/beyond-all-reason/RecoilEngine/pull/3271).

## Suggest a pull request

Open an issue here with a link to it, or mention it on #3271. You do not need access to the board.

## Make a build

```sh
./recoil-macos build 2026.11.13 --dry-run   # show the plan
./recoil-macos build 2026.11.13             # apply, compile, test and package
```

You can name several versions. Each one is built in turn, and the first failure stops the run.

Packages go in `dist/<date>/` inside the engine clone. The build updates `macos/release-<version>` in that clone and never pushes it.

If a pull request conflicts, the script applies everything else, prints the commands to fix it by hand, and stops before compiling. Fix the conflict and run the same command again.

A new version starts from the newest older release branch. That branch already has the conflict fixes, plus a few sync fixes that only release builds carry.

The script checks that the package reports the right version. It does not check that the build stays in sync with other players, so replay some recorded games before you share it.

## Look after the list

| Command | What it does |
|---|---|
| `./recoil-macos status` | Shows what each version needs. Changes nothing. |
| `./recoil-macos add 4054` | Puts a pull request on the board as Suggested. Takes a number or a URL. |
| `./recoil-macos suggestions` | Lists pull requests people mentioned that are not on the board. |
| `./recoil-macos publish` | Updates the board's version columns and `STATUS.md`. |

### Columns you fill in

| Column | Meaning |
|---|---|
| Decision | Only Accepted pull requests go into builds. |
| Rank | Lower numbers are applied first. |
| Not for | Versions that must not get it, such as `2026.09.03` or `<=2026.09.03`. |
| Needs first | Pull requests that have to go in before it. |
| Only commits | Take these commits and leave the rest. |

### Columns the script fills in

Run `./recoil-macos publish` to refresh these. It covers the versions listed in `config.toml`.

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
- Mesa is version 26.3.2 without patches, built by `make-mesa.sh`, which is also Leon's. The build copies it into the package's `mesa/` folder.

Mesa is not on the board, because it is a separate project. `config.toml` says which copy to use, and each file in `builds/` records its version. Do not use 26.2.5, which leaks memory while loading.

## Set up

You need an Apple Silicon Mac, a RecoilEngine clone with the upstream and fork remotes, and the tools described in `coding-agents/MACOS_BUILD.md` on `macos/integration`. You also need `dylibbundler`, `7zz`, Python 3.11 or newer, and `gh` signed in with the `project` scope.

Build Mesa once, before the first engine build:

```sh
brew install meson ninja cmake bison llvm libclc spirv-tools spirv-llvm-translator molten-vk vulkan-loader vulkan-headers
./make-mesa.sh ~/dev/mesa-work/work-26.3.2 ~/dev/mesa-install-26.3.2
```

Set the paths in `config.toml`. A build directory was 6.2 GB for 2026.11.08. It is deleted once the package is made, unless you pass `--keep-build`.

Run the tests with `python3 -m unittest`.

## Licence

[GPL v2](LICENSE).
