# The steps of coding-agents/test-scripts/package-macos.sh that follow `cmake --install`.
# finish-package.py <installed dir named recoil_<version>_arm64-macos> <mesa prefix>
# Uses no git. Any failed tool or check raises.
import glob
import gzip
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys

OUT = pathlib.Path(sys.argv[1]).resolve()
MESA = pathlib.Path(sys.argv[2]).resolve()
BREW = pathlib.Path("/opt/homebrew/opt")
assert OUT.name.startswith("recoil_") and OUT.name.endswith("_arm64-macos") and (OUT / "spring").is_file()


def run(*a, **kw):
	return subprocess.run([str(x) for x in a], check=True, capture_output=True, text=True, **kw).stdout


def refs(f):
	# the first line is the file name, and a dylib's own install name is dropped
	names = [l.split()[0] for l in run("otool", "-L", f).splitlines()[1:]]
	own = run("otool", "-D", f).splitlines()[1:]
	return [n for n in names if n not in own]


def sign(f):
	run("codesign", "--force", "-s", "-", f)


def rpaths(f):
	out = run("otool", "-l", f).splitlines()
	return [out[i + 2].split()[1] for i, l in enumerate(out) if l.strip() == "cmd LC_RPATH"]


def strip_rpaths(f):
	for r in [r for r in rpaths(f) if r.startswith("@executable_path/lib")]:
		run("install_name_tool", "-delete_rpath", r, f)


# GNUInstallDirs leftovers from vendored subprojects, lib/ is recreated for the bundled dylibs
for d in ("include", "lib", "share"):
	shutil.rmtree(OUT / d, ignore_errors=True)
LIB = OUT / "lib"
LIB.mkdir()
for f in OUT.rglob(".DS_Store"):
	f.unlink()

gallium = [pathlib.Path(p) for p in glob.glob(str(MESA / "lib/libgallium-*.dylib"))]
assert len(gallium) == 1, gallium
extra = [MESA / "lib/libEGL.1.dylib", gallium[0], MESA / "lib/libvulkan_kosmickrisp.dylib",
	BREW / "vulkan-loader/lib/libvulkan.1.dylib", BREW / "sdl3/lib/libSDL3.dylib"]
for f in extra:
	shutil.copy(f, LIB / f.name)
	os.chmod(LIB / f.name, 0o755)
	run("install_name_tool", "-id", f"@executable_path/lib/{f.name}", LIB / f.name)

exes = [OUT / n for n in ("spring", "spring-headless", "spring-dedicated", "pr-downloader")]
unitsync = OUT / "libunitsync.dylib"
ais = sorted((OUT / "AI").rglob("*.dylib"))
assert ais

args = ["dylibbundler", "--overwrite-files", "--bundle-deps"]
for f in [*exes, unitsync, *ais, *(LIB / e.name for e in extra)]:
	args += ["--fix-file", f]
args += ["--dest-dir", LIB, "--install-path", "@executable_path/lib"]
run(*args, input="quit\n" * 50)


def relink(f, prefix):
	for dep in refs(f):
		if dep.startswith("@executable_path/lib/"):
			run("install_name_tool", "-change", dep, f"{prefix}/{os.path.basename(dep)}", f)
	sign(f)


for f in LIB.glob("*.dylib"):
	relink(f, "@loader_path")
relink(unitsync, "@loader_path/lib")
for f in ais:
	relink(f, "@loader_path/../../../../lib")

for f in exes:
	strip_rpaths(f)
	run("install_name_tool", "-add_rpath", "@executable_path/lib", f)
	sign(f)
for f in [unitsync, *ais]:
	strip_rpaths(f)
	sign(f)

mlib = OUT / "mesa/lib"
icd = OUT / "mesa/share/vulkan/icd.d"
mlib.mkdir(parents=True)
icd.mkdir(parents=True)
for e in extra[:3]:
	shutil.move(LIB / e.name, mlib / e.name)
for f in mlib.glob("*.dylib"):
	run("install_name_tool", "-id", f"@loader_path/{f.name}", f)
	for dep in refs(f):
		name = os.path.basename(dep)
		if dep.startswith("@loader_path/") and not (mlib / name).exists():
			run("install_name_tool", "-change", dep, f"@loader_path/../../lib/{name}", f)
	sign(f)
(icd / "kosmickrisp_mesa_icd.aarch64.json").write_text("""{
    "file_format_version": "1.0.0",
    "ICD": {
        "library_path": "../../../lib/libvulkan_kosmickrisp.dylib",
        "api_version": "1.3.0"
    }
}
""")

# every reference has to resolve inside the package, from the file that holds it
machos = [*exes, unitsync, *ais, *LIB.glob("*.dylib"), *mlib.glob("*.dylib")]
for f in machos:
	run("codesign", "--verify", "--strict", f)
	assert len(rpaths(f)) == len(set(rpaths(f))), f"duplicate rpath in {f}"
	for dep in refs(f):
		if dep.startswith(("/usr/lib/", "/System/")):
			continue
		if dep.startswith("@loader_path/"):
			target = f.parent / dep.removeprefix("@loader_path/")
		else:
			assert f in exes and dep.startswith("@executable_path/"), f"{f}: {dep}"
			target = OUT / dep.removeprefix("@executable_path/")
		assert target.resolve().is_relative_to(OUT) and target.exists(), f"{f}: {dep} does not resolve"
print("references resolve and signatures verify in", len(machos), "files")

with gzip.open(OUT / "files.md5.gz", "wt") as z:
	for f in sorted(OUT.rglob("*")):
		if f.is_file() and f.suffix != ".dbg" and f.name != "files.md5.gz":
			z.write(f"{hashlib.md5(f.read_bytes()).hexdigest()}  ./{f.relative_to(OUT)}\n")

archive = OUT.parent / f"{OUT.name}.7z"
archive.unlink(missing_ok=True)
run("7zz", "a", "-t7z", "-m0=lzma", "-mx=9", "-mfb=64", "-md=32m", "-ms=on", archive, *sorted(p.name for p in OUT.iterdir()), cwd=OUT)
print(archive, archive.stat().st_size)
